"""Bounded observations only. No database, provider, pricing or authority calls."""

from __future__ import annotations

import sqlite3
import sys
import time
from collections import Counter, OrderedDict, deque
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import wraps
from threading import Lock
from typing import Any

from .models import FillReceipt, Side

LIMIT = 2**53 - 1
# Only fixed names leave this process. Never emit upstream text or market identifiers.
REASONS = {
    "unsupported_account_layout": "layout",
    "unreviewed_account_extension": "layout",
    "stale_slot_or_timestamp": "clock",
    "inconsistent reserve proof": "proof",
    "incomplete protocol observation": "incomplete",
    "creation_tax_unresolved": "tax",
    "migration evidence unavailable": "migration_inventory",
    "migration_route_unconfirmed": "migration",
    "curve_migrated": "migration",
    "stale or future protocol observation": "clock",
    "stale_cached_route": "stale",
    "missing_fees": "fee_evidence",
    "fee_evidence_unavailable": "fee_evidence",
    "invalid_fee_rates": "fee_evidence",
    "missing protocol fee source": "fee_evidence",
    "sell output exceeds real quote reserves": "liquidity",
    "no_spendable_quote": "liquidity",
    "no_executable_reserves": "empty",
    "spendable_quote_unknown": "unknown_cover",
    "fees exceed sell proceeds": "fees",
    "quote produced no SOL output": "dust",
    "quote produced no token output": "dust",
    "unsupported_trade_fee_context": "unsupported",
    "unsupported_multi_hop_fees": "unsupported",
    "unsupported_quote_mint": "unsupported",
    "unsupported_quote_route": "unsupported",
    "unsupported_negative_virtual_reserves": "unsupported",
    "invalid_pool_reserves": "proof",
    "incomplete_or_invalid_depth": "incomplete",
    "pumpswap_route_unverified": "proof",
    "missing_signed_adjustment": "incomplete",
    "future_route_timestamp": "clock",
    "creator_terms_changed": "fee_evidence",
    "invalid_fee_tiers": "fee_evidence",
    "unordered_fee_tiers": "fee_evidence",
    "unknown pending fees": "fee_evidence",
    "contradictory fee provenance": "fee_evidence",
    "insufficient curve inventory": "liquidity",
    "pool_sells_disabled": "sell_disabled",
    "policy_entry_economics_unavailable": "entry_economics",
    "tracked_route_state_unavailable": "missing_state",
    "checkpoint_window_elapsed": "elapsed",
    "no_fresh_trade_near_horizon": "no_fresh_trade",
    "executable_exit_quote_unavailable": "quote",
    "reserve_timestamp_unavailable": "clock",
    "route_reserves_unavailable": "incomplete",
    "partial fill not authorised": "partial",
    "buy unavailable": "buy_disabled",
}


def category(reason: Any) -> str:
    return REASONS.get(str(reason), "other")


def peak_memory() -> int | None:
    if sys.platform == "linux":
        try:
            import resource

            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        except (ImportError, OSError):
            pass
    return None


def venue(state: Any) -> str:
    value = getattr(state, "venue", None)
    return value if isinstance(value, str) and value in ("pump_curve", "pump_swap") else "unknown"


def guarded(function: Callable[..., None]) -> Callable[..., None]:
    """Never wait behind a reader, and never turn reporting errors into trading errors."""

    @wraps(function)
    def observe(self: Investigation, *args: Any, **kwargs: Any) -> None:
        if not self.lock.acquire(False):
            self.skipped = min(LIMIT, self.skipped + 1)
            return
        try:
            function(self, *args, **kwargs)
        except Exception:
            self.errors = min(LIMIT, self.errors + 1)
        finally:
            self.lock.release()

    return observe


