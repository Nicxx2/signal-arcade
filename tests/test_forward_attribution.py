"""Descriptive evidence cannot repair missing proof or confer authority."""

from datetime import timedelta

import pytest
from signal_arcade.intelligence.learning import (
    ENTRY_MINIMUM_TOP_UPLIFT,
    _entry_family_proof_gates,
    _entry_qualification_gates,
)
from test_champion_impact import comparison, report, rows_for
from test_entry_proof_status import artifact
from test_learning import qualified_model


def test_entry_uplift_uses_original_operands_at_the_fitting_boundary():
    baseline = 0.1
    top = baseline + ENTRY_MINIMUM_TOP_UPLIFT
    assert top - baseline < ENTRY_MINIMUM_TOP_UPLIFT
    model = qualified_model("precision", 0.2, 100)
    model.learner_top_mean_return = top
    model.baseline_top_mean_return = baseline
    gates = _entry_qualification_gates(
        model,
        usable_outcomes=100,
        current_availability={
            "availability_fraction": 1,
            "minimum_fraction": 0.7,
            "observed_count": 100,
        },
        activation_available=True,
    )
    assert next(g for g in gates if g["id"] == "top_uplift")["state"] == "passed"
    item = artifact()
    item.metrics.update(top_uplift=top - baseline, top_return=top, baseline_top_return=baseline)

    def state():
        return next(g for g in _entry_family_proof_gates(item) if g["id"] == "entry_top_uplift")[
            "state"
        ]

    assert state() == "passed"
    del item.metrics["baseline_top_return"]
    assert state() == "collecting"


@pytest.mark.parametrize(
    "reason",
    ["late", "clock", "route", "future_reserve", "identity", "unsupported", "conflicting_net"],
)
def test_contradictory_outcomes_stay_unknown(reason):
    rows, versions = rows_for()
    for row in rows:
        point = row.size_trials["0.5"].checkpoints["300"]
        if reason == "late":
            for trial in row.size_trials.values():
                trial.checkpoints["300"].observed_at += timedelta(seconds=90, microseconds=1)
            row.checkpoints["300"].observed_at = point.observed_at
        elif reason == "clock":
            point.observed_at += timedelta(microseconds=1)
        elif reason == "route":
            point.route_event_id = "different"
            row.size_trials["1"].checkpoints["300"].route_event_id = "original"
        elif reason == "future_reserve":
            point.reserve_observed_at = point.observed_at + timedelta(seconds=1)
        elif reason == "identity":
            row.entry_at -= timedelta(seconds=1)
        elif reason == "unsupported":
            row.evidence_schema_version = "unrecognized"
        else:
            point.net_return = 0.25
    value = comparison(report(rows, versions), "sizing")
    assert value["observed_count"] == 30
    assert value["usable_count"] == 0
    assert value["mean_advantage"] is None


def test_upstream_unknown_does_not_count_as_downstream_support():
    rows, versions = rows_for(("entry", "manipulation"))
    for row in rows:
        del row.challenger_evaluations[versions["entry"]]
    result = comparison(report(rows, versions), "manipulation")
    assert result["actions"]["unavailable"] == 30
    assert result["usable_count"] == 0


def test_same_decision_cannot_earn_multiple_credits_with_conflicting_mints():
    rows, versions = rows_for(("entry",))
    for row in rows:
        row.decision_id = "shared-id"
    value = comparison(report(rows, versions), "entry")
    assert value["usable_count"] == 0
    assert value["state"] == "collecting"


@pytest.mark.parametrize(
    "reason", ["economic_context", "disabled", "mismatched_features", "missing_join", "no_consent"]
)
def test_restart_refuses_incompatible_authority(settings, monkeypatch, reason):
    from signal_arcade.database import Database
    from signal_arcade.intelligence.learning import LearningEngine
    from signal_arcade.models import ChallengerSkill
    from test_participation_progression import activate_first

    db = Database(settings.database_path)
    try:
        db.set_setting("demo_mode", False)

        def restart():
            return LearningEngine(db, settings, configuration_fingerprint=lambda: "current")

        original = restart()
        champion = activate_first(original, ChallengerSkill.SIZING)
        assert restart().active_skill_versions == {"sizing": champion.version}
        if reason == "disabled":
            db.set_setting("disabled_learning_models", [champion.version])
        elif reason == "missing_join":
            state = original._current_skill_state(ChallengerSkill.SIZING)
            state.joined_at = None
            db.save_challenger_skill_state(state)
        elif reason == "no_consent":
            db.set_setting("challenger_consent_granted", False)
        else:
            field = (
                "configuration_fingerprint"
                if reason == "economic_context"
                else "feature_schema_version"
            )
            stale = champion.model_copy(update={field: "historical"})
            monkeypatch.setattr(db, "list_challenger_artifacts", lambda: [stale])
        restored = restart()
        assert not restored.active_skill_versions
        assert champion.version in restored.skill_artifacts
        assert len(restored.evidence_episodes) == 30
    finally:
        db.close()


