"""Offline publication contracts. Neither a registry nor GitHub is contacted."""

import copy
import gzip
import io
import json
import os
import re
import shutil
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import release
from scripts import release_images as images
from scripts import release_overview as overview

VERSION = "2.10.0"
SHA = "a" * 40


def archive(root, arch, *, health=True, bad_layer=False, compressed=False):
    layer = b"synthetic " + arch.encode()
    runtime = {
        "User": "arcade",
        "Labels": {
            images.LABEL + "revision": SHA,
            images.LABEL + "source": release.SOURCE,
            images.LABEL + "version": VERSION,
        },
    }
    if health:
        runtime["Healthcheck"] = {"Test": ["CMD-SHELL", "check /api/v1/health"]}
    config = images.encode(
        {
            "architecture": arch,
            "os": "linux",
            "config": runtime,
            "rootfs": {"diff_ids": [images.digest(layer)]},
        }
    )
    if bad_layer:
        layer += b"x"
    content = {
        "manifest.json": images.encode([{"Config": "config", "Layers": ["layer"]}]),
        "config": config,
        "layer": gzip.compress(layer) if compressed else layer,
    }
    path = root / (arch + ".tar")
    with tarfile.open(path, "w") as tar:
        for name, data in content.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return path, images.digest(config)


def layouts(root):
    for arch in images.PLATFORMS:
        tar, image_id = archive(root, arch, compressed=arch == "arm64")
        images.archive_image(tar, root / arch, image_id)
        assert images.platform_image(root / arch, arch, VERSION, SHA)[1] == image_id
    return images.assemble(root, root / "index", VERSION, SHA)


def test_native_archive_integrity_and_reproducible_index(tmp_path):
    index = layouts(tmp_path)
    assert index == images.assemble(tmp_path, tmp_path / "second", VERSION, SHA)
    assert [i["platform"]["architecture"] for i in json.loads(index)["manifests"]] == [
        "amd64",
        "arm64",
    ]
    for arch, version, revision in (
        ("arm64", VERSION, SHA),
        ("amd64", "2.9.9", SHA),
        ("amd64", VERSION, "b" * 40),
    ):
        with pytest.raises(ValueError):
            images.platform_image(tmp_path / "amd64", arch, version, revision)
    layer = next(
        p
        for p in (tmp_path / "amd64/blobs/sha256").iterdir()
        if p.read_bytes().startswith(b"\x1f\x8b")
    )
    layer.write_bytes(bytes(layer.stat().st_size))
    with pytest.raises(ValueError, match="Blob changed"):
        images.assemble(tmp_path, tmp_path / "tampered", VERSION, SHA)


@pytest.mark.parametrize("failure", ["wrong_id", "missing_health", "layer"])
def test_failed_native_export(tmp_path, failure):
    tar, image_id = archive(
        tmp_path, "amd64", health=failure != "missing_health", bad_layer=failure == "layer"
    )
    with pytest.raises((ValueError, KeyError)):
        images.archive_image(
            tar, tmp_path / "input", "wrong" if failure == "wrong_id" else image_id
        )
        images.platform_image(tmp_path / "input", "amd64", VERSION, SHA)


@pytest.fixture
def registry(monkeypatch, tmp_path):
    index = layouts(tmp_path)
    previous = "2.9.9"
    old = images.encode(
        {
            "manifests": [
                {
                    "platform": {"os": "linux", "architecture": a},
                    "digest": images.digest(a.encode()),
                }
                for a in images.PLATFORMS
            ]
            + [
                {
                    "platform": {"os": "unknown", "architecture": "unknown"},
                    "annotations": {"vnd.docker.reference.type": "attestation-manifest"},
                }
            ]
        }
    )
    memory = {":latest": old, ":" + previous: old}
    for a in images.PLATFORMS:
        memory["@" + images.digest(a.encode())] = images.encode(
            {
                "architecture": a,
                "os": "linux",
                "config": {"Labels": {images.LABEL + "version": previous}},
            }
        )
    for item in json.loads(index)["manifests"]:
        memory["@" + item["digest"]] = images.blob(tmp_path / "index", item).read_bytes()
    writes = []

    def inspect(ref, *, optional=False, config=False):
        return memory.get(ref) if optional else memory[ref]

    def push(source, tag):
        if tag == "latest":
            assert source.endswith("@" + images.digest(index))
        else:
            assert ":" + tag not in memory
        writes.append(tag)
        memory[":" + tag] = index

    monkeypatch.setattr(images, "inspect_remote", inspect)
    monkeypatch.setattr(images, "copy_index", push)
    return index, memory, writes