class Investigation:
    """One scope per learning engine. Counters describe operations, not training rows."""

    def __init__(self, scope: str) -> None:
        self.scope = scope
        self.started = time.time()
        self.lock = Lock()
        self.skipped = self.errors = 0
        self.counts: Counter[str] = Counter()
        self.times: dict[str, list[int]] = {}
        self.samples: deque[dict[str, Any]] = deque(maxlen=32)
        self._queue: OrderedDict[int, int] = OrderedDict()
        self._last: dict[str, int] = {}
        self._quotes: OrderedDict[tuple[str, int, int], tuple[float, float, float, str]] = (
            OrderedDict()
        )
        self._last_gap: float | None = None

    def _count(self, key: str, amount: int = 1) -> None:
        if len(self.counts) >= 512 and key not in self.counts:
            self.skipped = min(LIMIT, self.skipped + 1)
            return
        total = self.counts[key] + amount
        self.counts[key] = LIMIT if total > LIMIT else total

    def _time(self, key: str, ns: int) -> None:
        values = self.times.get(key)
        if ns < 0 or (values is None and len(self.times) >= 48):
            self.skipped = min(LIMIT, self.skipped + 1)
            return
        if values is None:
            values = self.times[key] = [0, 0, 0]
        if values[0] < LIMIT:
            values[0] += 1
        total = values[1] + ns
        values[1] = LIMIT if total > LIMIT else total
        if ns > values[2]:
            values[2] = LIMIT if ns > LIMIT else ns

    @guarded
    def count(self, key: str, amount: int = 1) -> None:
        self._count(key, amount)

    @guarded
    def queue(self, sequence: int, priority: int, admitted: bool) -> None:
        if admitted:
            self._queue[sequence] = time.monotonic_ns()
            if len(self._queue) > 10_000:
                self._queue.popitem(last=False)
                self._count("queue_sample_evicted")
        else:
            start = self._queue.pop(sequence, None)
            if start is None:
                self._count("queue_sample_unknown")
                return
            self._time(
                "critical_queue" if priority == 0 else "ordinary_queue", time.monotonic_ns() - start
            )

    @guarded
    def gap(self, at: datetime) -> None:
        self._last_gap = at.timestamp()
        self._count("stream_discontinuity")

    @guarded
    def reserve(
        self, consumer: str, state: Any, stage: str, reason: Any = None, *, accounts: Any = None
    ) -> None:
        key = f"{consumer}.{venue(state)}."
        self._count(key + stage)
        if reason:
            self._count(key + "reason." + category(reason))
        elif stage in {"applied", "observed"}:
            audit = state.reserve_audit or {}
            if (
                accounts
                and "block0_tax_bps" in audit
                and venue(state) == "pump_curve"
                and len(accounts[audit["accounts"][2]["address"]]["raw"]) == 1104
            ):
                self._count(key + "global_17")
            if audit.get("economic_state") == "empty_route":
                self._count(key + "empty")
            elif state.reserve_blocker:
                self._count(key + "blocked")
                self._count(key + "reason." + category(state.reserve_blocker))
            else:
                self._count(key + "unblocked")

    @guarded
    def quote(
        self,
        consumer: str,
        state: Any,
        side: Side,
        amount: int,
        network: int,
        now: datetime,
        stale_after: float,
        elapsed: int,
        cpu: int,
        error: BaseException | None,
    ) -> None:
        key = f"quote.{consumer}"
        self._time(key, elapsed)
        self._time(key + ".cpu", cpu)
        self._count(key + ".ok" if error is None else key + ".failed")
        if error is not None:
            self._count("rejection." + category(getattr(state, "reserve_blocker", None) or error))
            return
        # A repeat is a candidate for profiling, never a cache hit or permission to reuse.
        signature = hash(
            (
                state.mint,
                state.last_reserve_event_id,
                state.last_reserve_slot,
                state.last_reserve_at,
                state.venue,
                side,
                amount,
                network,
                state.fee_bps,
                state.virtual_quote_reserves,
                state.virtual_token_reserves,
            )
        )
        if self._last.get(key) == signature:
            self._count(key + ".repeat")
        if len(self._last) < 16 or key in self._last:
            self._last[key] = signature
        if side == Side.SELL and state.protocol_observation and state.last_reserve_at:
            wall = time.time()
            # A historical as-of call cannot establish a contemporaneous exit.
            reserve_at = state.last_reserve_at.timestamp()
            if not reserve_at <= wall <= reserve_at + stale_after:
                self._count("witness_clock_excluded")
                return
            witness = (state.mint, amount, network)
            self._quotes[witness] = (
                now.timestamp(),
                wall,
                reserve_at,
                venue(state),
            )
            self._quotes.move_to_end(witness)
            if len(self._quotes) > 1024:
                self._quotes.popitem(last=False)
                self._count("witness_evicted")

    @guarded
    def fill(self, receipt: FillReceipt, base: int, priority: int) -> None:
        key = "fill." + receipt.side.value + "."
        self._count(key + "count")
        self._time("fill_latency." + receipt.side.value, receipt.latency_ms * 1_000_000)
        self._count(key + "impact_ppm_sum", round(receipt.price_impact_fraction * 1_000_000))
        self._count(key + "gross", receipt.gross_sol_lamports)
        self._count(key + "net", receipt.net_sol_lamports)
        self._count(key + "venue_fees", receipt.protocol_fee_lamports)
        if base + priority == receipt.network_fee_lamports:
            self._count(key + "network", base)
            self._count(key + "priority", priority)
        else:
            self._count(key + "network_split_unknown")
        recipe = receipt.execution_fee_provenance or {}
        if recipe.get("version") == 2:
            for leg in recipe["legs"]:
                for component in ("lp_fee", "creator_fee", "protocol_fee"):
                    self._count(key + component, leg[component])
        else:
            self._count(key + "legacy_unsplit")

    @guarded
    def participation(self, decision: Any, actionable: bool) -> None:
        if not actionable:
            return
        self._count("participation.baseline_actionable")
        applied = False
        for skill, assessment in decision.challenger_assessments.items():
            if skill not in ("entry", "manipulation", "sizing", "exit"):
                continue
            used = assessment["parameters"]["applied"]
            self._count("participation." + skill + (".applied" if used else ".observed"))
            applied |= used
        if not applied and decision.learning_assessment and decision.learning_assessment.applied:
            self._count("participation.model_applied")
            applied = True
        if not applied:
            self._count("participation.no_statistical_action")

    @guarded
    def attempt(self, lane: str, horizon: int, reason: str) -> None:
        self._count(f"wait.{lane}.{horizon}." + category(reason))

    @guarded
    def resolved(
        self,
        lane: str,
        item: Any,
        horizons: list[int],
        state: Any,
        grace: int,
        save_ns: int,
        error: BaseException | None,
    ) -> None:
        self._time("outcome_save", save_ns)
        if error is not None:
            code = getattr(error, "sqlite_errorcode", 0) & 255
            self._count(
                "save_busy"
                if code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}
                else "save_error",
                len(horizons),
            )
            return
        entered = item.created_at if lane == "discovery" else item.entry_at
        for horizon in horizons:
            point = item.checkpoints[str(horizon)]
            due = entered + timedelta(seconds=horizon)
            end = due + timedelta(seconds=grace)
            expired = point.observed_at > end
            result = (
                "expired"
                if expired
                else "usable"
                if point.net_return is not None
                else "unavailable"
            )
            key = f"{lane}.{horizon}.{venue(state)}."
            self._count(key + result)
            # Several artifact versions can evaluate one row for the same skill.
            for skill in {receipt.skill.value for receipt in item.challenger_evaluations.values()}:
                if skill in {"entry", "manipulation", "sizing", "exit"}:
                    self._count(f"evaluated.{skill}.{key}{result}")
            if result == "usable":
                continue
            reason = category(
                (point.route_snapshot or {}).get("quote_failure_reason") or point.missing_reason
            )
            self._count("outcome." + reason)
            start, stop = due.timestamp(), end.timestamp()
            witness = self._quotes.get(
                (item.mint, item.token_units, item.checkpoint_network_fee_lamports)
            )
            evidence = "unknown"
            reserve = getattr(state, "last_reserve_at", None)
            if expired:
                if (
                    witness
                    and start <= witness[0] <= stop
                    and start <= witness[1] <= stop
                    and witness[2] <= witness[0] <= witness[1]
                    and (not item.requires_pool or witness[3] == "pump_swap")
                ):
                    evidence = "matching_quote_in_window"
                elif reserve and start <= reserve.timestamp() <= stop:
                    evidence = "reserve_in_window_unproven"
                elif self._last_gap is not None and start <= self._last_gap <= stop:
                    evidence = "stream_gap_observed"
                elif reserve and reserve < due and self.started <= start:
                    evidence = "no_new_retained_reserve"
                self._count("expiry." + evidence)
            self.samples.append(
                {
                    "lane": lane,
                    "horizon": horizon,
                    "venue": venue(state),
                    "due": start,
                    "deadline": stop,
                    "observed": point.observed_at.timestamp(),
                    "save_ack": time.time(),
                    "reserve": reserve.timestamp() if reserve else None,
                    "result": result,
                    "reason": reason,
                    "evidence": evidence,
                    "quote_at": witness[1]
                    if witness and evidence == "matching_quote_in_window"
                    else None,
                    "attempts": getattr(item, "checkpoint_attempts", {}).get(str(horizon), 0),
                }
            )

    def snapshot(self) -> dict[str, Any]:
        peak = peak_memory()
        with self.lock:
            return {
                "scope": self.scope,
                "peak_rss_bytes": peak,
                "process_cpu_seconds": time.process_time(),
                "started_at": self.started,
                "as_of": time.time(),
                "skipped": self.skipped,
                "errors": self.errors,
                "counts": dict(self.counts),
                "timing_ns": {k: list(v) for k, v in self.times.items()},
                "recent_missing": list(self.samples),
            }

    def events(self) -> list[dict[str, Any]]:
        """Finite cumulative streams, using only existing optional handoff capacity."""
        view = self.snapshot()
        counts = view["counts"]
        # Keep each family independently readable within the existing per-event budget.
        # Full cross-tabs and samples stay in memory and are retrieved via status.
        lanes = {
            "route": ("watchdog.", "learning.", "stream.", "stream_discontinuity"),
            "outcome": ("expiry.", "outcome.", "rejection.", "save_", "witness_"),
            "settlement": ("fill.", "fill_latency.", "order."),
            "training": ("training.", "decision.", "enrolled.", "outcome_save", "participation."),
            "cost": (
                "quote.mark",
                "quote.buy",
                "quote.sell",
                "critical_queue",
                "ordinary_queue",
                "queue_",
            ),
            "trials": ("quote.entry", "quote.size", "quote.discovery", "quote.policy"),
            "assessment": ("quote.ai_", "quote.other"),
        }
        events = []
        for lane, prefixes in lanes.items():
            timings = {k: v for k, v in view["timing_ns"].items() if k.startswith(prefixes)}
            values = {k: v for k, v in counts.items() if k.startswith(prefixes)}
            if not values and not timings:
                continue
            event = {
                "kind": "investigation",
                "scope": self.scope,
                "version": 1,
                "lane": lane,
                "at": view["as_of"],
                "since": self.started,
                "counts": values,
                "skipped": view["skipped"],
                "errors": view["errors"],
            }
            if timings:
                event["timing_ns"] = timings
            if lane == "cost":
                event["peak_rss_bytes"] = view["peak_rss_bytes"]
            events.append(event)
        return events
