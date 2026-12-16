"""Private, read-only diagnostic capture and offline NDJSON verification."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import ssl
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

TIERS = ("minute", "hour", "event")
MAX_LINE = 128 * 1024
MAX_ROWS = 43_200 + 8_760 + 100_000


class InvalidExport(ValueError):
    """Fixed messages only. The input may contain sensitive or untrusted text."""


def require(condition: object, message: str = "invalid diagnostic record") -> None:
    if not condition:
        raise InvalidExport(message)


def _mapping(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON key")
    return result


def _real(text: str) -> float:
    value = float(text)
    require(math.isfinite(value))
    return value


def _parse(raw: bytes) -> dict[str, Any]:
    try:
        row = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_mapping, parse_constant=_real, parse_float=_real
        )
    except (ValueError, RecursionError):
        raise InvalidExport("invalid JSON") from None
    require(isinstance(row, dict))
    return row


def _count(value: Any) -> bool:
    return type(value) is int and 0 <= value < 2**63


def _timestamp(value: Any) -> bool:
    return type(value) in (float, int) and 0 <= value < 1e12


def _boot(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{32}", value))


def _digest(row: dict[str, Any]) -> bytes:
    return hashlib.sha256(json.dumps(row, sort_keys=True, separators=(",", ":")).encode()).digest()


class Review:
    """One installation per review. Never add cumulative samples or rollups to minutes."""

    def __init__(self) -> None:
        self.minutes: dict[tuple[str, int], bytes] = {}
        self.events: dict[tuple[str, int, int], bytes] = {}
        self.publications: dict[tuple[str, str], tuple[int, set[int]]] = {}
        self.files: list[dict[str, Any]] = []
        self.overlaps = 0

    def _event(
        self, row: dict[str, Any], cutoff: float, counts: Counter[str], indexed: bool
    ) -> tuple[Any, ...] | None:
        require(isinstance(row.get("kind"), str) and row["kind"])
        origin = row.get("origin")
        if origin is None and not indexed:
            counts["legacy_events_without_identity"] += 1
            return None
        require(isinstance(origin, list) and len(origin) == 4)
        at, boot, seq, item = origin
        require(
            _timestamp(at)
            and at <= cutoff
            and _boot(boot)
            and _count(seq)
            and _count(item)
            and item < 8
        )
        key = (boot, seq, item)
        digest = _digest(row)
        if key in self.events:
            require(self.events[key] == digest, "conflicting event identity")
            self.overlaps += 1
        else:
            self.events[key] = digest
            if "publication" in row:
                group = row["publication"]
                require(isinstance(group, list) and len(group) == 3)
                name, index, expected = group
                require(isinstance(name, str) and 0 < len(name) <= 64)
                require(_count(index) and _count(expected) and index < expected)
                total, indices = self.publications.setdefault((boot, name), (expected, set()))
                require(expected == total and index not in indices, "contradictory publication")
                indices.add(index)
        return tuple(origin)

    def verify(
        self, lines: Iterable[bytes], *, expected_status: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        require(len(self.files) < 4, "review up to four files from one installation")
        counts: Counter[str] = Counter()
        status: dict[str, Any] = {}
        metadata = complete = indexed = False
        cutoff = 0.0
        stage = 0
        previous: tuple[Any, ...] | None = None
        last: dict[str, tuple[int, float, bytes]] = {}
        hours: set[int] = set()
        identities: set[tuple[str, int]] = set()
        builds: set[bytes] = set()
        contexts: set[bytes] = set()
        observed_ranges: dict[str, tuple[float, float]] = {}
        for raw in lines:
            require(len(raw) <= MAX_LINE and not complete, "oversized or trailing record")
            row = _parse(raw)
            kind = row.get("type")
            if not metadata:
                require(
                    kind == "metadata" and type(row.get("schema")) is int and row["schema"] == 1,
                    "unsupported or missing metadata",
                )
                status = row.get("status")
                cutoff = row.get("exported_at")
                require(
                    _timestamp(cutoff) and isinstance(status, dict) and _boot(status.get("boot"))
                )
                require(isinstance(status.get("version"), str) and status["version"])
                require(status.get("build") is None or isinstance(status["build"], str))
                if "histogram_upper_bounds_seconds" in row:
                    bounds = row["histogram_upper_bounds_seconds"]
                    require(isinstance(bounds, list) and all(_timestamp(v) for v in bounds))
                    require(bounds == [0.1, 0.25, 0.5, 1, 2, 5, 10, 30], "unsupported histogram")
                require(
                    expected_status is None
                    or all(
                        status.get(k) == expected_status.get(k)
                        for k in ("boot", "version", "build")
                    ),
                    "boot or build changed during export",
                )
                indexed = "event_origin" in row
                require(
                    not indexed or row["event_origin"] == ["interval_end", "boot", "seq", "item"]
                )
                metadata = True
                continue
            if kind == "export_incomplete":
                raise InvalidExport("server reported an incomplete export")
            if kind == "export_complete":
                require(
                    _count(row.get("rows")) and row["rows"] == sum(counts[k] for k in TIERS),
                    "trailer count mismatch",
                )
                require(_count(row.get("read_retries", 0)))
                complete = True
                continue
            require(kind in TIERS and TIERS.index(kind) >= stage, "unexpected record or tier order")
            if TIERS.index(kind) != stage:
                previous = None
                stage = TIERS.index(kind)
            counts[kind] += 1
            require(sum(counts[k] for k in TIERS) <= MAX_ROWS, "row limit exceeded")
            if kind == "event":
                cursor = self._event(row, cutoff, counts, indexed)
            else:
                start, end, boot, seq = (row.get(k) for k in ("start", "end", "boot", "seq"))
                require(
                    _timestamp(start)
                    and _timestamp(end)
                    and end <= cutoff
                    and _boot(boot)
                    and _count(seq)
                )
                require(isinstance(row.get("flags"), list) and isinstance(row.get("context"), dict))
                require(_timestamp(row.get("elapsed")) and isinstance(row.get("pipeline"), dict))
                first, latest = observed_ranges.get(kind, (start, end))
                observed_ranges[kind] = (min(first, start), max(latest, end))
                for field in ("processed", "enqueued", "shed", "expired", "reordered"):
                    if field in row["pipeline"]:
                        require(_count(row["pipeline"][field]))
                for lane in ("lag", "critical"):
                    histogram = row["pipeline"].get(lane + "_histogram")
                    if histogram is not None:
                        require(isinstance(histogram, list) and len(histogram) == 9)
                        require(all(_count(n) for n in histogram))
                        population = row["pipeline"].get(lane + "_count")
                        if population is not None:
                            require(_count(population))
                            if sum(histogram) != population:
                                counts[kind + "_histogram_mismatches"] += 1
                if kind == "hour":
                    hour = int(end // 3600)
                    require(hour not in hours, "duplicate hour")
                    hours.add(hour)
                    cursor = (start, "", hour)
                else:
                    cursor = (start, boot, seq)
                    key = (boot, seq)
                    require(key not in identities, "duplicate minute")
                    identities.add(key)
                    digest = _digest(row)
                    if key in self.minutes:
                        require(self.minutes[key] == digest, "conflicting minute identity")
                        self.overlaps += 1
                    self.minutes[key] = digest
                    context = _digest(row["context"])
                    contexts.add(context)
                    if row["context"].get("build"):
                        builds.add(_digest({"build": row["context"]["build"]}))
                    else:
                        counts["minutes_without_build"] += 1
                    if boot in last:
                        old_seq, old_end, old_context = last[boot]
                        require(old_seq != seq, "duplicate minute")
                        counts["sequence_discontinuities"] += int(seq != old_seq + 1)
                        counts["wall_discontinuities"] += int(start != old_end)
                        counts["context_changes"] += int(context != old_context)
                    last[boot] = (seq, end, context)
                    counts["gap_flags"] += int("recording_gap" in row["flags"])
                    counts["clock_flags"] += int("clock_jump" in row["flags"] or start > end)
                    omitted = row.get("omitted_events", 0)
                    require(_count(omitted))
                    counts["omitted_events"] += omitted
            if cursor is not None:
                require(previous is None or previous < cursor, "duplicate or out-of-order row")
                previous = cursor
        require(complete, "missing export_complete")
        ranges = status.get("ranges", {})
        require(isinstance(ranges, dict))
        mismatch = []
        time_mismatch = []
        for tier in TIERS:
            if tier in ranges:
                require(isinstance(ranges[tier], dict) and _count(ranges[tier].get("rows")))
                if counts[tier] != ranges[tier]["rows"]:
                    mismatch.append(tier)
                if tier != "event" and ("from" in ranges[tier] or "to" in ranges[tier]):
                    require("from" in ranges[tier] and "to" in ranges[tier])
                    pair = (ranges[tier]["from"], ranges[tier]["to"])
                    require(all(v is None or _timestamp(v) for v in pair))
                    if pair != observed_ranges.get(tier, (None, None)):
                        time_mismatch.append(tier)
        result = {
            "stream_complete": True,
            "recording_complete": None,
            "rows": {k: counts[k] for k in TIERS},
            "cached_count_disagreements": mismatch,
            "cached_range_disagreements": time_mismatch,
            "counts_unverified": [k for k in TIERS if k not in ranges],
            "minute_boot_count": len(last),
            "identified_builds": len(builds),
            "minute_contexts": len(contexts),
            "read_retries": row.get("read_retries"),
            "recording_enabled": status.get("enabled")
            if type(status.get("enabled")) is bool
            else None,
            "observations": {k: v for k, v in counts.items() if k not in TIERS and v},
        }
        self.files.append(result)
        return result

    def summary(self) -> dict[str, Any]:
        return {
            "downloads": self.files,
            "overlap_rows": self.overlaps,
            "unique_minutes": len(self.minutes),
            "unique_indexed_events": len(self.events),
            "incomplete_indexed_publications": sum(
                len(indices) != total for total, indices in self.publications.values()
            ),
        }


def _lines(chunks: Iterable[bytes]) -> Iterable[bytes]:
    pending = bytearray()
    for chunk in chunks:
        for i, part in enumerate(chunk.split(b"\n")):
            if i:
                yield bytes(pending)
                pending.clear()
            pending.extend(part)
            require(len(pending) <= MAX_LINE, "oversized line")
    if pending:
        yield bytes(pending)


def capture(
    client: httpx.Client, key: str, folder: Path, *, protected_proxy: bool = False
) -> dict[str, Any]:
    """The CLI creates an exclusive, private directory. Only verified captures get a manifest."""
    # A destination-bound proxy substitutes the opaque placeholder in transit.
    # The server still enforces the full reader token and scope in either mode.
    pattern = r"[!-~]{1,512}" if protected_proxy else r"[A-Za-z0-9_-]{32,128}"
    require(re.fullmatch(pattern, key), "invalid reader configuration")
    review = Review()
    before: dict[str, Any] = {}
    for name in ("diagnostics", "health", "snapshot", "diagnostics/export", "diagnostics"):
        filename = (
            "history.ndjson"
            if name.endswith("/export")
            else ("after.json" if name == "diagnostics" and before else name + ".json")
        )
        with client.stream(
            "GET",
            "/api/v1/" + name + ("?performance=true" if name == "snapshot" else ""),
            headers={"Authorization": "Bearer " + key},
            follow_redirects=False,
        ) as response:
            require(
                response.status_code == 200
                and response.headers.get("X-Signal-Access") == "diagnostics"
                and "set-cookie" not in response.headers,
                "reader access or response unavailable",
            )
            target = folder / filename
            with target.open("xb") as file:
                if name.endswith("/export"):
                    require(
                        response.headers.get("content-type", "").startswith("application/x-ndjson")
                    )

                    def saved_lines() -> Iterable[bytes]:
                        for line in _lines(response.iter_bytes(65536)):
                            file.write(line + b"\n")
                            yield line

                    review.verify(saved_lines(), expected_status=before)
                else:
                    data = bytearray()
                    for chunk in response.iter_bytes(65536):
                        data.extend(chunk)
                        require(len(data) <= 32 * 1024 * 1024, "snapshot exceeds reader limit")
                    body = _parse(bytes(data))
                    if name == "diagnostics":
                        require(
                            _boot(body.get("boot"))
                            and isinstance(body.get("version"), str)
                            and body["version"]
                        )
                        if before:
                            require(
                                all(
                                    body.get(k) == before.get(k)
                                    for k in ("boot", "build", "version", "economic_model")
                                ),
                                "capture context changed",
                            )
                            require(
                                (body.get("investigation") or {}).get("scope")
                                == (before.get("investigation") or {}).get("scope"),
                                "investigation scope changed",
                            )
                        else:
                            before = body
                    else:
                        require(
                            body.get("paper_only") is True
                            and before["version"] == body.get("version")
                        )
                        if name == "snapshot":
                            require(
                                isinstance(body.get("learning"), dict)
                                and isinstance(body.get("portfolio"), dict)
                            )
                            require("provider_settings" not in body)
                        else:
                            require(type(body.get("database_ok")) is bool)
                    file.write(data)
    report = review.summary()
    (folder / "verified.json").write_text(json.dumps(report))
    return report


def _private_target(folder: Path) -> bool:
    if folder.is_relative_to(Path(__file__).resolve().parents[1]):
        return False
    for parent in folder.parents:
        marker = parent / ".git"
        # A linked worktree uses a file. Some sandboxes mount an empty
        # read-only directory on temporary storage to prevent Git discovery.
        if marker.exists() and (not marker.is_dir() or any(marker.iterdir())):
            return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--capture", type=Path, metavar="NEW_PRIVATE_DIRECTORY")
    group.add_argument("--verify", type=Path, nargs="+", metavar="HISTORY")
    parser.add_argument(
        "--protected-proxy",
        action="store_true",
        help="Require the configured HTTPS proxy for a destination-bound reader placeholder",
    )
    args = parser.parse_args()
    try:
        if args.verify:
            review = Review()
            for path in args.verify:
                with path.open("rb") as file:
                    review.verify(_lines(iter(lambda: file.read(65536), b"")))
            report = review.summary()
        else:
            url = os.environ.get("SIGNAL_ARCADE_DIAGNOSTICS_URL", "")
            parts = urlsplit(url)
            require(
                parts.scheme == "https"
                and parts.hostname
                and not parts.username
                and not parts.password
                and parts.path in ("", "/")
                and not parts.query
                and not parts.fragment
                and not any(character.isspace() or ord(character) < 32 for character in url)
                and "@" not in url
                and "\\" not in url,
                "require a private HTTPS origin",
            )
            proxy = None
            if args.protected_proxy:
                proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
                require(proxy, "protected HTTPS proxy required")
                target = urlsplit(proxy)
                require(
                    target.scheme in ("http", "https")
                    and target.hostname
                    and target.path in ("", "/")
                    and not target.query
                    and not target.fragment,
                    "invalid HTTPS proxy configuration",
                )
            folder = args.capture.resolve()
            require(
                _private_target(folder),
                "use a private directory outside the checkout",
            )
            folder.mkdir(mode=0o700)
            with (
                tempfile.TemporaryDirectory(dir=folder) as temp,
                httpx.Client(
                    base_url=url,
                    # Explicit proxy selection prevents NO_PROXY from sending a
                    # protected placeholder directly to the destination.
                    proxy=proxy,
                    trust_env=False,
                    verify=ssl.create_default_context(
                        cafile=os.environ.get("SIGNAL_ARCADE_DIAGNOSTICS_CA")
                    ),
                    timeout=httpx.Timeout(60, connect=10),
                ) as client,
            ):
                report = capture(
                    client,
                    os.environ.get("SIGNAL_ARCADE_DIAGNOSTICS_TOKEN", ""),
                    Path(temp),
                    protected_proxy=args.protected_proxy,
                )
                Path(temp).rename(folder / "capture")
        print(json.dumps(report, indent=2))
    except InvalidExport as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print(
            "Investigation interrupted or unavailable. No complete capture confirmed.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
