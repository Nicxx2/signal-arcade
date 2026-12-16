"""Stable tag, exact CI run and GitHub release gates. Run from the checkout root."""

import datetime
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

REPOSITORY = "Nicxx2/signal-arcade"
SOURCE = f"https://github.com/{REPOSITORY}"
STABLE = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
REQUIRED = {"backend", "frontend", "container"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def numeric(version):
    require(re.fullmatch(STABLE, version) and len(version) <= 127, "Expected stable X.Y.Z")
    return tuple(map(int, version.split(".")))


def installation(readme):
    pins = re.findall(
        rf"^This guide installs the published \*\*v({STABLE})\*\* image\.", readme, re.M
    )
    require(len(pins) == 1, "Expected one published installation version")
    return pins[0]


def notes(version, root=Path("."), *, published=None):
    numeric(version)
    expected = re.escape(version)
    project = tomllib.loads((root / "pyproject.toml").read_text())
    require(project["project"]["version"] == version, "Python package mismatch")
    for package in ("package.json", "frontend/package.json"):
        require(json.loads((root / package).read_text())["version"] == version, package)
    sections = re.split("^## ", (root / "CHANGELOG.md").read_text(), flags=re.M)
    require(len(sections) > 1, "Missing changelog entry")
    header, _, body = sections[1].partition("\n")
    require(body.strip(), "Empty release notes")
    require(not any(s.startswith(f"{version} - ") for s in sections[2:]), "Duplicate version")
    readme = (root / "README.md").read_text()
    # A release commit precedes its image. Dating the notes must never advance
    # installation instructions, including on a retry after publication.
    prior = re.fullmatch(
        rf"({STABLE}) - (\d{{4}}-\d{{2}}-\d{{2}})",
        sections[2].split("\n")[0] if len(sections) > 2 else "",
    )
    require(prior and numeric(prior[1]) < numeric(version), "Missing previous stable release")
    install = prior[1]
    if published is not None:
        require(published == install, "Unexpected previous public release")
    if published is not None and header == f"{version} - Unreleased":
        require(f"v{version} — development candidate" in readme, "Missing candidate status")
    else:
        match = re.fullmatch(rf"{expected} - (\d{{4}}-\d{{2}}-\d{{2}})", header)
        require(match, "Expected a dated first changelog entry")
        require(
            datetime.date.fromisoformat(match[1]) <= datetime.datetime.now(datetime.UTC).date(),
            "Release date is in the future",
        )
        require("development candidate" not in readme, "Remove the candidate notice at release")
    sources = {
        "backend/signal_arcade/__init__.py": rf'^__version__ = "{expected}"$',
        "Dockerfile": rf"^ARG SIGNAL_ARCADE_VERSION={expected}$",
    }
    for path, pattern in sources.items():
        require(re.search(pattern, (root / path).read_text(), re.M), f"Version mismatch in {path}")
    image = f"nicxx2/signal-arcade:{install}"
    require(
        installation(readme) == install
        and f"version-v{version}-" in readme
        and re.findall(r"^\s*image: (nicxx2/signal-arcade:.*)$", readme, re.M) == [image]
        and re.findall(r"^SIGNAL_ARCADE_IMAGE=(.*)$", readme, re.M) == [image],
        "Check the README release badge and image pins",
    )
    return body.strip()


def api(path, payload=None):
    command = ["gh", "api", f"repos/{REPOSITORY}/{path}"]
    if payload is not None:
        command.extend(["--method", "POST", "--input", "-"])
    result = subprocess.run(  # noqa: S603
        command,
        input=json.dumps(payload) if payload else None,
        text=True,
        stdout=subprocess.PIPE,
        check=True,
        timeout=60,
    )
    return json.loads(result.stdout)


def verify_ci(sha):
    runs = api(f"actions/workflows/ci.yml/runs?event=push&branch=main&head_sha={sha}&per_page=1")
    require(runs["workflow_runs"], "No main push CI for this commit")
    run = runs["workflow_runs"][0]
    require(
        run["head_sha"] == sha
        and run["head_branch"] == "main"
        and run["event"] == "push"
        and run["status"] == "completed"
        and run["conclusion"] == "success",
        "The latest exact main CI must have succeeded",
    )
    jobs = api(f"actions/runs/{run['id']}/jobs?filter=latest&per_page=100")
    require(jobs["total_count"] == len(jobs["jobs"]), "Incomplete CI job list")
    for name in REQUIRED:
        matched = [j for j in jobs["jobs"] if j["name"] == name]
        require(
            len(matched) == 1
            and matched[0]["status"] == "completed"
            and matched[0]["conclusion"] == "success",
            f"Missing or unsuccessful {name}",
        )


def candidate(tag, sha, *, preflight=False):
    require(re.fullmatch("v" + STABLE, tag), "Expected protected stable vX.Y.Z tag")
    version = tag[1:]
    main = api("branches/main")
    require(main["protected"] and main["commit"]["sha"] == sha, "Main moved or is unprotected")
    if not preflight:
        # The commits endpoint dereferences annotated as well as lightweight tags.
        require(api(f"commits/refs/tags/{tag}")["sha"] == sha, "Wrong tag target")
    verify_ci(sha)
    releases = api("releases?per_page=100")
    for item in releases:
        if item["tag_name"] == tag:
            require(not item["draft"] and not item["prerelease"], "Existing draft or preview")
        if (
            not item["draft"]
            and not item["prerelease"]
            and re.fullmatch("v" + STABLE, item["tag_name"])
        ):
            require(
                numeric(item["tag_name"][1:]) <= numeric(version), "Newer stable release exists"
            )
    latest = api("releases/latest")
    require(
        latest["tag_name"].startswith("v") and not latest["draft"] and not latest["prerelease"],
        "Unrecognised latest release",
    )
    require(numeric(latest["tag_name"][1:]) <= numeric(version), "Obsolete release")
    return notes(version, published=latest["tag_name"][1:]) if preflight else notes(version)


def publish_github(tag, sha, body, digest):
    require(re.fullmatch(r"sha256:[a-f0-9]{64}", digest), "Missing verified index")
    text = f"{body}\n\nSource commit `{sha}`\n\nDocker index `{digest}`"
    title = f"Signal Arcade {tag}"
    found = [r for r in api("releases?per_page=100") if r["tag_name"] == tag]
    require(len(found) <= 1, "Ambiguous existing release")
    if not found:
        # Never ask GitHub to create a tag. Re-resolve the protected ref before the write.
        require(api(f"commits/refs/tags/{tag}")["sha"] == sha, "Tag changed")
        api(
            "releases",
            {
                "tag_name": tag,
                "target_commitish": sha,
                "name": title,
                "body": text,
                "draft": False,
                "prerelease": False,
                "make_latest": "true",
            },
        )
    else:
        require(not found[0]["draft"] and not found[0]["prerelease"], "Existing draft or preview")
    release = api(f"releases/tags/{tag}")
    require(
        release["tag_name"] == tag
        and not release["draft"]
        and not release["prerelease"]
        and release["name"] == title
        and release["body"].replace("\r\n", "\n") == text
        and release["html_url"] == f"{SOURCE}/releases/tag/{tag}"
        and api("releases/latest")["id"] == release["id"]
        and api(f"commits/refs/tags/{tag}")["sha"] == sha,
        "GitHub release verification failed",
    )
    return release["html_url"]


def main():
    mode = sys.argv[1]
    require(mode in {"preflight", "check", "github"}, "Unknown phase")
    require(
        os.environ["GITHUB_REPOSITORY"] == REPOSITORY
        and os.environ["GITHUB_REF_PROTECTED"] == "true",
        "Unexpected repository or ref",
    )
    sha = os.environ["GITHUB_SHA"]
    require(re.fullmatch("[a-f0-9]{40}", sha), "Invalid source commit")
    preflight = mode == "preflight"
    tag = (
        "v" + tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
        if preflight
        else os.environ["GITHUB_REF_NAME"]
    )
    expected = "refs/heads/main" if preflight else f"refs/tags/{tag}"
    require(os.environ["GITHUB_REF"] == expected, "Wrong release ref")
    body = candidate(tag, sha, preflight=preflight)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        print(f"Verified `{tag}` on `{sha}`.", file=summary)
        if mode == "github":
            print(publish_github(tag, sha, body, os.environ["INDEX_DIGEST"]), file=summary)
        else:
            print("\n" + body, file=summary)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        print(f"version={tag[1:]}", file=output)


if __name__ == "__main__":
    main()
