"""Private investigation with disposable data and generated credentials only."""

import secrets

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from signal_arcade.api import create_app
from signal_arcade.config import Settings
from signal_arcade.diagnostics_store import DiagnosticsStore
from test_diagnostics import interval


@pytest.fixture
def observer(tmp_path):
    key = secrets.token_urlsafe(32)
    admin = secrets.token_urlsafe(32)
    settings = Settings(
        data_dir=tmp_path,
        demo_mode=True,
        admin_password=admin,
        diagnostics_token=key,
        _env_file=None,
    )
    app = create_app(settings)
    client = TestClient(app, base_url="https://testserver")
    client.headers["authorization"] = "Bearer " + key
    try:
        yield client, app.state.orchestrator, admin
    finally:
        client.close()
        app.state.orchestrator.database.close()


def test_server_enforces_reader_role(observer):
    client, engine, admin = observer
    for route in ["diagnostics", "snapshot", "diagnostics/export"]:
        r = client.get("/api/v1/" + route)
        assert r.status_code == 200 and r.headers["X-Signal-Access"] == "diagnostics"
        assert not r.cookies and "no-store" in r.headers["cache-control"]
    for path in ["/", "/api/v1/provider-settings", "/api/v1/diagnostics/", "/api/docs"]:
        assert client.get(path).status_code == 403
    for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD"):
        assert client.request(method, "/api/v1/engine/start").status_code == 403
    assert not engine.running
    assert (
        client.get("/api/v1/diagnostics", headers={"authorization": "Bearer wrong"}).status_code
        == 401
    )
    assert client.get("/api/v1/snapshot", auth=("admin", admin)).status_code == 200


def test_reader_must_be_distinct():
    key = secrets.token_urlsafe(32)
    for admin in (None, key):
        with pytest.raises(ValidationError) as error:
            Settings(admin_password=admin, diagnostics_token=key, _env_file=None)
        assert key not in str(error.value)


def test_export_retains_event_identity(observer):
    client, engine, _ = observer
    store = DiagnosticsStore(engine.diagnostics.directory)
    try:
        assert store.append(interval())
        assert store.status()["ranges"]["event"]["rows"] == 1
        import json

        records = [
            json.loads(line) for line in client.get("/api/v1/diagnostics/export").iter_lines()
        ]
        assert records[-2]["origin"][1:] == ["a" * 32, 0, 0]
    finally:
        store.close()


def test_private_workflow_with_overlaps_and_retention(observer, tmp_path, monkeypatch):
    from signal_arcade import diagnostics_store as storage
    from test_publication_backlog import collect, reports

    from scripts.investigate import Review, capture

    client, engine, _ = observer
    recorder = engine.diagnostics
    store = DiagnosticsStore(recorder.directory)
    try:
        monkeypatch.setattr(storage, "MINUTE_ROWS", 2)
        monkeypatch.setattr(storage, "EVENT_ROWS", 4)
        review = Review()
        for i in range(3):
            recorder.publication(reports(proofs=2))
            assert store.append(collect(recorder))
            recorder._status = store.status()
            folder = tmp_path / str(i)
            folder.mkdir()
            report = capture(client, client.headers["authorization"].split()[1], folder)
            assert report["unique_minutes"] == min(i + 1, 2)
            assert report["incomplete_indexed_publications"] == int(i > 0)
            review.verify((folder / "history.ndjson").read_bytes().splitlines())
        assert review.summary()["unique_indexed_events"] == 9
        assert review.summary()["incomplete_indexed_publications"] == 0
        assert review.summary()["unique_minutes"] == 3
        assert store.status()["removed_since_open"] == {"minute": 1, "hour": 0, "event": 5}
    finally:
        store.close()


