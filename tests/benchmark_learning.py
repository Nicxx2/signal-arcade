"""Linux, offline. Exercise market priority, training and concurrent reads together."""

import asyncio
import json
import resource
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from signal_arcade.config import Settings
from signal_arcade.event_queue import SeasonEventQueue
from signal_arcade.models import LearningCheckpoint, QuoteCurrency, RiskMode
from signal_arcade.orchestrator import Orchestrator
from signal_arcade.providers import demo
from signal_arcade.risk_profiles import build_season_profile
from test_broker import make_decision as order
from test_broker import make_features
from test_learning import make_decision, make_state


class TimedQueue(SeasonEventQueue):
    """External measurement, independent of observer sampling. Fixed input size."""

    def __init__(self, size):
        super().__init__(size)
        self.offered = {}
        self.starts = {}
        self.removed = {}
        self.admission = []
        self.dispatch = []
        self.waits = []

    def _put(self, item):
        if item[0] == 0:
            start = time.perf_counter_ns()
            self.starts[item[1]] = start
            self.admission.append((start - self.offered[item[2].event_id]) / 1e6)
        super()._put(item)

    def _get(self):
        item = super()._get()
        if item[1] in self.starts:
            removed = time.perf_counter_ns()
            self.removed[item[1]] = removed
            self.waits.append((removed - self.starts.pop(item[1])) / 1e6)
        return item


class TimedEngine(Orchestrator):
    """Distinguish a fast dequeue from a prompt handoff to the market handler."""

    def __init__(self, settings):
        super().__init__(settings)
        self.timing = TimedQueue(self.event_queue.maxsize)
        self.timing.monitor = getattr(self, "monitor", None)  # Older baselines predate monitoring.
        self.event_queue = self.timing

    async def enqueue_event(self, event):
        self.timing.offered[event.event_id] = time.perf_counter_ns()
        try:
            await super().enqueue_event(event)
        finally:
            del self.timing.offered[event.event_id]

    async def _handle_persisted_event(self, event, *, sequence=None):
        removed = self.timing.removed.pop(sequence, None)
        if removed is not None:
            self.timing.dispatch.append((time.perf_counter_ns() - removed) / 1e6)
        return await super()._handle_persisted_event(event, sequence=sequence)


def seed(engine):
    """Populate only disposable storage, before workers start."""
    learner = engine.learning
    now = datetime.now(UTC)
    fingerprint = learner.configuration_fingerprint()
    for index in range(400):
        mint = f"history-{index}"
        at = now - timedelta(minutes=480 - index)
        decision = make_decision(at, mint, (index % 10) / 10)
        decision.configuration_fingerprint = fingerprint
        assert learner.register(decision, make_state(mint), live=True)
        row = learner.observations[mint]
        row.checkpoints["300"] = LearningCheckpoint(
            horizon_seconds=300,
            observed_at=at + timedelta(seconds=300),
            net_return=(index % 10) / 10 - 0.5,
            exit_value_lamports=1000,
        )
        engine.database.save_learning_observation(row)
    for index in range(4):
        mint = f"paper-{index}"
        assert engine.broker.submit_decision(order(now, mint))
        if index < 2:
            state = make_state(mint)
            state.real_quote_reserves = 20_000_000_000
            state.last_event_at = state.last_reserve_at = now
            state.last_reserve_event_id = mint
            assert engine.broker.process_due_orders(
                state=state,
                features=make_features(now, mint),
                source_event_id=mint,
                now=now,
                mode=RiskMode.BALANCED,
            )
    assert len(engine.broker.positions) == len(engine.broker.pending) == 2
    learner.request_current_training()


async def batch(engine, index):
    items = []
    stop = asyncio.Event()

    async def collect(event):
        items.append(event)
        if len(items) == 121:
            stop.set()

    with patch.object(demo, "DEMO_TICK_INTERVAL_SECONDS", 0):
        await engine.demo._run_token(collect, stop, index)
    return items


def percentile(values, fraction):
    return sorted(values)[int((len(values) - 1) * fraction)]


