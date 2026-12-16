"""Linux-only synthetic comparison of a fixed queue, quote and dashboard workload."""

import asyncio
import json
import resource
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from unittest.mock import patch

import pump_wire as wire
from signal_arcade.config import Settings
from signal_arcade.diagnostics_store import DiagnosticsStore
from signal_arcade.intelligence.reserve_refresh import validated_learning_state
from signal_arcade.models import QuoteCurrency, Side
from signal_arcade.orchestrator import Orchestrator
from signal_arcade.paper.economics import quote_state
from signal_arcade.providers import demo
from test_pump_accounts import original
from test_v1104_training_history import training_fixture


async def workload(folder: Path, bursts: int) -> dict:
    settings = Settings(data_dir=folder, demo_mode=True, _env_file=None)
    learner, database, _ = training_fixture(settings, count=400)
    try:
        job = learner.prepare_next_training(("fixture",))
        assert job
        learner.fit_training_job(job)
        assert learner.finish_training_job(job, runtime_context=("fixture",))
        assert (
            len(database.list_learning_models()) == 1
            and len(database.list_challenger_artifacts()) == 3
        )
    finally:
        database.close()

    engine = Orchestrator(settings)
    assert engine.demo_mode
    engine.running = True
    engine.broker.initialize(QuoteCurrency.SOL, 10_000_000_000)
    engine.demo.session_id = "fixture"
    monitor = getattr(engine, "monitor", None)
    optional = {"monitor": monitor, "consumer": "mark"} if monitor else {}
    pulses, views = [], []

    async def probe():
        while True:
            tick = time.perf_counter()
            await asyncio.sleep(0.01)
            pulses.append(max(0, (time.perf_counter() - tick) * 1000 - 10))

    async def view():
        start = time.perf_counter()
        data = await engine.snapshot_view()
        assert data["paper_only"]
        views.append((time.perf_counter() - start) * 1000)

    async def market(index):
        batch = []
        stop = asyncio.Event()

        async def collect(event):
            batch.append(event)
            if len(batch) == 121:
                stop.set()

        with patch.object(demo, "DEMO_TICK_INTERVAL_SECONDS", 0):
            await engine.demo._run_token(collect, stop, index)
        assert len(batch) == 121
        return batch

    async def produce():
        top_depth = 0
        checksum = 0
        for index in range(bursts):
            batch = await market(index)
            await engine.enqueue_event(batch[0])
            await engine.event_queue.join()
            start = time.perf_counter()
            for item in batch[1:]:
                await engine.enqueue_event(item)
            top_depth = max(top_depth, engine.event_queue.qsize())
            now = datetime.now(UTC)
            state = validated_learning_state(
                original(wire.SWAP),
                wire.snapshot(wire.SWAP),
                engine.solana.decoder,
                requested_at=now,
                observed_at=now,
            )
            # Controlled mark demand independent of any entry decision.
            for _ in range(120):
                price = quote_state(
                    state,
                    Side.SELL,
                    10**12,
                    state.fee_bps,
                    15000,
                    now=now,
                    stale_after=20,
                    **optional,
                )
                checksum += price.wallet_sol_lamports
            if index % 4 == 0:
                await view()
            await asyncio.sleep(max(0, 0.15 - (time.perf_counter() - start)))
        await engine.event_queue.join()
        assert checksum == bursts * 120 * 29_700_281
        return top_depth

    # Start just the local event worker. No feed, enrichment or provider tasks.
    worker = asyncio.create_task(engine._event_worker_loop())
    pulse = asyncio.create_task(probe())
    try:
        started = time.perf_counter()
        cpu = time.process_time()
        top_depth = await produce()
        elapsed = time.perf_counter() - started
        used = time.process_time() - cpu
        assert engine.events_processed == bursts * 121 and engine.events_dropped == 0
        assert engine.broker.cash_lamports == engine.database.ledger_balance("cash")
        assert not engine.event_queue.has_admitted_work
        engine._record_training_diagnostics(job, True, time.monotonic())
        store = DiagnosticsStore(engine.diagnostics.directory)
        try:
            engine._collect_diagnostics()
            sample = json.loads(engine.diagnostics.queue[-1])
            assert len([r for r in sample["events"] if "publication" in r]) == 4
            assert store.append(sample)
            assert not store.status().get("omitted_events_since_open")
        finally:
            store.close()
        view_data = monitor.snapshot() if monitor else {}
        return dict(
            events=engine.events_processed,
            duration_s=elapsed,
            cpu_s=used,
            peak_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
            queue_max=top_depth,
            wake_p95_ms=sorted(pulses)[int(len(pulses) * 0.95)],
            wake_max_ms=max(pulses),
            dashboard_median_ms=median(views),
            dashboard_max_ms=max(views),
            interval_bytes=len(engine.diagnostics.queue[-1]),
            diagnostic_losses=engine.diagnostics.total_dropped,
            mark_ns=view_data.get("timing_ns", {}).get("quote.mark.cpu"),
            errors=view_data.get("errors"),
            skips=view_data.get("skipped"),
        )
    finally:
        engine.stop_event.set()
        pulse.cancel()
        worker.cancel()
        await asyncio.gather(pulse, worker, return_exceptions=True)
        await engine.http.close()
        engine.database.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)
        result = asyncio.run(workload(path, 64))
        result["disk_kib"] = (
            sum(file.stat().st_size for file in path.rglob("*") if file.is_file()) / 1024
        )
        print(json.dumps(result, sort_keys=True))
