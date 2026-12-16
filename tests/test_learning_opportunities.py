"""Controlled checkpoint clocks and independent, disjoint Policy training cohorts."""

from datetime import UTC, datetime, timedelta

import pytest
from signal_arcade.event_queue import SeasonEventQueue
from signal_arcade.intelligence.learning import LearningEngine
from signal_arcade.investigation import Investigation
from signal_arcade.models import ChallengerSkill, EventKind, LearningCheckpoint, MarketEvent
from test_learning import make_decision, make_state
from test_participation_progression import progression, record_policy  # noqa: F401


def test_recurring_ordinary_delays_are_not_locked_to_one_phase(monkeypatch):
    from signal_arcade import investigation

    queue = SeasonEventQueue(1)
    queue.monitor = Investigation("test")
    event = MarketEvent(event_id="test", source="fixture", kind=EventKind.TRADE, mint="test")
    tick = 0
    monkeypatch.setattr(investigation.time, "monotonic_ns", lambda: tick)
    for sequence in range(1, 4097):
        queue.put_nowait((5, sequence, event))
        tick += 1000 if sequence % 64 == 5 else 1
        assert queue.get_nowait() == (5, sequence, event)
        queue.task_done()
    assert queue.monitor.times["ordinary_queue"] == [64, 1063, 1000]
    assert not queue.has_admitted_work


@pytest.mark.parametrize("policy", [False, True])
def test_last_fresh_cache_before_another_heartbeat(progression, policy):  # noqa: F811
    learner, _, settings = progression
    now = datetime.now(UTC)
    states = {}
    learner.monitor = Investigation("fixture")
    for index in range(40):
        mint = f"token-{index:02}"
        decision = make_decision(now - timedelta(seconds=100), mint)
        decision.configuration_fingerprint = learner.configuration_fingerprint()
        state = states[mint] = make_state(mint)
        assert learner.register(decision, state, live=True, evaluation_actionable=policy)
        state.last_reserve_at = now - timedelta(
            seconds=settings.stale_market_seconds if index >= 20 else 0
        )
        state.last_reserve_event_id = mint
    lanes = 2 if policy else 1
    assert learner.sample_due_checkpoints(states, now, live=True) == 20 * lanes
    assert (
        learner.sample_due_checkpoints(states, now + timedelta(seconds=5), live=True) == 20 * lanes
    )
    assert learner.expire_checkpoints(now + timedelta(seconds=51), states=states) == 0
    rows = [*learner.observations.values(), *learner.evidence_episodes.values()]
    assert len(rows) == 40 * lanes
    for row in rows:
        point = row.checkpoints["60"]
        assert point.net_return is not None
        assert point.route_event_id == row.mint
        assert point.reserve_observed_at == states[row.mint].last_reserve_at
        assert point.observed_at == now + timedelta(seconds=5 if row.mint < "token-20" else 0)
    assert learner.monitor.errors == learner.monitor.skipped == 0


def add_policy(learner, start, stop, *, complete=True):
    origin = datetime.now(UTC) - timedelta(days=4)
    for index in range(start, stop):
        at = origin + timedelta(minutes=index * 20)
        episode = record_policy(learner, f"sample-{index}", at)
        if complete:
            episode.checkpoints["60"] = LearningCheckpoint(
                horizon_seconds=60, observed_at=at + timedelta(seconds=60), net_return=-0.05
            )
            learner.database.save_learning_evidence_episode(episode)


def test_policy_can_fit_without_discovery_or_duplicate_on_restart(progression):  # noqa: F811
    learner, database, settings = progression
    add_policy(learner, 0, 90)
    assert not learner._training_rows()
    assert len(learner.evidence_episodes) == 90
    learner.request_current_training()
    assert learner.run_next_training()
    assert not learner.models
    assert sorted(a.skill.value for a in learner.skill_artifacts.values()) == [
        "exit",
        "exit",
        "sizing",
    ]
    assert not learner.active_skill_versions
    restored = LearningEngine(
        database, settings, configuration_fingerprint=learner.configuration_fingerprint
    )
    restored.request_current_training()
    assert restored.prepare_next_training() is None
    assert set(restored.skill_artifacts) == set(learner.skill_artifacts)


def test_exit_without_sizing_or_entry(progression):  # noqa: F811
    learner, _, _ = progression
    add_policy(learner, 0, 60)
    learner.request_current_training()
    assert learner.run_next_training()
    assert len(learner.skill_artifacts) == 2
    assert {a.skill for a in learner.skill_artifacts.values()} == {ChallengerSkill.EXIT}
    assert not learner.models