def test_reader_rejects_rewrites_truncation_and_bad_metadata(observer):
    import json

    from scripts.investigate import InvalidExport, Review

    client, engine, _ = observer
    store = DiagnosticsStore(engine.diagnostics.directory)
    try:
        assert store.append(interval())
        rows = list(client.get("/api/v1/diagnostics/export").iter_lines())
        meta, minute, hour, event, done = [json.loads(line) for line in rows]

        def wire(*items):
            return [json.dumps(item).encode() for item in items]

        for data in (
            wire(meta, minute, hour, event),
            wire(meta, minute, hour, event, done, done),
            wire(meta, minute, hour, event, {**done, "rows": 4}),
            wire(meta, minute, hour, event, {**done, "type": "export_incomplete"}),
            wire(meta, minute, minute, {**done, "rows": 2}),
            wire(meta, minute, hour, minute, done),
            wire(meta, minute, hour, {**event, "origin": None}, done),
            wire({**meta, "schema": True}, minute, hour, event, done),
            wire({**meta, "histogram_upper_bounds_seconds": [5, 1]}, minute, hour, event, done),
            wire(meta, {**minute, "pipeline": {"processed": -1}}, hour, event, done),
            wire(meta, minute, hour, event, done)[:-1] + [b'{"rows":0,"rows":0}'],
        ):
            with pytest.raises(InvalidExport):
                Review().verify(data)
        review = Review()
        review.verify(wire(meta, minute, hour, event, done))
        with pytest.raises(InvalidExport, match="conflicting"):
            review.verify(wire(meta, {**minute, "elapsed": 1}, hour, event, done))
        del event["origin"]
        del meta["event_origin"]
        meta["status"]["ranges"] = {"minute": {"rows": 2, "from": 1, "to": 2}}
        result = Review().verify(wire(meta, minute, hour, event, done))
        assert result["cached_count_disagreements"] == ["minute"]
        assert result["cached_range_disagreements"] == ["minute"]
        assert result["observations"]["legacy_events_without_identity"] == 1
    finally:
        store.close()


def test_hidden_qualification_failures():
    from signal_arcade.intelligence.learning import _skill_qualification_gates
    from signal_arcade.models import ChallengerSkill
    from test_entry_proof_status import artifact

    candidate = artifact()
    candidate.qualified = False
    candidate.skill = ChallengerSkill.MANIPULATION
    candidate.metrics.update(policy_supported=9, policy_outcome_availability=0.6)

    def failed():
        return {
            g["id"]
            for g in _skill_qualification_gates(candidate.skill, candidate)
            if g["state"] == "not_met"
        }

    assert {"manipulation_policy_supported", "manipulation_policy_outcome_availability"} <= failed()
    candidate.skill = ChallengerSkill.EXIT
    candidate.parameters.update(selected_horizon_seconds=300, baseline_horizon_seconds=300)
    candidate.metrics.update(selected_training_utility=0.1, baseline_training_utility=0.1)
    assert {"exit_earlier_review", "exit_training_value"} <= failed()
    assert candidate.qualified is False


def test_ai_worker_is_independent(observer):
    _, engine, _ = observer
    assert engine.ai_lab.monitor is None


@pytest.mark.parametrize(
    "scenario, label",
    [
        ("quiet", "no_new_retained_reserve"),
        ("delayed", "matching_quote_in_window"),
        ("late", "reserve_in_window_unproven"),
        ("disconnect", "stream_gap_observed"),
    ],
)
def test_checkpoint_evidence_from_reader(observer, monkeypatch, scenario, label):
    from datetime import timedelta
    from types import SimpleNamespace

    import pump_wire as wire
    from signal_arcade import investigation
    from signal_arcade.intelligence.reserve_refresh import validated_learning_state
    from signal_arcade.models import Side
    from signal_arcade.paper.economics import quote_state
    from test_learning import make_decision
    from test_pump_accounts import NOW, refresh

    client, engine, _ = observer
    state = refresh(engine.solana.decoder, wire.PUMP)
    wall = NOW
    engine.monitor.started = NOW.timestamp()
    monkeypatch.setattr(
        investigation,
        "time",
        SimpleNamespace(time=lambda: wall.timestamp(), process_time=lambda: 1.0),
    )
    assert engine.learning.register(
        make_decision(NOW, state.mint), state, live=True, evaluation_actionable=True
    )
    row = engine.learning.observations[state.mint]
    at = NOW + timedelta(seconds=70)
    wall = at
    if scenario == "disconnect":
        engine.monitor.gap(at)
    if scenario in ("delayed", "late"):
        state = validated_learning_state(
            state,
            wire.snapshot(wire.PUMP, slot=102),
            engine.solana.decoder,
            requested_at=at,
            observed_at=at,
        )
        if scenario == "late":
            wall += timedelta(seconds=60)
        # Another consumer sees exactly this exit, but learning does not run until expiry.
        quote_state(
            state,
            Side.SELL,
            row.token_units,
            state.fee_bps,
            row.checkpoint_network_fee_lamports,
            now=at,
            stale_after=20,
            monitor=engine.monitor,
            consumer="mark",
        )
    wall = NOW + timedelta(seconds=151)
    assert engine.learning.expire_checkpoints(wall, states={state.mint: state}) == 2
    data = client.get("/api/v1/diagnostics").json()["investigation"]
    assert data["errors"] == 0
    evidence = data["recent_missing"]
    assert {s["lane"] for s in evidence} == {"policy", "discovery"}
    assert {s["evidence"] for s in evidence} == {label}
    assert all(s["deadline"] == wall.timestamp() - 1 for s in evidence)
    assert data["counts"]["expiry." + label] == 2
    assert row.checkpoints["60"].net_return is None
    assert engine.learning.expire_checkpoints(wall, states={state.mint: state}) == 0


