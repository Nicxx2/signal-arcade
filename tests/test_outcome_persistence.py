"""Retries use the ordinary clock and market paths on real disposable learning journals."""

import asyncio
import sqlite3
from datetime import timedelta

import pytest
from signal_arcade.investigation import Investigation
from test_learning import Database, LearningEngine, make_decision, make_state, policy_episode_for
from test_pump_accounts import NOW

HORIZONS = (60, 300, 600, 900, 1200)


@pytest.fixture
def journal(settings):
    database = Database(settings.database_path)
    learner = LearningEngine(database, settings)
    learner.monitor = Investigation("test")
    state = make_state("paper")
    decision = make_decision(NOW, state.mint).model_copy(
        update={
            "season_id": "test-season",
            "season_profile_fingerprint": "a" * 64,
            "configuration_fingerprint": "trial",
        }
    )
    assert learner.register(decision, state, live=True, evaluation_actionable=True)
    yield learner, state
    database.close()


def observe(learner, state, seconds):
    now = NOW + timedelta(seconds=seconds)
    state.last_event_at = state.last_reserve_at = now
    state.last_event_id = state.last_reserve_event_id = f"market-{seconds}"
    return learner.observe_market(state, now, live=True)


def rows(learner):
    return learner.observations["paper"], policy_episode_for(learner, "paper")


@pytest.mark.parametrize("lane", [0, 1], ids=["discovery", "policy"])
@pytest.mark.parametrize("horizon", HORIZONS)
def test_retry_original_observation_after_repeated_abort(journal, lane, horizon):
    learner, state = journal
    for earlier in HORIZONS[: HORIZONS.index(horizon)]:
        assert observe(learner, state, earlier) == 2
    table = ("learning_observations", "learning_evidence_episodes")[lane]
    db = learner.database
    with db._conn:
        db._conn.execute(f"""CREATE TEMP TRIGGER fail_save BEFORE UPDATE ON {table}
                          BEGIN SELECT RAISE(ABORT,'test failure'); END""")
    key = str(horizon)
    for second in (horizon, horizon + 1):
        with pytest.raises(sqlite3.IntegrityError):
            observe(learner, state, second)
        item = rows(learner)[lane]
        assert item.status == "pending" and key not in item.checkpoints
        assert all(key not in trial.checkpoints for trial in item.size_trials.values())
        state.virtual_quote_reserves *= 2
    assert learner.monitor.snapshot()["counts"]["save_error"] == 2
    with db._conn:
        db._conn.execute("DROP TRIGGER fail_save")
    assert observe(learner, state, horizon + 2) == 1
    assert observe(learner, state, horizon + 3) == 0
    restored = LearningEngine(db, learner.settings)
    for current, durable in zip(rows(learner), rows(restored), strict=True):
        point = current.checkpoints[key]
        assert point.net_return is not None
        assert point.route_event_id == f"market-{horizon}"
        assert point.observed_at == NOW + timedelta(seconds=horizon)
        assert current.checkpoints == durable.checkpoints
        assert current.size_trials == durable.size_trials
        assert (durable.status == "complete") == (horizon == 1200)


@pytest.mark.parametrize("after_commit", [False, True])
def test_both_lanes_unacknowledged_until_normal_expiry_retry(journal, monkeypatch, after_commit):
    learner, state = journal
    db = learner.database

    def intercept(save):
        def fail(row):
            if after_commit:
                save(row)
            raise sqlite3.OperationalError("uncertain write")

        return fail

    with monkeypatch.context() as change:
        for name in ("save_learning_observation", "save_learning_evidence_episode"):
            change.setattr(db, name, intercept(getattr(db, name)))
        with pytest.raises(sqlite3.OperationalError):
            observe(learner, state, 300)
        assert all(not row.checkpoints for row in rows(learner))
        assert not learner._training_rows() and not learner.outcomes_seen
        assert not learner._training_requests
        assert learner.monitor.snapshot()["counts"]["save_error"] == 4
    state.virtual_quote_reserves *= 2
    later = NOW + timedelta(seconds=400)
    assert learner.expire_checkpoints(later) == 4
    assert learner.expire_checkpoints(later) == 0
    assert learner.outcomes_seen == 1
    for item in rows(LearningEngine(db, learner.settings)):
        assert item.checkpoints["60"].missing_reason
        assert item.checkpoints["300"].net_return is not None
        assert item.checkpoints["300"].observed_at == NOW + timedelta(seconds=300)
    assert len(learner.monitor.snapshot()["recent_missing"]) == 2


@pytest.mark.parametrize("restart", [False, True])
def test_cancel_before_commit_and_recover_without_backdating(journal, monkeypatch, restart):
    learner, state = journal

    def interrupt(_):
        raise asyncio.CancelledError

    with monkeypatch.context() as change:
        change.setattr(learner.database, "save_learning_evidence_episode", interrupt)
        with pytest.raises(asyncio.CancelledError):
            observe(learner, state, 60)
        assert not rows(learner)[1].checkpoints
    if restart:
        learner.database.close()
        learner = LearningEngine(Database(learner.settings.database_path), learner.settings)
    try:
        learner.expire_checkpoints(NOW + timedelta(seconds=151))
        point = rows(learner)[1].checkpoints["60"]
        assert (point.net_return is None) == restart
        assert point.observed_at == NOW + timedelta(seconds=151 if restart else 60)
    finally:
        if restart:
            learner.database.close()


def test_discovery_only_fit_population_waits_for_confirmed_save(journal, monkeypatch):
    learner, _ = journal
    state = make_state("discovery")
    assert learner.register(make_decision(NOW, state.mint), state, live=True)

    def abort(_):
        raise sqlite3.OperationalError("before commit")

    with monkeypatch.context() as change:
        change.setattr(learner.database, "save_learning_observation", abort)
        with pytest.raises(sqlite3.OperationalError):
            observe(learner, state, 300)
        assert not learner._training_rows()
        assert not learner._training_requests
    assert observe(learner, state, 301) == 2
    assert len(learner._training_rows()) == 1
    assert learner._training_rows()[0][0].checkpoints["300"].observed_at == NOW + timedelta(
        seconds=300
    )
    assert learner._training_requests