def test_unconfirmed_migration_cannot_consume_last_compatible_turn(progression):  # noqa: F811
    learner, _, _ = progression
    now = datetime.now(UTC)
    states = {}
    for mint in ("awaiting-pool", "valid"):
        decision = make_decision(now - timedelta(seconds=150), mint)
        decision.configuration_fingerprint = learner.configuration_fingerprint()
        state = states[mint] = make_state(mint)
        assert learner.register(decision, state, live=True, evaluation_actionable=True)
        state.last_reserve_at = now
    learner.observations["awaiting-pool"].requires_pool = True
    for row in learner.evidence_episodes.values():
        if row.mint == "awaiting-pool":
            row.requires_pool = True
    assert learner.sample_due_checkpoints(states, now, live=True, max_observations=1) == 2
    assert learner.expire_checkpoints(now + timedelta(microseconds=1), states=states) == 2
    for item in [*learner.observations.values(), *learner.evidence_episodes.values()]:
        point = item.checkpoints["60"]
        if item.mint == "valid":
            assert point.net_return is not None
        else:
            assert point.missing_reason == "migration_route_unconfirmed"


def test_sizing_while_entry_waits_and_exit_matures_later(settings):
    from test_v1104_training_history import training_fixture

    learner, db, _ = training_fixture(settings)
    try:
        assert learner.run_next_training()
        published = [m.version for m in learner.models]
        add_policy(learner, 0, 90, complete=False)
        learner.request_current_training()
        job = learner.prepare_next_training()
        assert job is not None
        learner.fit_training_job(job)
        assert not job.workspace.observations
        assert job.workspace.fit_result == "policy_only"
        assert job.workspace._training_output.skips["discovery"] == "readiness_interval"
        assert learner.finish_training_job(job)
        assert [m.version for m in learner.models] == published
        assert (
            len([a for a in learner.skill_artifacts.values() if a.skill == ChallengerSkill.SIZING])
            == 1
        )
        assert not any(a.skill == ChallengerSkill.EXIT for a in learner.skill_artifacts.values())
        for episode in learner.evidence_episodes.values():
            episode.checkpoints["60"] = LearningCheckpoint(
                horizon_seconds=60,
                observed_at=episode.entry_at + timedelta(seconds=60),
                net_return=-0.1,
            )
        learner.request_current_training()
        job = learner.prepare_next_training(("old",))
        assert job
        learner.fit_training_job(job)
        assert not learner.finish_training_job(job, runtime_context=("new",))
        assert not any(a.skill == ChallengerSkill.EXIT for a in db.list_challenger_artifacts())
        retry = learner.prepare_next_training()
        assert retry
        learner.release_unpublished_training_job(retry)
        assert learner.run_next_training()
        assert [m.version for m in learner.models] == published
        assert (
            len([a for a in learner.skill_artifacts.values() if a.skill == ChallengerSkill.EXIT])
            == 2
        )
        assert (
            len([a for a in learner.skill_artifacts.values() if a.skill == ChallengerSkill.SIZING])
            == 1
        )
    finally:
        db.close()


def test_only_new_independent_policy_outcomes_trigger_refit(progression):  # noqa: F811
    learner, db, _ = progression
    add_policy(learner, 0, 90)
    learner.request_current_training()
    assert learner.run_next_training()
    first = set(learner.skill_artifacts)
    add_policy(learner, 90, 99)
    learner.request_current_training()
    assert learner.prepare_next_training() is None
    add_policy(learner, 99, 100)
    last = next(r for r in learner.evidence_episodes.values() if r.mint == "sample-99")
    last.configuration_fingerprint = "different-economics"
    learner.request_current_training()
    assert learner.prepare_next_training() is None
    last.configuration_fingerprint = learner.configuration_fingerprint()
    learner.request_current_training()
    job = learner.prepare_next_training()
    assert job
    learner.fit_training_job(job)
    with pytest.raises(ArithmeticError):
        learner.finish_training_job(job, error=ArithmeticError())
    assert set(learner.skill_artifacts) == first
    assert learner.run_next_training()
    assert len(learner.skill_artifacts) == len(db.list_challenger_artifacts()) == 6
    assert first < set(learner.skill_artifacts)
    assert not learner.active_skill_versions


@pytest.mark.parametrize("expire", [False, True])
def test_exit_maturity_wakes_trainer_without_another_primary(progression, expire):  # noqa: F811
    learner, _, _ = progression
    now = datetime.now(UTC)
    row = record_policy(learner, "only", now - timedelta(seconds=600))
    row.checkpoints.pop("600")
    row.checkpoints["60"] = LearningCheckpoint(
        horizon_seconds=60, observed_at=now - timedelta(seconds=540), net_return=0.1
    )
    state = make_state("only")
    state.last_reserve_at = now
    assert not learner.has_pending_training()
    if expire:
        learner.expire_checkpoints(now + timedelta(seconds=91), states={})
    else:
        learner.observe_market(state, now, live=True)
    assert (row.checkpoints["600"].net_return is None) is expire
    assert learner.has_pending_training()