def test_publish_partial_failure_retry_and_no_rewrite(registry, tmp_path, monkeypatch):
    index, memory, writes = registry
    verify = images.verify_remote

    def interrupt(*args):
        raise TimeoutError

    monkeypatch.setattr(images, "verify_remote", interrupt)
    with pytest.raises(TimeoutError):
        images.publish(VERSION, index, tmp_path)
    assert writes == [VERSION] and memory[":latest"] != index
    monkeypatch.setattr(images, "verify_remote", verify)
    for _ in range(2):
        images.publish(VERSION, index, tmp_path)
    assert memory[":latest"] == memory[":" + VERSION] == index
    assert writes == [VERSION, "latest"]


@pytest.mark.parametrize("case", ["collision", "older", "invalid_latest", "race", "bad_remote"])
def test_stop_before_unsafe_promotion(case, registry, tmp_path, monkeypatch):
    index, memory, writes = registry
    version = VERSION
    if case == "collision":
        memory[":" + version] = b"different"
    elif case == "older":
        version = "2.8.11"
    elif case == "invalid_latest":
        memory[":latest"] = images.encode({"manifests": []})
    elif case == "race":
        original = images.copy_index

        def competing_writer(*args):
            original(*args)
            memory[":latest"] = b"moved"

        monkeypatch.setattr(images, "copy_index", competing_writer)
    else:
        memory["@" + json.loads(index)["manifests"][0]["digest"]] = b"bad"
    with pytest.raises(ValueError):
        images.publish(version, index, tmp_path)
    assert writes == ([VERSION] if case in {"race", "bad_remote"} else [])


@pytest.mark.parametrize("reason", [b"unauthorized", b"timeout", b"too many requests"])
def test_registry_failure_does_not_authorise_creation(monkeypatch, reason):
    monkeypatch.setattr(
        images.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1, stderr=reason)
    )
    with pytest.raises(RuntimeError):
        images.inspect_remote(":" + VERSION, optional=True)


@pytest.mark.parametrize("value", ["v2.10.0", "2.01.0", "2.10", "-1.0.0", "1.0.0-rc", "1.0.0\n"])
def test_only_stable_versions(value):
    with pytest.raises(ValueError):
        release.numeric(value)


def _write_release_tree(tmp_path):
    for path, data in {
        "pyproject.toml": f'[project]\nversion = "{VERSION}"',
        "package.json": json.dumps({"version": VERSION}),
        "frontend/package.json": json.dumps({"version": VERSION}),
        "backend/signal_arcade/__init__.py": f'__version__ = "{VERSION}"',
        "Dockerfile": f"ARG SIGNAL_ARCADE_VERSION={VERSION}",
        "README.md": (
            "This guide installs the published **v2.9.9** image.\n"
            f"version-v{VERSION}-badge\nimage: nicxx2/signal-arcade:2.9.9\n"
            "SIGNAL_ARCADE_IMAGE=nicxx2/signal-arcade:2.9.9"
        ),
        "CHANGELOG.md": f"## {VERSION} - 2026-01-01\n\n- Update\n\n## 2.9.9 - 2025-01-01\n",
    }.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data)


def test_changelog_and_package_gate(tmp_path):
    _write_release_tree(tmp_path)
    assert release.notes(VERSION, tmp_path) == "- Update"
    for path, bad in [
        ("Dockerfile", VERSION),
        ("frontend/package.json", VERSION),
        ("CHANGELOG.md", "2026-01-01"),
        ("README.md", VERSION),
        ("README.md", "SIGNAL_ARCADE_IMAGE="),
    ]:
        target = tmp_path / path
        old = target.read_text()
        target.write_text(old.replace(bad, "Unreleased"))
        with pytest.raises(ValueError):
            release.notes(VERSION, tmp_path)
        target.write_text(old)