@pytest.mark.parametrize("cause", ["age_limit", "runtime_changed", "authority_changed"])
def test_discard_evidence_precedes_retry(observer, cause):
    import time

    from test_publication_pressure import queued_job

    _, engine, _ = observer
    job = queued_job(engine)
    if cause == "age_limit":
        job.started_monotonic -= 1000
    elif cause == "runtime_changed":
        job.runtime_context = ("other",)
    else:
        job.authority_context = ("other",)
    assert not engine.learning.finish_training_job(
        job, runtime_context=engine._training_runtime_context()
    )
    engine._record_training_diagnostics(job, False, time.monotonic())
    report = engine.diagnostics._take_events(time.time())[0]
    assert report["result"] == cause
    assert engine.monitor.snapshot()["counts"]["training.stale." + cause] == 1


def test_fitting_and_proof_reports_survive_storage(settings):
    import time

    from signal_arcade.orchestrator import Orchestrator
    from test_publication_backlog import collect
    from test_v1104_training_history import training_fixture

    learner, db, _ = training_fixture(settings, count=400)
    engine = Orchestrator(settings)
    learner.monitor = engine.monitor
    store = DiagnosticsStore(engine.diagnostics.directory)
    try:
        job = learner.prepare_next_training(("season",))
        learner.fit_training_job(job)
        assert learner.finish_training_job(job, runtime_context=("season",))
        engine._record_training_diagnostics(job, True, time.monotonic())
        group = collect(engine.diagnostics)
        training, *proofs = group["events"]
        assert training["result"] == "fitted"
        assert training["skips"]["sizing"] == "policy_rows"
        assert training["skips"]["exit"] == "complete_horizons"
        assert len(proofs) == len(db.list_challenger_artifacts()) == 3
        assert store.append(group)
        assert store.status()["ranges"]["event"]["rows"] == 4
        assert not store.status()["omitted_events_since_open"]
    finally:
        store.close()
        db.close()
        engine.database.close()


def test_reader_does_not_inherit_dashboard_session(observer):
    from starlette.websockets import WebSocketDisconnect

    client, _, admin = observer
    path = "/api/v1/snapshot"
    assert "provider_settings" in client.get(path, auth=("admin", admin)).json()
    assert "provider_settings" not in client.get(path).json()
    auth = client.headers["authorization"]
    assert (
        client.get(path, headers=[("authorization", auth), ("authorization", auth)]).status_code
        == 401
    )
    with (
        pytest.raises(WebSocketDisconnect) as error,
        client.websocket_connect("/ws", headers={"authorization": auth}),
    ):
        pytest.fail("reader opened a session")
    assert error.value.code == 4401


@pytest.mark.parametrize(
    "failure", ["redirect", "cookie", "missing_role", "restart", "build", "truncated"]
)
def test_failed_capture_never_has_manifest(observer, tmp_path, failure):
    import httpx

    from scripts.investigate import InvalidExport, capture

    app, _, _ = observer
    count = 0

    def send(request):
        nonlocal count
        count += 1
        assert request.method == "GET" and request.url.host == "testserver"
        data = app.get(request.url.path)
        headers = {"X-Signal-Access": "diagnostics", "content-type": data.headers["content-type"]}
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "/"})
        if failure == "cookie":
            headers["set-cookie"] = "unexpected=1"
        if failure == "missing_role":
            headers.pop("X-Signal-Access")
        if count == 5:
            body = data.json()
            body["boot" if failure == "restart" else "build"] = "c" * 32
            return httpx.Response(200, headers=headers, json=body)
        raw = data.content
        if failure == "truncated" and count == 4:
            raw = raw.splitlines()[0]
        return httpx.Response(200, headers=headers, content=raw)

    with (
        httpx.Client(base_url="https://testserver", transport=httpx.MockTransport(send)) as client,
        pytest.raises(InvalidExport),
    ):
        capture(client, app.headers["authorization"].split()[1], tmp_path)
    assert not (tmp_path / "verified.json").exists()
    assert count == {"truncated": 4, "build": 5, "restart": 5}.get(failure, 1)


