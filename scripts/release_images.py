"""Combine tested OCI image layouts and publish only their verified content."""

import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from scripts.release import SOURCE, numeric, require

IMAGE = "docker.io/nicxx2/signal-arcade"
PLATFORMS = ("amd64", "arm64")
OCI = "application/vnd.oci.image"
INDEX = OCI + ".index.v1+json"
MANIFEST = OCI + ".manifest.v1+json"
CONFIG = OCI + ".config.v1+json"
REF = "org.opencontainers.image.ref.name"
LABEL = "org.opencontainers.image."


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def blob(directory, descriptor):
    value = descriptor["digest"]
    require(re.fullmatch("sha256:[0-9a-f]{64}", value), "Invalid blob digest")
    path = directory / "blobs/sha256" / value[7:]
    require(
        path.is_file() and not path.is_symlink() and path.stat().st_size == descriptor["size"],
        "Missing or truncated blob",
    )
    with path.open("rb") as src:
        require(hashlib.file_digest(src, "sha256").hexdigest() == value[7:], "Blob changed")
    return path


def store(directory, data, kind):
    value = digest(data)
    (directory / "blobs/sha256" / value[7:]).write_bytes(data)
    return {"mediaType": kind, "digest": value, "size": len(data)}


def archive_image(archive, directory, image_id):
    """Preserve Docker's exact tested config including Healthcheck.

    Archive members are read as streams, never extracted by their supplied names.
    Gzip each layer deterministically and verify its original uncompressed diff ID.
    """
    blobs = directory / "blobs/sha256"
    blobs.mkdir(parents=True)
    with tarfile.open(archive, "r:") as tar:
        (image,) = json.load(tar.extractfile("manifest.json"))
        raw = tar.extractfile(image["Config"]).read()
        require(digest(raw) == image_id, "Archive differs from tested image")
        config = store(directory, raw, CONFIG)
        layers = []
        diff_ids = json.loads(raw)["rootfs"]["diff_ids"]
        for member, diff_id in zip(image["Layers"], diff_ids, strict=True):
            stream = tar.extractfile(member)
            if stream.peek(2)[:2] == b"\x1f\x8b":
                stream = gzip.GzipFile(fileobj=stream)
            source_hash = hashlib.sha256()
            path = directory / "layer.gz"
            with (
                path.open("wb") as target,
                gzip.GzipFile(
                    filename="", fileobj=target, mode="wb", compresslevel=6, mtime=0
                ) as output,
            ):
                while data := stream.read(1024 * 1024):
                    source_hash.update(data)
                    output.write(data)
            require(
                "sha256:" + source_hash.hexdigest() == diff_id, "Layer differs from tested image"
            )
            with path.open("rb") as layer:
                value = hashlib.file_digest(layer, "sha256").hexdigest()
            layers.append(
                {
                    "mediaType": OCI + ".layer.v1.tar+gzip",
                    "digest": "sha256:" + value,
                    "size": path.stat().st_size,
                }
            )
            path.replace(blobs / value)
    manifest = store(
        directory,
        encode({"schemaVersion": 2, "mediaType": MANIFEST, "config": config, "layers": layers}),
        MANIFEST,
    )
    (directory / "oci-layout").write_bytes(encode({"imageLayoutVersion": "1.0.0"}))
    (directory / "index.json").write_bytes(
        encode({"schemaVersion": 2, "mediaType": INDEX, "manifests": [manifest]})
    )


def platform_image(directory, arch, version, sha, output=None):
    """Check all bytes, not just the tag and platform reported by a builder."""
    require(arch in PLATFORMS, "Unsupported architecture")
    index = json.loads((directory / "index.json").read_bytes())
    require(index["schemaVersion"] == 2, "Unexpected OCI layout")
    (desc,) = index["manifests"]
    require(desc["mediaType"] == MANIFEST, "Expected exactly one native image")
    manifest = json.loads(blob(directory, desc).read_bytes())
    require(
        manifest["schemaVersion"] == 2 and manifest["config"]["mediaType"] == CONFIG,
        "Expected OCI image config",
    )
    config = json.loads(blob(directory, manifest["config"]).read_bytes())
    require(config["os"] == "linux" and config["architecture"] == arch, "Platform mismatch")
    labels = config["config"]["Labels"]
    for field, value in (("revision", sha), ("version", version), ("source", SOURCE)):
        require(labels[LABEL + field] == value, f"Wrong image {field}")
    require(config["config"]["User"] == "arcade", "Unexpected runtime user")
    check = config["config"].get("Healthcheck", {}).get("Test", [])
    require(
        check and check[0] in {"CMD", "CMD-SHELL"} and "/api/v1/health" in " ".join(check),
        "Missing runtime healthcheck",
    )
    require(
        manifest["layers"] and len(manifest["layers"]) == len(config["rootfs"]["diff_ids"]),
        "Incomplete layer set",
    )
    for layer in manifest["layers"]:
        require(
            layer["mediaType"] in {OCI + ".layer.v1.tar+gzip", OCI + ".layer.v1.tar"}
            and not layer.get("urls"),
            "Unexpected image layer",
        )
        blob(directory, layer)
    if output:
        for item in (desc, manifest["config"], *manifest["layers"]):
            filename = item["digest"][7:]
            target = output / "blobs/sha256" / filename
            if not target.exists():
                shutil.copyfile(directory / "blobs/sha256" / filename, target)
    platform = {"architecture": arch, "os": "linux"}
    return (
        {
            "mediaType": MANIFEST,
            "digest": desc["digest"],
            "size": desc["size"],
            "platform": platform,
        },
        manifest["config"]["digest"],
    )