@pytest.mark.parametrize(
    "case",
    [
        "pass",
        "wrong_head",
        "skipped",
        "cancelled",
        "missing",
        "pending",
        "wrong_tag",
        "moved",
        "old",
    ],
)
def test_exact_source_and_ci(case, monkeypatch):
    jobs = [
        {"name": name, "status": "completed", "conclusion": "success"}
        for name in sorted(release.REQUIRED)
    ]
    if case in {"skipped", "cancelled"}:
        jobs[0]["conclusion"] = case
    if case == "missing":
        jobs.pop()

    def read(path):
        if path == "branches/main":
            return {"protected": True, "commit": {"sha": "moved" if case == "moved" else SHA}}
        if path.startswith("commits/"):
            return {"sha": "wrong" if case == "wrong_tag" else SHA}
        if path.startswith("actions/workflows/"):
            return {
                "workflow_runs": [
                    {
                        "id": 1,
                        "head_branch": "main",
                        "event": "push",
                        "status": "pending" if case == "pending" else "completed",
                        "head_sha": "other" if case == "wrong_head" else SHA,
                        "conclusion": "success",
                    }
                ]
            }
        if path.startswith("actions/runs/"):
            return {"jobs": jobs, "total_count": len(jobs)}
        if path == "releases?per_page=100":
            return []
        assert path == "releases/latest"
        return {
            "tag_name": "v3.0.0" if case == "old" else "v2.9.9",
            "draft": False,
            "prerelease": False,
        }

    monkeypatch.setattr(release, "api", read)
    monkeypatch.setattr(release, "notes", lambda version: "notes")
    if case == "pass":
        assert release.candidate("v" + VERSION, SHA) == "notes"
    else:
        with pytest.raises(ValueError):
            release.candidate("v" + VERSION, SHA)


def test_github_creation_is_idempotent_and_refuses_drafts(monkeypatch):
    releases = []
    tag = "v" + VERSION
    url = release.SOURCE + "/releases/tag/" + tag

    def fake(path, payload=None):
        if path.startswith("commits/"):
            return {"sha": SHA}
        if path == "releases?per_page=100":
            return copy.deepcopy(releases)
        if path == "releases":
            releases.append({**payload, "id": 1, "html_url": url})
        return releases[0]

    monkeypatch.setattr(release, "api", fake)
    args = (tag, SHA, "notes", images.digest(b"index"))
    for _ in range(2):
        assert release.publish_github(*args) == url
    assert len(releases) == 1
    releases[0]["draft"] = True
    with pytest.raises(ValueError, match="draft"):
        release.publish_github(*args)


def test_workflow_preserves_ci_and_limits_publish_authority():
    root = Path(__file__).resolve().parents[1] / ".github/workflows"
    ci = (root / "ci.yml").read_text()
    workflow = (root / "release.yml").read_text()
    for name in release.REQUIRED:
        assert f"\n  {name}:\n" in ci
    assert "write" not in ci and "pull_request_target" not in ci + workflow
    assert workflow.count("environment: dockerhub-release") == 2
    assert workflow.count("id-token: write") == 2
    assert workflow.count("contents: write") == 1
    assert "cancel-in-progress: false" in workflow
    assert "password:" not in workflow
    assert "docker build" not in workflow.split("  login:", 1)[1]
    assert "needs: [source, prepare, login]" in workflow
    for line in (ci + workflow).splitlines():
        if "uses: " in line:
            assert len(bytes.fromhex(line.split("@")[1].split()[0])) == 20


def test_unreleased_main_rehearsal_keeps_published_pin(tmp_path, monkeypatch):
    prior = "2.9.9"
    _write_release_tree(tmp_path)
    (tmp_path / "README.md").write_text(
        f"This guide installs the published **v{prior}** image.\n"
        f"v{VERSION} — development candidate\nversion-v{VERSION}-badge\n"
        f"image: nicxx2/signal-arcade:{prior}\nSIGNAL_ARCADE_IMAGE=nicxx2/signal-arcade:{prior}"
    )
    (tmp_path / "CHANGELOG.md").write_text(
        f"## {VERSION} - Unreleased\n\n- Update\n\n## {prior} - 2026-01-01\n"
    )

    def read(path):
        return {
            "branches/main": {"protected": True, "commit": {"sha": SHA}},
            "releases?per_page=100": [],
            "releases/latest": {"tag_name": "v" + prior, "draft": False, "prerelease": False},
        }[path]

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(release, "api", read)
    monkeypatch.setattr(release, "verify_ci", lambda sha: None)

    def rehearse():
        return release.candidate("v" + VERSION, SHA, preflight=True)

    assert rehearse() == "- Update"
    with pytest.raises(ValueError):
        release.notes(VERSION)
    for path, old in [
        ("README.md", prior),
        ("README.md", "development candidate"),
        ("CHANGELOG.md", prior),
        ("CHANGELOG.md", "Unreleased"),
    ]:
        target = tmp_path / path
        data = target.read_text()
        target.write_text(data.replace(old, "3.0.0"))
        with pytest.raises(ValueError):
            rehearse()
        target.write_text(data)


