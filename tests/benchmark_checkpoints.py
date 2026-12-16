"""Offline executable coverage experiment with fixed observation clocks."""

import json
import resource
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from signal_arcade.config import Settings
from signal_arcade.database import Database
from signal_arcade.intelligence.learning import LEARNING_HORIZONS_SECONDS, LearningEngine
from signal_arcade.investigation import Investigation
from signal_arcade.models import Side
from signal_arcade.paper.economics import quote_state
from test_learning import make_decision, make_state


def measure(directory):
    settings = Settings(data_dir=directory, demo_mode=True, _env_file=None)
    db = Database(settings.database_path)
    learner = LearningEngine(db, settings, configuration_fingerprint=lambda: "experiment")
    learner.monitor = Investigation("test")
    started = time.process_time()
    available = {}
    try:
        # No cohort shares a window with the next. Three of every four
        # executable mints have a Policy twin, matching the lane allocation.
        for cohort in range(4):
            origin = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=cohort)
            states = {}
            for i in range(50):
                mint = f"sample-{cohort}-{i:02}"
                decision = make_decision(origin, mint)
                decision.configuration_fingerprint = learner.configuration_fingerprint()
                state = make_state(mint)
                assert learner.register(
                    decision, state, live=True, evaluation_actionable=i < 40 and i % 4 != 3
                )
                if i < 48:
                    states[mint] = state
            # Each independent window has 20 durable and 20 expiring offers,
            # two stale, six blocked and two absent routes. Keep all ten
            # exclusions in Discovery, even when nothing can be priced.
            for horizon in LEARNING_HORIZONS_SECONDS:
                tick = origin + timedelta(seconds=horizon + 40)
                for i, (mint, state) in enumerate(states.items()):
                    age = 0
                    if 20 <= i < 40:
                        age = settings.stale_market_seconds
                    elif 40 <= i < 42:
                        age = settings.stale_market_seconds + 1
                    state.last_reserve_at = tick - timedelta(seconds=age)
                    state.last_reserve_event_id = f"{mint}-{horizon}"
                    if i >= 42:
                        state.reserve_blocker = (
                            "missing_fees",
                            "no_spendable_quote",
                            "unsupported_account_layout",
                        )[(i - 42) // 2]
                    if i < 40:
                        row = learner.observations[mint]
                        price = quote_state(
                            state,
                            Side.SELL,
                            row.token_units,
                            state.fee_bps,
                            row.checkpoint_network_fee_lamports,
                            now=tick,
                            stale_after=settings.stale_market_seconds,
                        )
                        assert price.wallet_sol_lamports > 0
                        # This independent probe uses the same economic contract,
                        # never the scheduler or its observer. Never feed it back.
                        available[mint, str(horizon)] = price.wallet_sol_lamports
                for delay in range(0, 51, 5):
                    learner.sample_due_checkpoints(
                        states, tick + timedelta(seconds=delay), live=True
                    )
                learner.expire_checkpoints(tick + timedelta(seconds=51), states=states)
        totals = Counter()
        for lane, rows in [
            ("discovery", db.list_learning_observations()),
            ("policy", db.list_learning_evidence_episodes()),
        ]:
            for row in rows:
                assert len(row.checkpoints) == 5
                for key, point in row.checkpoints.items():
                    totals[lane + "." + (point.missing_reason or "usable")] += 1
                    if point.net_return is not None:
                        assert point.exit_value_lamports == available[row.mint, key]
                        assert point.route_event_id == f"{row.mint}-{key}"
                        assert point.reserve_age_seconds <= settings.stale_market_seconds
                        assert (
                            float(key)
                            <= (point.observed_at - row.created_at).total_seconds()
                            <= float(key) + 90
                        )
        snap = learner.monitor.snapshot()
        assert (
            sum(totals.values()) == 1600
            and len(available) == 800
            and not snap["errors"]
            and not snap["skipped"]
        )
        return dict(
            totals=totals,
            eligible=len(available),
            cpu_s=time.process_time() - started,
            rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
            quote_operations={
                key: v[0] for key, v in snap["timing_ns"].items() if key.endswith(".cpu")
            },
        )
    finally:
        db.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    with tempfile.TemporaryDirectory() as d:
        result = measure(Path(d))
        result["storage_kib"] = (
            sum(f.stat().st_size for f in Path(d).rglob("*") if f.is_file()) / 1024
        )
        print(json.dumps(result))