def test_quote_cost_and_optional_reports_are_bounded(observer, monkeypatch):
    import json
    from random import Random

    import pump_wire as wire
    from signal_arcade.diagnostics_store import MAX_EVENT_PAYLOAD, encode
    from signal_arcade.models import Side
    from signal_arcade.paper.economics import quote_state
    from test_pump_accounts import NOW, refresh

    _, engine, _ = observer
    state = refresh(engine.solana.decoder, wire.SWAP)
    monitor = engine.monitor

    def mark(name, reader):
        return quote_state(
            state,
            Side.SELL,
            10**12,
            state.fee_bps,
            15000,
            now=NOW,
            stale_after=20,
            consumer=name,
            monitor=reader,
        )

    original = mark("mark", None)
    with monitor.lock:
        assert mark("mark", monitor) == original
    assert monitor.skipped == 1
    for name in (
        "buy",
        "sell",
        "mark",
        "entry",
        "size",
        "size_exit",
        "discovery",
        "policy",
        "ai_entry",
        "ai_exit",
    ):
        assert mark(name, monitor) == mark(name, monitor) == original
        assert monitor.counts[f"quote.{name}.repeat"] == 1
        monitor.count(f"quote.{name}.failed")
        assert monitor.times[f"quote.{name}"][0] == 2
    rng = Random(32)  # noqa: S311 -- reproducible compression fixture
    for key in monitor.counts:
        monitor.counts[key] = rng.randrange(2**52, 2**53)
    for values in monitor.times.values():
        values[:] = [rng.randrange(2**52, 2**53) for _ in values]
    events = monitor.events()
    assert {"cost", "trials", "assessment"} <= {x["lane"] for x in events}
    for event in events:
        assert len(json.dumps(event, separators=(",", ":")).encode()) <= 2048
        encode(event, max_payload=MAX_EVENT_PAYLOAD)

    def broken(*_):
        raise RuntimeError()

    monkeypatch.setattr(monitor, "_count", broken)
    assert mark("mark", monitor) == original
    assert monitor.errors == 1


def test_checkpoint_save_busy_is_distinct_from_absent_outcome(observer, monkeypatch):
    import sqlite3
    from datetime import timedelta

    from test_learning import make_decision, make_state
    from test_pump_accounts import NOW

    _, engine, _ = observer
    state = make_state("sample")
    learner = engine.learning
    assert learner.register(make_decision(NOW, state.mint), state, live=True)
    save = learner.database.save_learning_observation

    def busy(row):
        exc = sqlite3.OperationalError()
        exc.sqlite_errorcode = sqlite3.SQLITE_BUSY
        raise exc

    monkeypatch.setattr(learner.database, "save_learning_observation", busy)
    with pytest.raises(sqlite3.OperationalError):
        learner.expire_checkpoints(NOW + timedelta(seconds=151))
    report = engine.monitor.snapshot()
    assert report["counts"]["save_busy"] == 1 and not report["recent_missing"]
    monkeypatch.setattr(learner.database, "save_learning_observation", save)
    assert learner.expire_checkpoints(NOW + timedelta(seconds=152)) == 1
    assert len(engine.monitor.snapshot()["recent_missing"]) == 1


def test_priority_waits_promotions_and_cadence(observer):
    from signal_arcade.models import EventKind, MarketEvent

    _, engine, _ = observer
    queue = engine.event_queue
    for sequence in range(1, 130):
        event = MarketEvent(
            event_id=str(sequence), kind=EventKind.TRADE, source="fixture", mint=str(sequence)
        )
        queue.put_nowait((0 if sequence == 129 else 5, sequence, event))
    assert queue.promote_mint("65") == 1
    while not queue.empty():
        queue.get_nowait()
        queue.task_done()
    view = engine.monitor.snapshot()
    assert view["timing_ns"]["critical_queue"][0] == 1
    assert view["timing_ns"]["ordinary_queue"][0] == 2
    assert view["counts"]["queue_sample_unknown"] == 1
    assert not queue.has_admitted_work