def test_dating_release_does_not_move_installation_pin(tmp_path):
    _write_release_tree(tmp_path)
    prior = "2.9.9"
    readme = tmp_path / "README.md"
    assert release.notes(VERSION, tmp_path) == "- Update"
    assert release.notes(VERSION, tmp_path, published=prior) == "- Update"
    readme.write_text(readme.read_text().replace(prior, VERSION))
    with pytest.raises(ValueError):
        release.notes(VERSION, tmp_path, published=prior)


def test_compact_installations_use_only_equivalent_application_defaults(monkeypatch):
    from signal_arcade.config import Settings

    # Ignore the developer's environment and .env. Compare with real typed defaults.
    for key in list(os.environ):
        if key.upper().startswith("SIGNAL_ARCADE_"):
            monkeypatch.delenv(key)
    settings = Settings(_env_file=None)
    readme = Path("README.md").read_text()
    version = release.installation(readme)
    compact = overview.stack(version)
    for document in (readme, Path("DOCKERHUB.md").read_text()):
        assert re.findall(overview.FENCE, document, re.M | re.S) == [compact]
    assert compact.count(":?") == 1
    assert "SIGNAL_ARCADE_ADMIN_PASSWORD:?" in compact
    assert settings.demo_mode is False
    assert "SIGNAL_ARCADE_DEMO_MODE: ${SIGNAL_ARCADE_DEMO_MODE:-false}" in compact
    assert "HOST_IP:-127.0.0.1" in compact
    assert "OLLAMA_URL:-http://ollama:11434" in compact
    assert "OLLAMA_ACCELERATOR:-cpu" in compact
    assert "read_only: true" in compact and "healthcheck:" in compact
    assert "cap_drop:" in compact and "no-new-privileges:true" in compact

    for key, raw in overview.omitted_defaults().items():
        assert key not in compact
        value = getattr(settings, key.removeprefix("SIGNAL_ARCADE_").lower())
        if key == "SIGNAL_ARCADE_JUPITER_API_KEY":
            # The provider treats both an empty key and None as unconfigured.
            assert raw == "" and value is None
        elif isinstance(value, bool):
            assert raw == str(value).lower()
        else:
            assert raw == str(value)


@pytest.mark.parametrize("filename", ["README.md", "DOCKERHUB.md"])
def test_compact_examples_reject_drift(tmp_path, filename):
    for name in (
        "README.md",
        "DOCKERHUB.md",
        "compose.image.yaml",
        "CHANGELOG.md",
        "pyproject.toml",
    ):
        shutil.copyfile(name, tmp_path / name)
    overview.prepare(tmp_path)
    path = tmp_path / filename
    original = path.read_text()
    for before, after in (
        ("HOST_IP:-127.0.0.1", "HOST_IP:-0.0.0.0"),
        ("read_only: true", "read_only: false"),
        ("ADMIN_PASSWORD:?", "ADMIN_PASSWORD:-"),
        ("- ALL", "- NET_ADMIN"),
        ("signal-arcade-data}:/data", "other}:/data"),
        ("DEMO_MODE:-false", "DEMO_MODE:-true"),
        ("unless-stopped", "no"),
        ("ollama", "different-service"),
        ("max-size:", "wrong-size:"),
        ("healthcheck:", "other:"),
        ("SIGNAL_ARCADE_IMAGE:-nicxx2/signal-arcade:", "SIGNAL_ARCADE_IMAGE:-unknown:"),
    ):
        altered = original.replace(before, after)
        assert altered != original
        path.write_text(altered)
        with pytest.raises(ValueError):
            overview.prepare(tmp_path)