async def run(folder, bursts):
    settings = Settings(
        data_dir=folder,
        demo_mode=True,
        entry_latency_ms=0,
        exit_latency_ms=0,
        _env_file=None,
    )
    engine = TimedEngine(settings)
    assert engine.demo_mode
    engine.running = True
    engine.demo.session_id = "fixture"
    engine.broker.initialize(
        QuoteCurrency.SOL,
        10_000_000_000,
        build_season_profile(engine.risk_mode).model_dump(mode="json"),
    )
    queue = engine.timing
    wakes, views = [], []

    async def probe():
        while True:
            start = time.perf_counter()
            await asyncio.sleep(0.01)
            wakes.append(max(0, 1000 * (time.perf_counter() - start) - 10))

    async def dashboard():
        while True:
            start = time.perf_counter()
            assert (await engine.snapshot_view())["paper_only"]
            views.append(1000 * (time.perf_counter() - start))
            await asyncio.sleep(0.25)

    tasks = []
    try:
        seed(engine)
        initial = engine.broker.cash_lamports
        setup = engine.monitor.snapshot()
        started = time.perf_counter()
        cpu = time.process_time()
        tasks = [
            asyncio.create_task(task())
            for task in (engine._learning_trainer_loop, engine._event_worker_loop, probe, dashboard)
        ]
        peak = 0
        for index in range(bursts):
            items = await batch(engine, index)
            await engine.enqueue_event(items[0])
            await queue.join()
            if index % 4 == 0:
                # A due clock confers priority. Demo trades must never resolve it.
                mint = items[0].mint
                decision = make_decision(items[0].received_at - timedelta(seconds=60), mint)
                decision.configuration_fingerprint = engine.learning.configuration_fingerprint()
                async with engine._event_lock:
                    assert engine.learning.register(decision, make_state(mint), live=True)
            for item in items[1:]:
                await engine.enqueue_event(item)
            peak = max(peak, queue.qsize())
            if index % 16 < 8:
                await asyncio.sleep(0.15)
        await queue.join()
        assert not queue.has_admitted_work and not queue.starts
        assert engine.events_processed == 121 * bursts and not engine.events_dropped
        assert not queue.offered and not queue.removed
        assert len(queue.admission) == len(queue.waits) == len(queue.dispatch)
        assert len(queue.waits) == 120 * ((bursts + 3) // 4)
        pending = [
            row
            for mint, row in engine.learning.observations.items()
            if not mint.startswith("history-")
        ]
        assert len(pending) == (bursts + 3) // 4
        assert not any(row.checkpoints for row in pending)
        assert initial == engine.broker.cash_lamports == engine.database.ledger_balance("cash")
        assert len(engine.broker.positions) == len(engine.broker.pending) == 2
        assert len(engine.database.list_learning_models()) == 1
        assert len(engine.database.list_challenger_artifacts()) == 3
        assert all(not task.done() for task in tasks)
        engine._collect_diagnostics()
        snapshot = engine.monitor.snapshot()
        assert snapshot["errors"] == engine.diagnostics.total_dropped == 0
        quote_calls = {
            k.split(".")[1]: v[0] - setup["timing_ns"].get(k, [0])[0]
            for k, v in snapshot["timing_ns"].items()
            if k.endswith(".cpu")
        }
        return dict(
            events=engine.events_processed,
            cpu_s=time.process_time() - cpu,
            wall_s=time.perf_counter() - started,
            views=len(views),
            queue_peak=peak,
            rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
            urgent=len(queue.waits),
            admission_p95_ms=percentile(queue.admission, 0.95),
            admission_p99_ms=percentile(queue.admission, 0.99),
            admission_max_ms=max(queue.admission),
            p95_ms=percentile(queue.waits, 0.95),
            p99_ms=percentile(queue.waits, 0.99),
            queue_max_ms=max(queue.waits),
            dispatch_p95_ms=percentile(queue.dispatch, 0.95),
            dispatch_p99_ms=percentile(queue.dispatch, 0.99),
            dispatch_max_ms=max(queue.dispatch),
            wake_samples=len(wakes),
            wake_p95_ms=percentile(wakes, 0.95),
            wake_p99_ms=percentile(wakes, 0.99),
            view_p99_ms=percentile(views, 0.99),
            view_p95_ms=percentile(views, 0.95),
            view_max_ms=max(views),
            observer_skips=snapshot["skipped"],
            cash=initial,
            quotes=sum(quote_calls.values()),
            quote_calls=quote_calls,
            quote_cpu_ms=sum(
                v[1] - setup["timing_ns"].get(k, [0, 0])[1]
                for k, v in snapshot["timing_ns"].items()
                if k.endswith(".cpu")
            )
            / 1e6,
            repeats=sum(
                v - setup["counts"].get(k, 0)
                for k, v in snapshot["counts"].items()
                if k.endswith(".repeat")
            ),
            losses=engine.diagnostics.total_dropped,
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
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)
        result = asyncio.run(run(path, 64))
        result["storage_kib"] = sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1024
        print(json.dumps(result))