def test_fill_costs_and_duplicate_protection(observer, monkeypatch):
    from datetime import datetime, timedelta

    import pump_wire as wire
    from signal_arcade.models import QuoteCurrency, Side
    from test_broker import make_decision, make_features
    from test_pump_accounts import NOW, refresh

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr("signal_arcade.paper.broker.datetime", Clock)
    _, engine, _ = observer
    broker = engine.broker
    state = refresh(engine.solana.decoder, wire.SWAP)
    broker.initialize(QuoteCurrency.SOL, 10_000_000_000)
    order = broker.submit_decision(make_decision(NOW, state.mint))
    features = make_features(NOW, state.mint)
    assert broker._fill(order, state, features, "early", NOW, None) is None
    buy = broker._fill(order, state, features, "entry", order.fill_after, None)
    assert buy is not None
    assert broker._fill(order, state, features, "again", order.fill_after, None) is None
    after = order.fill_after + timedelta(seconds=1)
    assert broker.schedule_profile_transition_exits(after) == 1
    sale = next(o for o in broker.pending.values() if o.side == Side.SELL)
    sell = broker._fill(sale, state, features, "exit", sale.fill_after, None)
    assert sell is not None
    counts = engine.monitor.snapshot()["counts"]
    for row in (buy, sell):
        prefix = "fill." + row.side.value + "."
        assert counts[prefix + "count"] == 1
        assert counts[prefix + "gross"] == row.gross_sol_lamports
        assert counts[prefix + "net"] == row.net_sol_lamports
        assert (
            sum(counts[prefix + x] for x in ("lp_fee", "creator_fee", "protocol_fee"))
            == row.protocol_fee_lamports
        )
        assert counts[prefix + "priority"] + counts[prefix + "network"] == row.network_fee_lamports
    net = counts["fill.sell.net"] - counts["fill.buy.net"]
    assert net == engine.database.ledger_balance("cash") - 10_000_000_000
    assert not engine.monitor.errors


def test_fit_failure_and_requeue_have_separate_evidence(observer):
    from test_publication_pressure import queued_job

    _, engine, _ = observer
    job = queued_job(engine)
    with pytest.raises(ArithmeticError):
        engine.learning.finish_training_job(job, error=ArithmeticError())
    view = engine.monitor.snapshot()
    assert view["counts"]["training.fit_error"] == view["counts"]["training.requeued"] == 1
    assert "training.committed" not in view["counts"]
    assert engine.learning.training_status()["queued"] == 1


def test_coach_gates_follow_the_saved_experiment_and_handoff():
    from datetime import UTC, datetime

    from signal_arcade.coach import _coach_qualification_gates
    from signal_arcade.intelligence.learning import _skill_qualification_gates
    from signal_arcade.models import ChallengerSkill
    from test_coach import _hypothesis
    from test_entry_proof_status import artifact

    experiment = _hypothesis(datetime.now(UTC))
    experiment.minimum_forward_samples = 80
    experiment.minimum_availability_fraction = 0.85
    experiment.forward_usable_count = 70
    experiment.forward_availability_fraction = 0.8
    gates = {v["id"]: v for v in _coach_qualification_gates(experiment)}
    assert gates["forward_outcomes"]["target"] == 80
    assert gates["outcome_coverage"]["target"] == 0.85
    assert gates["forward_outcomes"]["state"] == gates["outcome_coverage"]["state"] == "not_met"
    candidate = artifact()
    candidate.schema_version = "challenger-skill-coach-v1"
    candidate.skill = ChallengerSkill.MANIPULATION
    candidate.metrics = {"coach_seeded": True}
    ids = {g["id"] for g in _skill_qualification_gates(candidate.skill, candidate)}
    assert ids == {"manipulation_coach_handoff", "manipulation_qualified"}


def test_private_destination_excludes_linked_and_normal_checkouts(tmp_path):
    from scripts.investigate import _private_target

    normal = tmp_path / "normal" / ".git"
    normal.mkdir(parents=True)
    assert _private_target(normal.parent / "review")
    (normal / "HEAD").touch()
    assert not _private_target(normal.parent / "review")
    linked = tmp_path / "worktree" / ".git"
    linked.parent.mkdir()
    linked.touch()
    assert not _private_target(linked.parent / "review")