def test_compact_stack_requires_mainnet_default_and_demo_override(tmp_path):
    source = Path("compose.image.yaml").read_text()
    line = next(line for line in source.splitlines() if "SIGNAL_ARCADE_DEMO_MODE:" in line)
    for replacement in (
        "",
        line + "\n" + line,
        line.replace("false", "true"),
        line.replace("${SIGNAL_ARCADE_DEMO_MODE:-false}", "false"),
    ):
        (tmp_path / "compose.image.yaml").write_text(source.replace(line, replacement))
        with pytest.raises(ValueError, match="SIGNAL_ARCADE_DEMO_MODE"):
            overview.stack(VERSION, tmp_path)


def test_compact_omissions_reject_changed_mappings(tmp_path):
    source = Path("compose.image.yaml").read_text()
    line = next(line for line in source.splitlines() if "SIGNAL_ARCADE_LOG_LEVEL:" in line)
    for replacement in ("", line + "\n" + line, line.replace("LEVEL:-", "LEVEL_TYPO:-")):
        (tmp_path / "compose.image.yaml").write_text(source.replace(line, replacement))
        with pytest.raises(ValueError, match="application defaults"):
            overview.stack(VERSION, tmp_path)


def test_overview_integrity_and_boundaries(tmp_path):
    version, text = overview.prepare()
    overview.write_artifact(tmp_path / "one", version, text, SHA)
    overview.write_artifact(tmp_path / "two", version, text, SHA)
    for line in (tmp_path / "one" / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split()
        for directory in ("one", "two"):
            assert images.digest((tmp_path / directory / name).read_bytes()) == "sha256:" + digest
    overview.check_limits("a" * 100, "b" * 25000)
    for bad in ("a" * 101, "é" * 51):
        with pytest.raises(ValueError):
            overview.check_limits(bad, text)
    for bad in ("x" * 25001, "é" * 12501):
        with pytest.raises(ValueError):
            overview.check_limits("ok", bad)
    for bad in (
        "read_only: true",
        "SIGNAL_ARCADE_ADMIN_PASSWORD:?",
        "restart: unless-stopped",
        "signal-arcade-models:",
        "127.0.0.1",
        "ollama:",
        f":{version}",
        f"tag/v{version}",
    ):
        assert bad in text
        with pytest.raises(ValueError):
            overview.validate(text.replace(bad, ""), version)


def test_overview_recovery_requires_matching_release_and_both_tags(registry, monkeypatch):
    index, memory, writes = registry
    public = {
        "tag_name": "v" + VERSION,
        "draft": False,
        "prerelease": False,
        "body": f"Release\n\nSource commit `{SHA}`\n\nDocker index `{images.digest(index)}`",
    }
    latest = memory[":latest"]

    def read(path):
        return {"releases/latest": public, "commits/refs/tags/v" + VERSION: {"sha": SHA}}[path]

    monkeypatch.setattr(release, "api", read)
    overview.check_installation(VERSION, "2.9.9")
    with pytest.raises(KeyError):
        overview.check_installation(VERSION, VERSION)
    with pytest.raises(KeyError):
        overview.ready(VERSION, SHA)
    memory[":" + VERSION] = index
    inspect = images.inspect_remote

    def metadata(ref, *, config=False, optional=False):
        if config:
            arch = next(
                m["platform"]["architecture"]
                for m in json.loads(index)["manifests"]
                if "@" + m["digest"] == ref
            )
            return images.encode(
                {
                    "architecture": arch,
                    "os": "linux",
                    "config": {"Labels": {images.LABEL + "version": VERSION}},
                }
            )
        return inspect(ref, optional=optional)

    monkeypatch.setattr(images, "inspect_remote", metadata)
    with pytest.raises(ValueError, match="Latest"):
        overview.ready(VERSION, SHA)
    memory[":latest"] = index
    for change in ({"tag_name": "v2.11.0"}, {"draft": True}, {"body": "interrupted"}):
        with monkeypatch.context() as change_context:
            for field, value in change.items():
                change_context.setitem(public, field, value)
            with pytest.raises(ValueError):
                overview.ready(VERSION, SHA)
    for _ in range(2):
        overview.check_installation(VERSION, VERSION)
        overview.ready(VERSION, SHA)
    assert not writes and memory[":2.9.9"] == latest