def test_unselective_veto_and_unknown_outcomes_remain_visible():
    rows, versions = rows_for(("entry",), count=60)
    for index, row in enumerate(rows):
        if index:
            row.challenger_evaluations[versions["entry"]].proposed_action = "veto"
        if index in (0, 1, 2):
            row.checkpoints["300"].net_return = 0.25
            row.checkpoints["300"].exit_value_lamports = 1250
        if index == 3:
            row.checkpoints["300"].missing_reason = "stale_route"
    result = comparison(report(rows, versions), "entry")
    assert result["state"] == "positive"
    assert result["better_count"] == 56
    assert result["worse_count"] == 2
    assert result["equal_count"] == 1
    assert result["action_outcomes"]["supported_veto"] == {
        "profit": 2,
        "loss": 56,
        "flat": 0,
        "unknown": 1,
    }
    assert result["action_outcomes"]["supported_entry"]["profit"] == 1


def test_regime_reversal_and_missingness_are_visible_before_averaging():
    rows, versions = rows_for(("entry",), count=60)
    for index, row in enumerate(rows):
        row.challenger_evaluations[versions["entry"]].proposed_action = "veto"
        row.venue = "pump_curve" if index % 2 == 0 else "pump_swap"
        change = (-100 if index < 30 else 100) + (-200 if index % 2 == 0 else 200)
        row.checkpoints["300"].net_return = change / 1000
        row.checkpoints["300"].exit_value_lamports = 1000 + change
    result = comparison(report(rows, versions), "entry")
    assert result["state"] == "uncertain"
    groups = {item["group"]: item for item in result["slices"]}
    assert groups["earlier"]["mean_advantage"] == pytest.approx(0.1)
    assert groups["recent"]["mean_advantage"] == pytest.approx(-0.1)
    assert groups["pump_curve"]["mean_advantage"] == pytest.approx(0.2)
    assert groups["pump_swap"]["mean_advantage"] == pytest.approx(-0.2)
    for row in rows[30:]:
        row.checkpoints["300"].missing_reason = "unknown"
    value = comparison(report(rows, versions), "entry")
    assert value["state"] == "collecting"
    assert value["slices"][1]["mean_advantage"] is None
    assert value["slices"][1]["observed_count"] == 30


@pytest.mark.parametrize(
    ("exit_return", "state", "delta"),
    [(-0.06, "positive", 0.04), (-0.1, "uncertain", 0), (-0.2, "negative", -0.1)],
)
def test_frozen_exit_both_sides_lose(exit_return, state, delta):
    rows, versions = rows_for(("exit",))
    for row in rows:
        row.checkpoints["600"].net_return = -0.1
        row.checkpoints["300"].net_return = exit_return
        row.checkpoints["600"].exit_value_lamports = 900
        row.checkpoints["300"].exit_value_lamports = 1000 + round(exit_return * 1000)
        row.checkpoints["300"].observed_at += timedelta(seconds=90)
        row.checkpoints["300"].reserve_observed_at = row.checkpoints["300"].observed_at
    value = comparison(report(rows, versions), "exit")
    assert value["state"] == state
    assert value["supported_mean"] == pytest.approx(exit_return)
    assert value["mean_advantage"] == pytest.approx(delta)