def test_skill_receipts_are_deduplicated_by_skill_and_lane(observer):
    from datetime import timedelta

    import pump_wire as wire
    from signal_arcade.models import ChallengerEvaluationReceipt, ChallengerSkill
    from test_learning import make_decision
    from test_pump_accounts import NOW, refresh

    _, engine, _ = observer
    state = refresh(engine.solana.decoder, wire.SWAP)
    assert engine.learning.register(
        make_decision(NOW, state.mint), state, live=True, evaluation_actionable=True
    )
    row = engine.learning.observations[state.mint]
    for version in ("first", "second"):
        row.challenger_evaluations[version] = ChallengerEvaluationReceipt(
            artifact_version=version,
            skill=ChallengerSkill.SIZING,
            evaluated_at=NOW,
            proposed_action="keep",
        )
    assert (
        engine.learning.expire_checkpoints(NOW + timedelta(seconds=150), states={state.mint: state})
        == 0
    )
    assert (
        engine.learning.expire_checkpoints(NOW + timedelta(seconds=151), states={state.mint: state})
        == 2
    )
    counts = engine.monitor.snapshot()["counts"]
    assert counts["evaluated.sizing.discovery.60.pump_swap.expired"] == 1
    assert not any(key.startswith("evaluated.sizing.policy") for key in counts)


def test_investigation_history_cadence_preserves_proof_priority(observer, monkeypatch):
    from types import SimpleNamespace

    from signal_arcade import diagnostics
    from test_publication_backlog import reports

    _, engine, _ = observer
    recorder = engine.diagnostics
    tick = 0
    monkeypatch.setattr(diagnostics, "time", SimpleNamespace(monotonic=lambda: tick))
    engine.monitor.count("training.prepared")
    engine.monitor.count("learning.checkpoint_updates")
    recorder.optional_events(engine.monitor.events())
    recorder.publication(reports(proofs=6))
    first = recorder._take_events(1)
    assert len(first) == 8 and all("publication" in event for event in first[:7])
    assert first[-1]["kind"] == "investigation"
    second = recorder._take_events(2)
    assert len(second) == 1 and second[0]["lane"] != first[-1]["lane"]
    for tick in (300, 1799):
        recorder.optional_events(engine.monitor.events())
        assert not recorder._take_events(tick)
    tick = 1800
    recorder.optional_events(engine.monitor.events())
    assert len(recorder._take_events(tick)) == 2
    assert recorder.total_dropped == 0


def test_protected_proxy_sends_placeholder_unchanged_and_requires_reader(observer, tmp_path):
    import httpx

    from scripts.investigate import InvalidExport, capture

    app, _, _ = observer
    placeholder = "test-proxy-placeholder"
    requests = []

    def proxy(request):
        assert request.url.scheme == "https"
        assert request.headers["authorization"] == "Bearer " + placeholder
        assert request.method == "GET"
        requests.append(request.url.path)
        # Only the disposable proxy has the real reader binding.
        response = app.get(str(request.url))
        return httpx.Response(
            200,
            headers={
                "X-Signal-Access": response.headers["X-Signal-Access"],
                "Content-Type": response.headers["Content-Type"],
            },
            content=response.content,
        )

    with httpx.Client(
        base_url="https://testserver", transport=httpx.MockTransport(proxy)
    ) as client:
        with pytest.raises(InvalidExport):
            capture(client, placeholder, tmp_path)
        assert not requests
        capture(client, placeholder, tmp_path, protected_proxy=True)
    assert len(requests) == 5
    assert (tmp_path / "verified.json").exists()
    assert all(placeholder.encode() not in path.read_bytes() for path in tmp_path.iterdir())


def test_protected_proxy_cannot_silently_fall_back_to_direct(monkeypatch, tmp_path):
    import sys

    from scripts import investigate

    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    monkeypatch.delenv("https_proxy", raising=False)
    monkeypatch.setenv("SIGNAL_ARCADE_DIAGNOSTICS_URL", "https://example.invalid")
    folder = tmp_path / "capture"
    monkeypatch.setattr(
        sys, "argv", ["investigate.py", "--protected-proxy", "--capture", str(folder)]
    )
    monkeypatch.setattr(investigate.httpx, "Client", lambda **kw: pytest.fail("unexpected request"))
    assert investigate.main() == 1
    assert not folder.exists()
