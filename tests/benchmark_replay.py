"""Offline, fixed-arrival companion to benchmark_learning. Run in its own process."""

import asyncio
import hashlib
import json
import tempfile
import time
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import benchmark_learning as bench
from signal_arcade import database, models, orchestrator
from signal_arcade.config import Settings
from signal_arcade.intelligence import learning
from signal_arcade.models import MarketEvent, QuoteCurrency
from signal_arcade.paper import broker
from signal_arcade.risk_profiles import build_season_profile

EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
PACKS = 96
PERIOD_NS = 125_000_000
# Change only after reviewing the new synthetic inputs and starting a new comparison.
TAPE_SHA256 = "f6e5203e31f78cd9c7ae9fb94e5626148a3d64786b9c506265b11ae7d2919b49"


class Clock(datetime):
    """Use the recorded calendar, retaining real scheduling delays and freshness checks."""

    start = None

    @classmethod
    def now(cls, tz=None):
        elapsed = 0 if cls.start is None else time.perf_counter_ns() - cls.start
        instant = EPOCH + timedelta(microseconds=elapsed // 1000)
        return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)


async def tape(engine):
    """Freeze the full, ordered payloads before starting any concurrent work."""
    engine.demo.session_id = "replay"
    creates = []
    packs = []
    for i in range(PACKS):
        instant = EPOCH + timedelta(microseconds=i * PERIOD_NS // 1000)
        pack = []
        for j, event in enumerate(await bench.batch(engine, i)):
            at = instant if j else EPOCH
            event.block_time = event.received_at = at
            event.payload["timestamp"] = int(at.timestamp())
            raw = json.dumps(event.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
            (pack if j else creates).append(raw)
        assert len(pack) == 120
        packs.append(pack)
    digest = hashlib.sha256()
    for group in [creates, *packs]:
        for raw in group:
            digest.update(raw.encode() + b"\n")
    assert digest.hexdigest() == TAPE_SHA256, "The recorded market inputs changed"
    return (
        [MarketEvent.model_validate_json(raw) for raw in creates],
        [[MarketEvent.model_validate_json(raw) for raw in pack] for pack in packs],
    )


class ReplayEngine(bench.TimedEngine):
    def __init__(self, settings):
        super().__init__(settings)
        self.due = {}
        self.producer = []
        self.handler = []
        self.total = []

    async def _handle_persisted_event(self, event, *, sequence=None):
        start = time.perf_counter_ns()
        protected = sequence in self.timing.removed
        handled = await super()._handle_persisted_event(event, sequence=sequence)
        if protected:
            end = time.perf_counter_ns()
            assert handled
            target, offered = self.due.pop(event.event_id)
            self.producer.append((offered - target) / 1e6)
            self.handler.append((end - start) / 1e6)
            self.total.append((end - target) / 1e6)
        return handled


def distribution(values):
    return dict(
        n=len(values),
        p95=bench.percentile(values, 0.95),
        p99=bench.percentile(values, 0.99),
        maximum=max(values),
    )


async def replay(folder):
    engine = ReplayEngine(
        Settings(
            data_dir=folder, demo_mode=True, entry_latency_ms=0, exit_latency_ms=0, _env_file=None
        )
    )
    assert engine.demo_mode
    engine.running = True
    queue = engine.timing
    tasks = []
    views = []

    async def dashboard():
        for i in range(12):
            await asyncio.sleep(i - (time.perf_counter_ns() - Clock.start) / 1e9)
            before = time.perf_counter_ns()
            assert (await engine.snapshot_view())["paper_only"]
            views.append((time.perf_counter_ns() - before) / 1e6)

    try:
        creates, packs = await tape(engine)
        engine.broker.initialize(
            QuoteCurrency.SOL,
            10_000_000_000,
            build_season_profile(engine.risk_mode).model_dump(mode="json"),
        )
        bench.seed(engine)
        cash = engine.broker.cash_lamports
        tasks.append(asyncio.create_task(engine._event_worker_loop()))
        for first in creates:
            await engine.enqueue_event(first)
        await queue.join()
        # The due clocks protect these trades. Synthetic trades cannot supply live proof.
        for first in creates[::4]:
            decision = bench.make_decision(EPOCH - timedelta(seconds=60), first.mint)
            decision.configuration_fingerprint = engine.learning.configuration_fingerprint()
            assert engine.learning.register(decision, bench.make_state(first.mint), live=True)
        started = time.process_time()
        Clock.start = time.perf_counter_ns()
        tasks.append(asyncio.create_task(engine._learning_trainer_loop()))
        tasks.append(asyncio.create_task(dashboard()))
        for i, pack in enumerate(packs):
            target = Clock.start + i * PERIOD_NS
            await asyncio.sleep((target - time.perf_counter_ns()) / 1e9)
            for event in pack:
                if i % 4 == 0:
                    engine.due[event.event_id] = (target, time.perf_counter_ns())
                await engine.enqueue_event(event)
        await queue.join()
        await tasks[-1]
        wall = (time.perf_counter_ns() - Clock.start) / 1e9
        cpu = time.process_time() - started
        assert not any(t.done() for t in tasks[:-1])
        assert engine.events_processed == engine.events_enqueued == PACKS * 121
        assert not engine.events_dropped and not engine.diagnostics.total_dropped
        assert not queue.has_admitted_work and not engine.due
        assert not (queue.offered or queue.starts or queue.removed)
        assert len(views) == 12
        assert len(queue.waits) == len(queue.admission) == len(queue.dispatch) == len(engine.total)
        assert len(engine.total) == PACKS // 4 * 120
        for i, pack in enumerate(packs):
            mint = pack[0].mint
            assert engine.features.tokens[mint].last_event_id == pack[-1].event_id
            if i % 4 == 0:
                assert not engine.learning.observations[mint].checkpoints
        assert cash == engine.broker.cash_lamports == engine.database.ledger_balance("cash")
        assert len(engine.broker.positions) == len(engine.broker.pending) == 2
        assert len(engine.database.list_learning_models()) == 1
        assert len(engine.database.list_challenger_artifacts()) == 3
        return dict(
            sha256=TAPE_SHA256,
            events=engine.events_processed,
            cash=cash,
            wall_s=wall,
            cpu_s=cpu,
            producer_ms=distribution(engine.producer),
            admission_ms=distribution(queue.admission),
            queue_ms=distribution(queue.waits),
            dispatch_ms=distribution(queue.dispatch),
            handler_ms=distribution(engine.handler),
            total_ms=distribution(engine.total),
            dashboard_ms=distribution(views),
        )
    finally:
        engine.stop_event.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await engine.http.close()
        engine.database.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
        for module in (bench, models, database, broker, learning, orchestrator):
            stack.enter_context(patch.object(module, "datetime", Clock))
        print(json.dumps(asyncio.run(replay(Path(directory)))))