def test_policy_clock_stream_matches_resolution_counts_for_ties_and_disorder():
    from datetime import UTC, datetime
    from random import Random

    from signal_arcade.intelligence.learning import _PolicyInterval

    boundary = datetime(2026, 1, 1, tzinfo=UTC)
    random = Random(100)  # noqa: S311 - reproducible permutations of synthetic clocks
    for _ in range(1000):
        old = random.randrange(20)
        offsets = random.choices([-4, -1, 0, 1, 2], k=random.randrange(42))
        interval = _PolicyInterval(10, boundary, -old)
        expected = sum(v > 0 for v in offsets) + max(0, offsets.count(0) - old)
        assert any(interval.observe(boundary + timedelta(microseconds=v)) for v in offsets) == (
            expected >= 10
        )


def test_sizing_exposure_uses_spent_cost_only_on_known_pairs():
    rows, versions = rows_for(("sizing",))
    rows[0].size_trials["0.5"].checkpoints.clear()
    rows[1].challenger_evaluations[versions["sizing"]].in_distribution = False
    rows[2].challenger_evaluations[versions["sizing"]].parameters["bounded_multiplier"] = 2
    value = comparison(report(rows, versions), "sizing")
    assert value["usable_count"] == 29
    assert value["paired_fallback_count"] == 1
    assert value["exposure"] == {
        "reduced_lamports": 13500,
        "added_lamports": 1000,
        "higher_loss_count": 1,
    }


def test_incompatible_actual_legs_do_not_establish_a_comparable_trade():
    from test_execution_activity import example, result

    entry, close, decision = example()
    close.execution_model_version = "different"
    totals = result([(entry, close, decision)])["outcomes"][0]
    assert totals["closed_count"] == 0 and totals["unresolved_count"] == 1


def test_battle_guards_report_all_failures_without_awarding_a_crown():
    from signal_arcade.intelligence.learning import TOURNAMENT_PROOF_VERSION, _promotion_blockers

    battle = dict(
        result="collecting",
        proof_version=TOURNAMENT_PROOF_VERSION,
        common_usable_count=29,
        availability_fraction=0.69,
        uplift_lower_bound=0,
        champion_winner_vetoes=0,
        candidate_winner_vetoes=2,
        candidate_harm_count=11,
    )
    assert len(_promotion_blockers(battle)) == 5
    battle.update(
        common_usable_count=30,
        availability_fraction=0.7,
        uplift_lower_bound=0.0001,
        candidate_winner_vetoes=1,
        candidate_harm_count=10,
    )
    assert not _promotion_blockers(battle)
    assert battle["result"] == "collecting"
    battle["proof_version"] = "unknown"
    assert not _promotion_blockers(battle)


def test_known_stale_reserves_do_not_get_credit_even_inside_checkpoint_window():
    rows, versions = rows_for(("entry",))
    for row in rows:
        point = row.checkpoints["300"]
        point.reserve_observed_at = point.observed_at - timedelta(seconds=20, microseconds=1)
    assert comparison(report(rows, versions, stale_after=20), "entry")["usable_count"] == 0


def test_incompatible_entry_proof_is_explained():
    from signal_arcade.intelligence.learning import _skill_qualified

    item = artifact()
    item.metrics["evidence_schema_current"] = False
    assert not _skill_qualified(item)
    gates = _entry_family_proof_gates(item)
    assert next(g for g in gates if g["id"] == "entry_evidence_contract")["state"] == "not_met"


@pytest.mark.parametrize("source", ["entry", "sizing", "age_only", "contradictory_route"])
def test_a_fresh_checkpoint_cannot_vouch_for_different_or_stale_evidence(source):
    rows, versions = rows_for()
    for row in rows:
        point = row.checkpoints["300"]
        point.reserve_observed_at = point.observed_at
        stale = timedelta(seconds=20, microseconds=1)
        if source == "entry":
            row.entry_reserve_observed_at = row.entry_at - stale
        for trial in row.size_trials.values():
            sample = trial.checkpoints["300"]
            sample.reserve_observed_at = point.reserve_observed_at
            if source == "sizing":
                sample.reserve_observed_at = sample.observed_at - stale
            elif source == "age_only":
                sample.reserve_observed_at = None
                sample.reserve_age_seconds = stale.total_seconds()
                point.reserve_observed_at = None
            elif source == "contradictory_route":
                sample.route_event_id = "different-event"
                point.route_event_id = "original-event"
    value = comparison(report(rows, versions, stale_after=20), "sizing")
    assert value["observed_count"] == value["unknown_count"] == 30
    assert value["mean_advantage"] is None


