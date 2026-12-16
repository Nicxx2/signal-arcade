"""Bounded spectator comparisons. Never an input to trading or qualification."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime, timedelta
from statistics import fmean, stdev
from typing import Any

from ..models import (
    CHECKPOINT_GRACE_SECONDS,
    LEARNING_EVIDENCE_SCHEMA_VERSION,
    ChallengerEvaluationReceipt,
    LearningCheckpoint,
    LearningEvidenceEpisode,
)

SKILLS = ("entry", "manipulation", "sizing", "exit")
HORIZONS = (60, 300, 600, 900, 1200)
WINDOW = 60
MINIMUM_PAIRS = 30
MINIMUM_COVERAGE = 0.70


def _finite(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _receipt(
    row: LearningEvidenceEpisode, skill: str, versions: dict[str, str]
) -> ChallengerEvaluationReceipt | None:
    version = versions.get(skill)
    receipt = row.challenger_evaluations.get(version or "")
    if (
        receipt is None
        or receipt.artifact_version != version
        or receipt.skill != skill
        or receipt.evaluated_at != row.created_at
        or not receipt.baseline_actionable
    ):
        return None
    return receipt


def _multiplier(receipt: ChallengerEvaluationReceipt | None) -> float | None:
    if receipt is None:
        return None
    if not receipt.in_distribution:
        return 1.0
    value = receipt.parameters.get("bounded_multiplier")
    if (
        receipt.parameters.get("bounds_policy") != "sizing-authority-v1"
        or not _finite(value)
        or value not in (0.5, 1.0, 1.5, 2.0)
    ):
        return None
    return float(value)


def _consistent(
    point: LearningCheckpoint,
    row: LearningEvidenceEpisode,
    cost: int | None,
    horizon: int,
    now: datetime,
) -> bool:
    due = row.entry_at + timedelta(seconds=horizon)
    if (
        not point.route_source
        or not point.route_event_id
        or point.reserve_observed_at is None
        or point.horizon_seconds != horizon
        or point.missing_reason is not None
        or not due <= point.observed_at <= now
        or point.observed_at - due > timedelta(seconds=CHECKPOINT_GRACE_SECONDS)
        or (point.reserve_observed_at is not None and point.reserve_observed_at > point.observed_at)
        or (
            point.reserve_age_seconds is not None
            and point.reserve_observed_at is not None
            and point.reserve_age_seconds
            != (point.observed_at - point.reserve_observed_at).total_seconds()
        )
        or (row.completed_at is not None and not point.observed_at <= row.completed_at <= now)
    ):
        return False
    # Event-only records need no RPC snapshot. If present, its independent
    # identity, clock and availability must agree with the recorded proceeds.
    snapshot = point.route_snapshot
    if snapshot is not None:
        route = snapshot.get("route_identity")
        if (
            (
                "route_identity" in snapshot
                and (not isinstance(route, list) or not route or route[0] != row.mint)
            )
            or snapshot.get("economic_state", "reserves_present") != "reserves_present"
            or snapshot.get("commitment", "confirmed") != "confirmed"
            or (
                "observed_at" in snapshot
                and snapshot["observed_at"] != point.reserve_observed_at.isoformat()
            )
        ):
            return False
    value = point.exit_value_lamports
    if type(value) is not int or value < 0 or type(cost) is not int or cost <= 0:
        return False
    # Training labels are bounded. If present they corroborate, but never
    # substitute for, the fee-inclusive amounts frozen with this observation.
    return point.net_return is None or (
        _finite(point.net_return) and point.net_return == min(10.0, (value - cost) / cost)
    )


def economic_return(
    row: LearningEvidenceEpisode, horizon: int, now: datetime, stale_after: int | None
) -> float | None:
    """Descriptive Policy return only. Keep the training target unchanged."""
    point = row.checkpoints.get(str(horizon))
    cost = row.entry_cost_lamports
    entered = row.entry_reserve_observed_at
    if (
        row.entry_at != row.created_at
        or row.evidence_schema_version != LEARNING_EVIDENCE_SCHEMA_VERSION
        or not row.token_units
        or row.token_units <= 0
        or not row.entry_route_event_id
        or entered is None
        or entered > row.entry_at
        or point is None
        or point.exit_value_lamports is None
        or not cost
        or not _consistent(point, row, cost, horizon, now)
        or point.reserve_observed_at is None
    ):
        return None
    if stale_after is not None and (
        (row.entry_at - entered).total_seconds() > stale_after
        or (point.observed_at - point.reserve_observed_at).total_seconds() > stale_after
    ):
        return None
    return (point.exit_value_lamports - cost) / cost


def _same_route(left: LearningCheckpoint, right: LearningCheckpoint) -> bool:
    return (
        left.observed_at == right.observed_at
        and left.route_event_id == right.route_event_id
        and left.route_source == right.route_source
        and left.reserve_observed_at == right.reserve_observed_at
        and left.reserve_age_seconds == right.reserve_age_seconds
        and left.route_snapshot == right.route_snapshot
    )


def _size(
    row: LearningEvidenceEpisode, multiplier: float, horizon: int, now: datetime
) -> float | None:
    trial = row.size_trials.get(format(multiplier, "g"))
    baseline = row.size_trials.get("1")
    if (
        trial is None
        or baseline is None
        or not trial.token_units
        or trial.token_units <= 0
        or baseline.token_units != row.token_units
        or baseline.entry_cost_lamports != row.entry_cost_lamports
        or not trial.eligible_at_entry
        or not baseline.eligible_at_entry
        or not trial.entry_cost_lamports
        or not baseline.entry_cost_lamports
        or trial.entry_cost_lamports <= 0
        or baseline.entry_cost_lamports <= 0
        or trial.multiplier != multiplier
        or baseline.multiplier != 1.0
        or trial.entry_missing_reason is not None
        or baseline.entry_missing_reason is not None
    ):
        return None
    point = trial.checkpoints.get(str(horizon))
    anchor = baseline.checkpoints.get(str(horizon))
    original = row.checkpoints.get(str(horizon))
    if (
        point is None
        or anchor is None
        or point.exit_value_lamports is None
        or point.exit_value_lamports < 0
        or not _consistent(point, row, trial.entry_cost_lamports, horizon, now)
        or original is None
        or anchor.exit_value_lamports != original.exit_value_lamports
        or not _consistent(anchor, row, baseline.entry_cost_lamports, horizon, now)
        or not _same_route(point, anchor)
        or not _same_route(anchor, original)
    ):
        return None
    return (point.exit_value_lamports - trial.entry_cost_lamports) / baseline.entry_cost_lamports


def _values(
    row: LearningEvidenceEpisode,
    subject: str,
    versions: dict[str, str],
    normal_hold: int,
    now: datetime,
    stale_after: int | None,
) -> tuple[float | None, float | None, set[int], bool]:
    """Return reference, supported, required horizons, and whether this role was reached."""
    horizon = normal_hold if subject in ("team", "exit") else 300
    required = {horizon}
    if row.status not in {"pending", "complete"}:
        return None, None, required, True
    for skill in ("entry", "manipulation"):
        if skill not in versions:
            continue
        receipt = _receipt(row, skill, versions)
        if receipt is None or receipt.proposed_action not in ("support", "veto"):
            return None, None, required, True
        veto = receipt.in_distribution and receipt.proposed_action == "veto"
        if subject == skill:
            baseline = economic_return(row, horizon, now, stale_after)
            return baseline, 0.0 if veto else baseline, required, True
        if veto:
            # A team veto counts once. Downstream skills did not get to change this case.
            return (
                (economic_return(row, horizon, now, stale_after), 0.0, required, True)
                if subject == "team"
                else (None, None, required, False)
            )
    multiplier = 1.0
    if "sizing" in versions:
        selected = _multiplier(_receipt(row, "sizing", versions))
        if selected is None:
            return None, None, required, True
        multiplier = selected
    if subject == "sizing":
        if economic_return(row, 300, now, stale_after) is None:
            return None, None, required, True
        return _size(row, 1.0, 300, now), _size(row, multiplier, 300, now), required, True
    if subject in ("team", "exit") and "exit" in versions:
        receipt = _receipt(row, "exit", versions)
        if receipt is None:
            required.update(h for h in HORIZONS if h <= normal_hold)
            return None, None, required, True
        try:
            horizon = int(receipt.proposed_action) if receipt.in_distribution else normal_hold
        except (TypeError, ValueError):
            return None, None, required, True
        if horizon not in HORIZONS or horizon > normal_hold:
            return None, None, required, True
        required.add(horizon)
    if "sizing" in versions:
        if any(economic_return(row, h, now, stale_after) is None for h in required):
            return None, None, required, True
        reference_size = multiplier if subject == "exit" else 1.0
        return (
            _size(row, reference_size, normal_hold, now),
            _size(row, multiplier, horizon, now),
            required,
            True,
        )
    return (
        economic_return(row, normal_hold, now, stale_after),
        economic_return(row, horizon, now, stale_after),
        required,
        True,
    )


def _action(row: LearningEvidenceEpisode, subject: str, versions: dict[str, str]) -> str:
    if subject == "manipulation" and "entry" in versions:
        upstream = _receipt(row, "entry", versions)
        if upstream is None or upstream.proposed_action not in ("support", "veto"):
            return "unavailable"
    receipt = _receipt(row, subject, versions)
    if receipt is None or receipt.proposed_action not in ("support", "veto"):
        return "unavailable"
    if not receipt.in_distribution:
        return "fallback"
    return "supported_veto" if receipt.proposed_action == "veto" else "supported_entry"


Pair = tuple[LearningEvidenceEpisode, float | None, float | None]


def _slice(name: str, records: list[Pair]) -> dict[str, Any]:
    # Split by enrollment, before outcome availability, to retain selection effects.
    pairs = [(a, b) for _, a, b in records if a is not None and b is not None]
    return {
        "group": name,
        "observed_count": len(records),
        "usable_count": len(pairs),
        "reference_mean": fmean(a for a, _ in pairs) if pairs else None,
        "supported_mean": fmean(b for _, b in pairs) if pairs else None,
        "mean_advantage": fmean(b - a for a, b in pairs) if pairs else None,
    }


def _summary(
    rows: Sequence[LearningEvidenceEpisode],
    subject: str,
    versions: dict[str, str],
    normal_hold: int,
    now: datetime,
    conflicts: set[str],
    stale_after: int | None,
) -> dict[str, Any]:
    resolved: list[Pair] = []
    pending = not_reached = 0
    # Select by chronology before checking usability; missing pairs must not disappear.
    for row in reversed(rows):
        try:
            if row.mint in conflicts:
                raise ValueError("ambiguous decision identity")
            reference, supported, horizons, reached = _values(
                row, subject, versions, normal_hold, now, stale_after
            )
            if not (_finite(reference) and _finite(supported)):
                reference = supported = None
        except (TypeError, ValueError, OverflowError):
            # Incomplete legacy receipts are unavailable pairs, never a broken dashboard.
            reference, supported, reached = None, None, True
            horizons = {h for h in HORIZONS if h <= normal_hold}
        if not reached:
            not_reached += 1
            continue
        if row.status == "pending" and not all(str(h) in row.checkpoints for h in horizons):
            pending += 1
            continue
        resolved.append((row, reference, supported))
        if len(resolved) == WINDOW:
            break
    pairs = [(a, b) for _, a, b in resolved if a is not None and b is not None]
    deltas = [b - a for a, b in pairs]
    mean = fmean(deltas) if deltas else None
    margin = 1.96 * stdev(deltas) / math.sqrt(len(deltas)) if len(deltas) >= 2 else None
    lower = mean - margin if mean is not None and margin is not None else None
    upper = mean + margin if mean is not None and margin is not None else None
    coverage = len(pairs) / len(resolved) if resolved else 0.0
    enough = len(pairs) >= MINIMUM_PAIRS and coverage >= MINIMUM_COVERAGE
    actions = None
    outcomes = None
    if subject in ("entry", "manipulation"):
        actions = dict.fromkeys(("supported_entry", "supported_veto", "fallback", "unavailable"), 0)
        outcomes = {key: dict.fromkeys(("profit", "loss", "flat", "unknown"), 0) for key in actions}
        for row, reference, _ in resolved:
            key = "unavailable" if row.mint in conflicts else _action(row, subject, versions)
            actions[key] += 1
            sign = (
                "unknown"
                if reference is None
                else "profit"
                if reference > 0
                else "loss"
                if reference < 0
                else "flat"
            )
            outcomes[key][sign] += 1
    fallback = None
    exposure = None
    if subject != "team":
        fallback = 0
        reduced = added = higher_losses = 0
        for row, reference, supported in resolved:
            if reference is None or supported is None:
                continue
            receipt = _receipt(row, subject, versions)
            if receipt is None:
                continue
            fallback += int(not receipt.in_distribution)
            if subject == "sizing":
                multiplier = _multiplier(receipt)
                if multiplier is None:
                    continue
                cost = row.size_trials[format(multiplier, "g")].entry_cost_lamports
                base = row.size_trials["1"].entry_cost_lamports
                if cost and base:
                    added += max(0, cost - base)
                    reduced += max(0, base - cost)
                    higher_losses += int(cost > base and supported < min(0, reference))
        if subject == "sizing" and pairs:
            exposure = {
                "added_lamports": added,
                "reduced_lamports": reduced,
                "higher_loss_count": higher_losses,
            }
    midpoint = len(resolved) // 2
    slices = []
    if midpoint:
        slices = [_slice("earlier", resolved[midpoint:]), _slice("recent", resolved[:midpoint])]
    for venue in ("pump_curve", "pump_swap", "other"):
        group = [
            pair
            for pair in resolved
            if (pair[0].venue if pair[0].venue in ("pump_curve", "pump_swap") else "other") == venue
        ]
        if group:
            slices.append(_slice(venue, group))
    state = (
        "collecting"
        if not enough
        else "positive"
        if lower is not None and lower > 0
        else "negative"
        if upper is not None and upper < 0
        else "uncertain"
    )
    return {
        "subject": subject,
        "actions": actions,
        "exposure": exposure,
        "paired_fallback_count": fallback,
        "action_outcomes": outcomes,
        "slices": slices,
        "better_count": sum(d > 0 for d in deltas),
        "worse_count": sum(d < 0 for d in deltas),
        "equal_count": deltas.count(0),
        "unknown_count": len(resolved) - len(pairs),
        "cash_reference_mean": 0.0 if pairs and subject in ("entry", "manipulation") else None,
        "state": state,
        "observed_count": len(resolved),
        "usable_count": len(pairs),
        "pending_count": pending,
        "not_reached_count": not_reached,
        "coverage": coverage,
        "mean_advantage": mean,
        "lower_bound": lower,
        "upper_bound": upper,
        "reference_mean": fmean(a for a, _ in pairs) if pairs else None,
        "supported_mean": fmean(b for _, b in pairs) if pairs else None,
        "from": resolved[-1][0].created_at.isoformat() if resolved else None,
        "to": resolved[0][0].created_at.isoformat() if resolved else None,
        "reference_horizon_seconds": normal_hold if subject in ("exit", "team") else 300,
    }


def build_impact(
    rows: Sequence[LearningEvidenceEpisode],
    *,
    versions: dict[str, str],
    since: datetime | None,
    season_id: str | None,
    profile: str | None,
    normal_hold: int,
    now: datetime,
    stale_after: int | None = None,
) -> dict[str, Any]:
    """Input is the engine's existing independent Policy population, capped at 1,000 rows."""
    report: dict[str, Any] = {
        "schema_version": 1,
        "evidence_schema_version": LEARNING_EVIDENCE_SCHEMA_VERSION,
        "as_of": now.isoformat(),
        "season_id": season_id,
        "profile_fingerprint": profile,
        "versions": dict(versions),
        "since": since.isoformat() if since else None,
        "window_size": WINDOW,
        "minimum_pairs": MINIMUM_PAIRS,
        "minimum_coverage": MINIMUM_COVERAGE,
        "state": "unavailable",
        "comparisons": [],
    }
    if not versions or not set(versions).issubset(SKILLS):
        return report
    if not since or not season_id or not profile or normal_hold not in HORIZONS:
        return report
    selected = []
    for row in rows[-1000:]:
        if (
            row.lane != "policy"
            or not row.qualification_eligible
            or row.synthetic
            or row.source_mode != "solana_mainnet"
            or row.season_id != season_id
            or row.season_profile_fingerprint != profile
            or row.active_skill_versions != versions
            or row.baseline_action != "enter"
            or not row.baseline_actionable
            or row.created_at.utcoffset() is None
            or not since < row.created_at <= now
        ):
            continue
        selected.append(row)
    selected.sort(key=lambda row: (row.created_at, row.episode_id))
    independent: dict[str, LearningEvidenceEpisode] = {}
    seen: dict[tuple[str, str], str] = {}
    conflicts: set[str] = set()
    for row in selected:
        first = independent.setdefault(row.mint, row)
        if first is not row:
            if first.created_at == row.created_at and first != row:
                conflicts.add(row.mint)
            continue
        for kind, identifier in (
            ("episode", row.episode_id),
            ("decision", row.decision_id),
            ("trajectory", row.trajectory_key),
            ("request", row.idempotency_key),
        ):
            if not identifier:
                continue
            other = seen.setdefault((kind, identifier), row.mint)
            if other != row.mint:
                conflicts.update((row.mint, other))
    selected = list(independent.values())
    subjects = [s for s in SKILLS if s in versions]
    if len(subjects) > 1:
        subjects = ["team", *subjects]
    report["state"] = "available"
    report["comparisons"] = [
        _summary(selected, s, versions, normal_hold, now, conflicts, stale_after) for s in subjects
    ]
    return report
