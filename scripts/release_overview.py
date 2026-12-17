"""Prepare and check Docker Hub text. No write access to any remote service."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

from scripts import release, release_images
from scripts.release import STABLE, installation, numeric, require

SHORT = "Local-first Solana paper trading, learning and Champion comparisons for Pump and PumpSwap"
HEADER = rf"^## Published release · v({STABLE})$"
FENCE = r"^```yaml\n(.*?)^```$"


def check_limits(short, overview):
    for text, limit in ((short, 100), (overview, 25_000)):
        require(
            text.strip() and len(text) <= limit and len(text.encode("utf-8")) <= limit,
            f"Empty text or Docker Hub limit exceeded ({limit} characters and UTF-8 bytes)",
        )


# Only these application mappings may be left to Settings. The backend suite
# checks their values against the real defaults without inheriting a local .env.
DEFAULTED = frozenset(
    "SIGNAL_ARCADE_" + name
    for name in [
        "DIAGNOSTICS_ENABLED",
        "LOG_LEVEL",
        "SOLANA_HTTP",
        "SOLANA_WS",
        "JUPITER_BASE",
        "JUPITER_API_KEY",
        "OLLAMA_MODEL",
        "DECISION_COOLDOWN_SECONDS",
        "STALE_MARKET_SECONDS",
        "ENTRY_LATENCY_MS",
        "EXIT_LATENCY_MS",
        "NETWORK_FEE_LAMPORTS",
        "PRIORITY_FEE_LAMPORTS",
        "PUMP_FEE_BPS",
        "CANDIDATE_WINDOW_MINUTES",
        "RAW_TRADE_RETENTION_HOURS",
        "EQUITY_SAMPLE_SECONDS",
        "POSITION_MARK_STALE_SECONDS",
        "EVENT_QUEUE_MAX",
        "EVENT_BATCH_SIZE",
        "EVENT_BATCH_WAIT_MS",
        "LEARNING_RESERVE_REFRESH_ENABLED",
        "LEARNING_RESERVE_REFRESH_INTERVAL_SECONDS",
        "LEARNING_RESERVE_REFRESH_BATCH_SIZE",
    ]
)
DEFAULT_LINE = re.compile(r"^      (SIGNAL_ARCADE_\w+): \$\{\1:-([^}\n]*)\}\n", re.M)


def omitted_defaults(root=Path(".")):
    yaml = (root / "compose.image.yaml").read_text()
    pairs = [(key, value) for key, value in DEFAULT_LINE.findall(yaml) if key in DEFAULTED]
    require(
        len(pairs) == len(DEFAULTED) and dict(pairs).keys() == DEFAULTED,
        "Review missing, duplicate or changed application defaults",
    )
    return dict(pairs)


def stack(version, root=Path(".")):
    numeric(version)
    yaml = (root / "compose.image.yaml").read_text()
    demo_defaults = [
        value for key, value in DEFAULT_LINE.findall(yaml) if key == "SIGNAL_ARCADE_DEMO_MODE"
    ]
    require(demo_defaults == ["false"], "Review the SIGNAL_ARCADE_DEMO_MODE mapping")
    for old, new in (
        ("nicxx2/signal-arcade:latest", f"nicxx2/signal-arcade:{version}"),
        ("HOST_IP:-0.0.0.0", "HOST_IP:-127.0.0.1"),
    ):
        require(yaml.count(old) == 1, f"Review Compose default {old}")
        yaml = yaml.replace(old, new)
    defaults = omitted_defaults(root)
    yaml = DEFAULT_LINE.sub(lambda m: "" if m[1] in defaults else m[0], yaml)
    return re.sub(r"\A(?:#[^\n]*\n)+", "", yaml)


def check_example(text, version, root=Path(".")):
    require(
        re.findall(FENCE, text, re.M | re.S) == [stack(version, root)],
        "Incomplete or changed stack",
    )


def validate(text, version, root=Path(".")):
    check_limits(SHORT, text)
    require(re.findall(HEADER, text, re.M) == [version], "Wrong overview version")
    check_example(text, version, root)
    refs = re.findall(rf"/(?:tag|tree|blob)/v({STABLE})(?=[/)])", text)
    require(
        set(refs) == {version}
        and f"[Release notes]({release.SOURCE}/releases/tag/v{version})" in text
        and f"[Documentation]({release.SOURCE}/tree/v{version}/docs)" in text,
        "Inconsistent overview links",
    )
    require(text.count("```") == 2 and text.endswith("\n"), "Incomplete Markdown")


def prepare(root=Path(".")):
    """Use published prose and links as the template. Change only release-specific sections."""
    version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    readme = (root / "README.md").read_text()
    current = installation(readme)
    check_example(readme, current, root)
    text = (root / "DOCKERHUB.md").read_text()
    validate(text, current, root)
    if current != version:
        require(numeric(current) < numeric(version), "Refusing an older overview")
        sections = re.split("^## ", (root / "CHANGELOG.md").read_text(), flags=re.M)
        require(
            sections[1].startswith(version + " - ") and sections[2].startswith(current + " - "),
            "Unexpected release order",
        )
        intro = sections[1].partition("\n")[2].strip().partition("\n\n")[0]
        require(intro and not intro.startswith("#"), "Missing release summary")
        start = text.index("## Published release")
        end = text.index("[Release notes]", start)
        text = text[:start] + f"## Published release · v{version}\n\n{intro}\n\n" + text[end:]
        text = text.replace("/v" + current, "/v" + version)
        text = text.replace(stack(current, root), stack(version, root))
        validate(text, version, root)
    return version, text


def write_artifact(directory, version, text, revision):
    validate(text, version)
    require(re.fullmatch("[a-f0-9]{40}", revision), "Expected exact source revision")
    directory.mkdir(parents=True, exist_ok=False)
    files = {"DOCKERHUB.md": text, "short.txt": SHORT, "source.txt": f"v{version} {revision}\n"}
    lines = []
    for name, value in files.items():
        data = value.encode("utf-8")
        (directory / name).write_bytes(data)
        lines.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")
    (directory / "SHA256SUMS").write_text("".join(lines))


def ready(version, revision):
    """Read-only precondition for updating documentation from the tagged checkout."""
    numeric(version)
    require(re.fullmatch("[a-f0-9]{40}", revision), "Invalid source SHA")
    index = release_images.inspect_remote(":" + version)
    require(release_images.registry_version(index) == version, "Unexpected image version")
    release_images.verify_remote(version, index)
    item = release.api("releases/latest")
    require(
        item["tag_name"] == "v" + version
        and not item["draft"]
        and not item["prerelease"]
        and release.api("commits/refs/tags/v" + version)["sha"] == revision
        and item["body"]
        .replace("\r\n", "\n")
        .endswith(f"Source commit `{revision}`\n\nDocker index `{release_images.digest(index)}`"),
        "Missing or superseded GitHub release",
    )
    require(release_images.inspect_remote(":latest") == index, "Latest does not match")


def check_compose(text, version):
    """Compare normalized Compose models, including all runtime hardening and volumes."""

    def config(data, **options):
        command = [
            shutil.which("docker") or "docker",
            "compose",
            "--env-file",
            "/dev/null",
            "--project-name",
            "overview",
            "-f",
            "-",
            "config",
            "--format",
            "json",
        ]
        process = subprocess.run(  # noqa: S603
            command,
            input=data,
            text=True,
            capture_output=True,
            timeout=30,
            check=True,
            env={
                "PATH": os.environ["PATH"],
                "SIGNAL_ARCADE_ADMIN_PASSWORD": "validation-only",
                **options,
            },
        )
        return json.loads(process.stdout)

    expected = config(
        Path("compose.image.yaml").read_text(),
        SIGNAL_ARCADE_IMAGE=f"nicxx2/signal-arcade:{version}",
        SIGNAL_ARCADE_HOST_IP="127.0.0.1",
        SIGNAL_ARCADE_DEMO_MODE="false",
    )
    check_example(text, version)
    example = re.findall(FENCE, text, re.M | re.S)[0]
    # Account for exactly the reviewed omissions, leaving the full normalized
    # service definitions (including both sets of runtime protections) comparable.
    environment = expected["services"]["signal-arcade"]["environment"]
    for key, value in omitted_defaults().items():
        require(environment.pop(key, None) == value, f"Unexpected Compose default for {key}")
    require(config(example) == expected, "Rendered Compose configuration changed")
    environment["SIGNAL_ARCADE_DEMO_MODE"] = "true"
    require(
        config(example, SIGNAL_ARCADE_DEMO_MODE="true") == expected,
        "Demo override must change only the market source",
    )


def check_installation(version, pin):
    # After publication the documentation-only change can point at the new
    # image. Require independent hosted proof before accepting that change.
    if pin == version:
        ready(version, release.api("commits/refs/tags/v" + version)["sha"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--compose", action="store_true")
    parser.add_argument("--check-published", action="store_true")
    parser.add_argument("--check-installation", action="store_true")
    parser.add_argument("--compare-copy", type=Path)
    args = parser.parse_args()
    version, text = prepare()
    if args.compose:
        readme = Path("README.md").read_text()
        current = installation(readme)
        check_compose(readme, current)
        check_compose(Path("DOCKERHUB.md").read_text(), current)
        check_compose(text, version)
    if args.check_installation:
        check_installation(version, installation(Path("README.md").read_text()))
    if args.compare_copy:
        for name, expected in (("DOCKERHUB.md", text), ("short.txt", SHORT)):
            require(
                (args.compare_copy / name).read_bytes() == expected.encode(), f"Mismatch in {name}"
            )
    if args.check_published:
        ready(version, args.revision or "")
    if args.output:
        write_artifact(args.output, version, text, args.revision or "")
    print(f"v{version} overview · {len(text)} characters · {len(text.encode())} bytes")


if __name__ == "__main__":
    main()