@pytest.mark.parametrize("role", ["entry", "manipulation", "exit"])
@pytest.mark.parametrize("winners", [1, 2])
def test_economic_tail_can_reverse_an_apparent_advantage(role, winners):
    rows, versions = rows_for((role,), 60)
    for i, row in enumerate(rows):
        cost = 1_000_000
        row.entry_cost_lamports = cost
        row.entry_reserve_observed_at = row.created_at
        receipt = row.challenger_evaluations[versions[role]]
        receipt.proposed_action = "veto" if role != "exit" else "300"
        for key in ("300", "600"):
            p = row.checkpoints[key]
            p.reserve_observed_at = p.observed_at
            p.route_event_id = f"quote-{i}-{key}"
            p.route_source = "pump_curve"
            p.exit_value_lamports = cost if key == "600" else 61_000_000 if i < winners else 100_000
            p.net_return = 0 if key == "600" else 10 if i < winners else -0.9
    before = [row.model_dump_json() for row in rows]
    result = comparison(report(rows + rows[:2], versions), role)
    if role == "exit":
        # Exit compares a frozen earlier review with its normal 10-minute hold.
        assert result["reference_mean"] == 0
        assert result["supported_mean"] == pytest.approx(0.115 if winners == 1 else 1.13)
        return
    expected = 0.115 if winners == 1 else 1.13
    assert result["usable_count"] == 60
    assert result["reference_mean"] == pytest.approx(expected)
    assert result["supported_mean"] == 0
    assert result["mean_advantage"] == pytest.approx(-expected)
    assert result["lower_bound"] < 0 < result["upper_bound"]
    assert result["state"] == "uncertain"
    assert result["action_outcomes"]["supported_veto"]["profit"] == winners
    assert before == [row.model_dump_json() for row in rows]


@pytest.mark.parametrize("loss", ["clock", "cost", "proceeds", "source", "entry", "route", "units"])
def test_missing_economic_evidence_stays_in_resolved_population(loss):
    rows, versions = rows_for(("entry",))
    for row in rows:
        point = row.checkpoints["300"]
        if loss == "clock":
            point.reserve_observed_at = point.reserve_age_seconds = None
        elif loss == "cost":
            row.entry_cost_lamports = None
        elif loss == "proceeds":
            point.exit_value_lamports = None
        elif loss == "source":
            point.route_source = None
        elif loss == "route":
            point.route_event_id = None
        elif loss == "entry":
            row.entry_reserve_observed_at = None
        else:
            row.token_units = None
    value = comparison(report(rows, versions, stale_after=20), "entry")
    assert value["observed_count"] == value["unknown_count"] == 30
    assert value["reference_mean"] is None and value["state"] == "collecting"


def test_team_uses_the_original_capital_base_after_a_veto_and_size_change():
    rows, versions = rows_for(("entry", "sizing"), 60)
    for i, row in enumerate(rows):
        if i % 2:
            row.challenger_evaluations[versions["entry"]].proposed_action = "veto"
        else:
            for h in ("300", "600"):
                point = row.size_trials["0.5"].checkpoints[h]
                point.exit_value_lamports = 30500
                point.net_return = 10
    result = report(rows, versions)
    team = comparison(result, "team")
    assert team["reference_mean"] == pytest.approx(-0.4)
    assert team["supported_mean"] == 15
    assert comparison(result, "sizing")["supported_mean"] == 30
    assert comparison(result, "sizing")["not_reached_count"] == 30


@pytest.mark.parametrize(
    "defect", ["entry_identifier", "other_mint", "reserve_clock", "empty_liquidity"]
)
def test_contradictory_evidence_cannot_back_a_return(defect):
    rows, versions = rows_for(("entry",))
    for row in rows:
        point = row.checkpoints["300"]
        if defect == "entry_identifier":
            row.entry_route_event_id = None
        elif defect == "other_mint":
            point.route_snapshot = {"route_identity": ["another", "pump_swap"]}
        elif defect == "reserve_clock":
            point.route_snapshot = {"observed_at": row.entry_at.isoformat()}
        else:
            point.route_snapshot = {"economic_state": "empty_route"}
    item = comparison(report(rows, versions), "entry")
    assert item["unknown_count"] == item["observed_count"] == 30