@pytest.mark.parametrize("program_name", ["PUMP", "SWAP"])
@pytest.mark.parametrize("late_us", [0, 1])
def test_native_routes_use_original_clocks_across_horizons(
    progression,  # noqa: F811
    program_name,
    late_us,
):
    import pump_wire as wire
    from signal_arcade.intelligence.learning import LEARNING_HORIZONS_SECONDS
    from signal_arcade.intelligence.reserve_refresh import validated_learning_state
    from signal_arcade.providers.anchor import AnchorEventDecoder
    from test_pump_accounts import IDL_DIR, NOW, refresh

    learner, _, settings = progression
    learner.monitor = Investigation("native")
    decoder = AnchorEventDecoder([IDL_DIR / "pump.json", IDL_DIR / "pump_amm.json"])
    program = getattr(wire, program_name)
    state = refresh(decoder, program)
    decision = make_decision(NOW, state.mint)
    decision.configuration_fingerprint = learner.configuration_fingerprint()
    assert learner.register(decision, state, live=True, evaluation_actionable=True)
    for index, horizon in enumerate(LEARNING_HORIZONS_SECONDS):
        at = NOW + timedelta(seconds=horizon)
        state = validated_learning_state(
            state,
            wire.snapshot(program, slot=102 + index),
            decoder,
            requested_at=at,
            observed_at=at,
        )
        tick = at + timedelta(seconds=settings.stale_market_seconds, microseconds=late_us)
        states = {state.mint: state}
        assert learner.sample_due_checkpoints(states, tick, live=True) == (0 if late_us else 2)
        assert not learner.sample_due_checkpoints(states, tick, live=True)
        assert learner.expire_checkpoints(at + timedelta(seconds=91), states=states) == (
            2 if late_us else 0
        )
        for lane in ("discovery", "policy"):
            label = "expired" if late_us else "usable"
            assert learner.monitor.counts[f"{lane}.{horizon}.{state.venue}.{label}"] == 1
    assert learner.monitor.errors == learner.monitor.skipped == 0


def test_contextual_exit_cannot_hide_missing_outcomes(progression):  # noqa: F811
    learner, _, _ = progression
    add_policy(learner, 0, 60)
    for row in list(learner.evidence_episodes.values())[:2]:
        row.checkpoints["60"].net_return = None
        row.checkpoints["60"].missing_reason = "stale_cached_route"
    learner.request_current_training()
    job = learner.prepare_next_training()
    learner.fit_training_job(job)
    assert job.workspace._training_output.skips["contextual_exit"] == "usable_60"
    assert learner.finish_training_job(job)
    (only,) = learner.skill_artifacts.values()
    assert only.recipe_version == "exit-horizon-v1"
    assert only.sample_count == 60
    assert not learner.models


def test_unchanged_policy_clocks_do_not_rebuild_evidence(progression, monkeypatch):  # noqa: F811
    learner, _, _ = progression
    add_policy(learner, 0, 90)
    learner.request_current_training()
    assert learner.run_next_training()
    add_policy(learner, 90, 99)

    def unexpected(*args, **kwargs):
        pytest.fail("No tenth resolution. Do not select or copy the Policy history")

    monkeypatch.setattr(learner, "_select_policy_evidence", unexpected)
    monkeypatch.setattr("signal_arcade.intelligence.learning.freeze_training_inputs", unexpected)
    learner.request_current_training()
    assert learner.prepare_next_training() is None


def test_same_instant_resolutions_count_once_per_trajectory(progression):  # noqa: F811
    learner, _, _ = progression
    add_policy(learner, 0, 90)
    learner.request_current_training()
    assert learner.run_next_training()
    latest = max(learner.evidence_episodes.values(), key=lambda row: row.entry_at)
    for index in range(10):
        row = record_policy(learner, f"same-clock-{index}", latest.entry_at)
        row.checkpoints["60"] = latest.checkpoints["60"].model_copy()
        if index == 8:
            learner.request_current_training()
            assert learner.prepare_next_training() is None
    learner.request_current_training()
    assert learner.run_next_training()
    assert len(learner.skill_artifacts) == 6
    learner.request_current_training()
    assert learner.prepare_next_training() is None


def test_ambiguous_exit_clock_does_not_block_independent_sizing(progression):  # noqa: F811
    learner, _, _ = progression
    add_policy(learner, 0, 90)
    first = next(iter(learner.evidence_episodes.values()))
    point = first.checkpoints["60"]
    point.observed_at = point.observed_at.replace(tzinfo=None)
    learner.request_current_training()
    job = learner.prepare_next_training()
    learner.fit_training_job(job)
    assert job.workspace._training_output.skips["exit"] == "unknown_clock"
    assert learner.finish_training_job(job)
    assert [a.skill for a in learner.skill_artifacts.values()] == [ChallengerSkill.SIZING]
