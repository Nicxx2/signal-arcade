"""Run with the development dependencies on Linux. See docs/LOCAL_BASELINE.md."""

import json
import resource
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, process_time

from signal_arcade.config import Settings
from signal_arcade.event_queue import SeasonEventQueue
from signal_arcade.intelligence.reserve_refresh import validated_learning_state
from signal_arcade.models import EventKind, MarketEvent
from signal_arcade.paper.curve_math import quote_sell
from test_v1104_refresh import route_fixture
from test_v1104_training_history import training_fixture


def measure_route():
    state, response, decoder, at = route_fixture("pump_swap")

    def refresh():
        return validated_learning_state(state, response, decoder, requested_at=at, observed_at=at)

    route = refresh()
    start = perf_counter()
    for _ in range(3000):
        refresh()
    refresh_rate = 3000 / (perf_counter() - start)
    start = perf_counter()
    for _ in range(100_000):
        price = quote_sell(
            virtual_token_reserves=route.virtual_token_reserves,
            virtual_sol_reserves=route.virtual_quote_reserves,
            real_quote_reserves=route.real_quote_reserves,
            token_units=10**12,
            fee_components=route.reserve_fee_components,
            fee_bps=route.fee_bps,
            network_fee_lamports=15_000,
            lp_fee_bps=route.reserve_lp_fee_bps,
        )
    return {
        "refresh_per_s": refresh_rate,
        "sell_per_s": 100_000 / (perf_counter() - start),
        "net_lamports": price.wallet_sol_lamports,
    }


def measure_queue():
    queue = SeasonEventQueue(101)

    def trade(i, mint):
        return MarketEvent(event_id=str(i), source="test", kind=EventKind.TRADE, mint=mint)

    candidates = [trade(i, "candidate") for i in range(100)]
    held = trade(100, "held")
    delays = []
    start = perf_counter()
    for _ in range(1000):
        for i, event in enumerate(candidates):
            queue.put_nowait((5, i, event))
        tick = perf_counter()
        queue.put_nowait((0, 100, held))
        urgent = queue.get_nowait()
        delays.append((perf_counter() - tick) * 1e6)
        assert urgent[2] is held
        queue.task_done()
        for i in range(100):
            assert queue.get_nowait()[1] == i
            queue.task_done()
        assert not queue.has_admitted_work
    throughput = 101_000 / (perf_counter() - start)
    delays.sort()
    return {"queue_per_s": throughput, "held_p95_us": delays[949], "held_p99_us": delays[989]}


def measure_storage_and_fit(directory):
    settings = Settings(
        data_dir=directory,
        demo_mode=True,
        entry_latency_ms=0,
        exit_latency_ms=0,
        network_fee_lamports=5000,
        priority_fee_lamports=10000,
        _env_file=None,
    )
    learner, database, _ = training_fixture(settings, count=400)
    try:
        # Distinct IDs for actual inserts. Replay the last batch to check deduplication.
        events = [
            MarketEvent(
                event_id=f"trade-{i}",
                source="test",
                kind=EventKind.TRADE,
                mint=f"mint-{i % 100}",
                payload={"token_amount": 1000 + i},
            )
            for i in range(5000)
        ]
        start = perf_counter()
        for i in range(0, len(events), 50):
            inserted = database.append_events(events[i : i + 50])
            assert len(inserted) == 50
        write_rate = len(events) / (perf_counter() - start)
        assert not database.append_events(events[-50:])
        assert database.storage_stats()["market_events"] == len(events)
        context = ("season-1",)
        start = perf_counter()
        job = learner.prepare_next_training(context)
        assert job is not None
        learner.fit_training_job(job)
        assert learner.finish_training_job(job, runtime_context=context)
        elapsed_ms = (perf_counter() - start) * 1000
        models = len(database.list_learning_models())
        artifacts = len(database.list_challenger_artifacts())
        assert models and artifacts
    finally:
        database.close()
    size = sum(p.stat().st_size for p in directory.rglob("*") if p.is_file())
    return {
        "writes_per_s": write_rate,
        "training_ms": elapsed_ms,
        "models": models,
        "artifacts": artifacts,
        "disk_kib": size / 1024,
    }


def main():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    start = process_time()
    with TemporaryDirectory() as directory:
        result = measure_route() | measure_queue() | measure_storage_and_fit(Path(directory))
    result["cpu_s"] = process_time() - start
    result["peak_mib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