def assemble(inputs, output, version, sha):
    (output / "blobs/sha256").mkdir(parents=True)
    descriptors = [
        platform_image(inputs / arch, arch, version, sha, output)[0] for arch in PLATFORMS
    ]
    index = encode({"schemaVersion": 2, "mediaType": INDEX, "manifests": descriptors})
    value = digest(index)
    (output / "blobs/sha256" / value[7:]).write_bytes(index)
    (output / "oci-layout").write_bytes(encode({"imageLayoutVersion": "1.0.0"}))
    (output / "index.json").write_bytes(
        encode(
            {
                "schemaVersion": 2,
                "mediaType": INDEX,
                "manifests": [
                    {
                        "mediaType": INDEX,
                        "digest": value,
                        "size": len(index),
                        "annotations": {REF: "tested"},
                    }
                ],
            }
        )
    )
    return index


def inspect_remote(ref, *, config=False, optional=False):
    mode = "--config" if config else "--raw"
    result = subprocess.run(  # noqa: S603
        [shutil.which("skopeo") or "skopeo", "inspect", mode, "docker://" + IMAGE + ref],
        capture_output=True,
        timeout=90,
    )
    if result.returncode:
        # A denial, timeout or rate limit never means a tag is free.
        if optional and b"manifest unknown" in result.stderr.lower():
            return None
        raise RuntimeError(f"Unable to verify registry reference {ref}")
    return result.stdout


def registry_version(index):
    versions = set()
    seen = set()
    for item in json.loads(index)["manifests"]:
        platform = item["platform"]
        arch = platform["architecture"]
        if (
            arch == platform["os"] == "unknown"
            and item.get("annotations", {}).get("vnd.docker.reference.type")
            == "attestation-manifest"
        ):
            continue
        require(
            platform["os"] == "linux" and arch in PLATFORMS and arch not in seen,
            "Unrecognised latest platforms",
        )
        seen.add(arch)
        require(re.fullmatch("sha256:[0-9a-f]{64}", item["digest"]), "Bad remote descriptor")
        config = json.loads(inspect_remote("@" + item["digest"], config=True))
        require(config["architecture"] == arch and config["os"] == "linux", "Wrong platform")
        versions.add(config["config"]["Labels"][LABEL + "version"])
    require(seen == set(PLATFORMS) and len(versions) == 1, "Ambiguous latest version")
    previous = versions.pop()
    numeric(previous)
    require(inspect_remote(":" + previous) == index, "Latest is not a verified numeric image")
    return previous


def copy_index(source, tag):
    subprocess.run(  # noqa: S603
        [
            shutil.which("skopeo") or "skopeo",
            "copy",
            "--all",
            "--preserve-digests",
            source,
            f"docker://{IMAGE}:{tag}",
        ],
        check=True,
        timeout=1200,
    )


def verify_remote(version, index):
    require(inspect_remote(":" + version) == index, "Numeric digest mismatch")
    for item in json.loads(index)["manifests"]:
        raw = inspect_remote("@" + item["digest"])
        require(len(raw) == item["size"] and digest(raw) == item["digest"], "Bad remote manifest")


def publish(version, index, directory):
    target = numeric(version)
    existing = inspect_remote(":" + version, optional=True)
    require(existing is None or existing == index, "Immutable version already differs")
    latest = inspect_remote(":latest")
    if latest != index:
        require(numeric(registry_version(latest)) < target, "Refusing to roll latest back")
    if existing is None:
        # Registry immutability is required to close the external-writer race.
        copy_index(f"oci:{directory}:tested", version)
    verify_remote(version, index)
    current = inspect_remote(":latest")
    if current != index:
        require(current == latest, "Latest moved during publication")
        copy_index(f"docker://{IMAGE}@{digest(index)}", "latest")
    verify_remote(version, index)
    require(inspect_remote(":latest") == index, "Latest digest mismatch")


def main():
    mode, location, version = sys.argv[1:4]
    numeric(version)
    sha = os.environ["GITHUB_SHA"]
    path = Path(location)
    if mode == "platform":
        archive_image(Path(sys.argv[5]), path, sys.argv[6])
        require(
            platform_image(path, sys.argv[4], version, sha)[1] == sys.argv[6],
            "Platform ID mismatch",
        )
        return
    require(mode in {"prepare", "publish", "verify"}, "Unknown phase")
    # Reconstruct the index independently from the same immutable artifacts after approval.
    output = Path(os.environ["RUNNER_TEMP"]) / ("index-" + mode)
    index = assemble(path, output, version, sha)
    value = digest(index)
    if mode != "prepare":
        require(value == os.environ["INDEX_DIGEST"], "Approved index changed")
    if mode == "publish":
        require(os.environ["GITHUB_REF"] == "refs/tags/v" + version, "Not a release tag")
        publish(version, index, output)
    elif mode == "verify":
        verify_remote(version, index)
        require(inspect_remote(":latest") == index, "Latest digest mismatch")
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        print(f"**{mode}** `{IMAGE}:{version}` — `{value}`", file=summary)
        for item in json.loads(index)["manifests"]:
            print(f"- linux/{item['platform']['architecture']} `{item['digest']}`", file=summary)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as outputs:
        print(f"digest={value}", file=outputs)


if __name__ == "__main__":
    main()
