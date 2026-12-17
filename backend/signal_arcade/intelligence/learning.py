from __future__ import annotations

import copy
import hashlib
import json
import math
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from statistics import fmean, median
from time import perf_counter_ns
from typing import Any, Literal, cast

from ..battle_replay import freeze_replay, record_replay, start_replay
from ..config import Settings
from ..database import Database
from ..investigation import Investigation
from ..models import (
    CHECKPOINT_GRACE_SECONDS as CHECKPOINT_GRACE_SECONDS,
)
from ..models import (
    LEARNING_EVIDENCE_SCHEMA_VERSION,
    RISK_LIMITS,
    ChallengerChampionEvent,
    ChallengerEvaluationReceipt,
    ChallengerSizeTrial,
    ChallengerSkill,
    ChallengerSkillArtifact,
    ChallengerSkillState,
    CoachExperimentKind,
    CoachExperimentState,
    CoachHypothesis,
    Decision,
    DecisionAction,
    LearningAssessment,
    LearningCheckpoint,
    LearningEvidenceEpisode,
    LearningEvidenceLane,
    LearningEvidenceStatus,
    LearningMode,
    LearningModel,
    LearningObservation,
    LearningObservationStatus,
    MarketIntegrityState,
    Position,
    RiskMode,
    Side,
    StatisticalModelFamily,
)
from ..paper.economics import completed_curve, quote_state, trade_budget
from ..season_strategy import champion_codename as _challenger_codename
from ..strategy import BASELINE_VERSION, LEARNABLE_BASELINE_VERSIONS
from ..work_timing import timed_work
from . import coverage_policy, exit_context
from .champion_impact import build_impact, economic_return
from .collection_diagnostics import CollectionDiagnostics, CollectionTargets
from .coverage import coverage_breakdown, fitted_coverage_metrics, freeze_quote_failures
from .features import NATIVE_SOL_MINT, WRAPPED_SOL_MINT, TokenState
from .nonlinear import (
    XGBOOST_IMPLEMENTATION_VERSION,
    XGBOOST_MINIMUM_TRAINING_SAMPLES,
    XGBOOST_PARAMETERS,
    XGBOOST_RECIPE_VERSION,
    XGBOOST_ROUNDS,
    XGBOOST_TRAINING_SEED,
    fit_xgboost,
    load_xgboost,
    predict_xgboost,
    xgboost_payload_digest,
)
from .training_job import (
    TRAINING_INPUTS as TRAINING_INPUTS,
)
from .training_job import (
    TrainingJob,
    TrainingOutput,
    TrainingReader,
    freeze_training_inputs,
    observe_training_gc,
    thaw_training_inputs,
    training_job_expired,
)

PRIMARY_HORIZON_SECONDS = 300
LEARNING_HORIZONS_SECONDS = (60, PRIMARY_HORIZON_SECONDS, 600, 900, 1_200)
CHECKPOINT_URGENT_SECONDS = 15
HEARTBEAT_SECONDS = 5
MINIMUM_TRAINING_SAMPLES = 80
MINIMUM_FIT_SAMPLES = 40
MINIMUM_VALIDATION_SAMPLES = 20
MODEL_WINDOW_OBSERVATIONS = 1_000
ENTRY_MINIMUM_OUTCOME_AVAILABILITY = 0.70
ENTRY_MINIMUM_RMSE_RELATIVE_IMPROVEMENT = 0.02
ENTRY_MINIMUM_TOP_RETURN = 0.01
ENTRY_MINIMUM_TOP_UPLIFT = 0.01
ENTRY_MINIMUM_POLICY_SAMPLES = 20
ENTRY_MINIMUM_POLICY_SUPPORTED = 10
ENTRY_MINIMUM_POLICY_VETOES = 5
ENTRY_MINIMUM_POLICY_UPLIFT = 0.0
ENTRY_MAXIMUM_WINNER_VETO_FRACTION = 0.35
ENTRY_POLICY_Z_SCORE = 1.96
ENTRY_MINIMUM_IN_DISTRIBUTION_FRACTION = 0.95
MODEL_SUPPORT_Z_SCORE = 6.0
MINIMUM_FEATURE_SCALE = 0.01
HOLD_TIMING_MINIMUM_SAMPLES = 60
HOLD_TIMING_MINIMUM_AVAILABILITY = 0.70
HOLD_TIMING_MINIMUM_UPLIFT = 0.01
HOLD_TIMING_Z_SCORE = 1.96
HOLD_TIMING_WINDOW_OBSERVATIONS = 1_000
RETRAIN_SAMPLE_INTERVAL = 10
MAX_COMPLETED_OBSERVATIONS = 5_000
MAX_MODEL_VERSIONS = 1_000
MAX_CACHED_NONLINEAR_MODELS = 8
MAX_CLOCK_CHECKPOINTS_PER_TICK = 20
LEARNING_EVENT_CRITICAL_LEAD_SECONDS = 15
LEARNER_VERSION_PREFIX = "learner-v6-"
SKILL_ARTIFACT_VERSION_PREFIX = "challenger-skill-v2-"
CHALLENGER_SKILL_SCHEMA_VERSION = "challenger-skill-v2"
# v5 begins a clean authority cohort after per-mint causal ordering became a hard runtime
# invariant. Earlier evidence stays readable but cannot qualify a policy under stronger timing.
FEATURE_SCHEMA_VERSION = "challenger-features-v5"
LINEAR_IMPLEMENTATION_VERSION = "native-ridge-v1"
ENTRY_VALIDATION_VERSION = "entry-top-group-v2"
LINEAR_RECIPE_VERSION = "linear-v1"
LINEAR_TRAINING_SEED = 0
TOURNAMENT_MINIMUM_COMMON_OUTCOMES = 30
TOURNAMENT_MAXIMUM_COMMON_OUTCOMES = 120
TOURNAMENT_MINIMUM_AVAILABILITY = 0.70
TOURNAMENT_MAXIMUM_COMMON_OBSERVED = math.ceil(
    TOURNAMENT_MAXIMUM_COMMON_OUTCOMES / TOURNAMENT_MINIMUM_AVAILABILITY
)
TOURNAMENT_Z_SCORE = 1.96
TOURNAMENT_PROOF_VERSION = "paired-skill-outcomes-v2"
VETO_SCORING_VERSION = "baseline-fallback-v1"
MAX_PENDING_CHALLENGERS = 4
NONLINEAR_COMPLEXITY_MARGIN = 0.02
RECENT_CHAMPION_JOURNEY_EVENTS = 12
ACTIVE_HEALTH_MINIMUM_SAMPLES = 30
ACTIVE_HEALTH_WINDOW = 60
ACTIVE_HEALTH_MINIMUM_AVAILABILITY = 0.70
ACTIVE_HEALTH_HARM_MARGIN = 0.01
ACTIVE_HEALTH_Z_SCORE = 1.96
INTEGRITY_FEATURE_NAMES = (
    "single_trade_wallet_ratio",
    "round_trip_wallet_ratio",
    "round_trip_volume_ratio",
    "net_quote_flow_ratio",
    "side_alternation_ratio",
    "quantized_amount_repeat_ratio",
    "slot_concentration_hhi",
    "price_direction_consistency",
    "microtrade_count_ratio",
    "meaningful_volume_ratio",
    "meaningful_wallet_ratio",
    "median_trade_quote_sol",
    "price_path_efficiency",
    "rapid_price_reversal_ratio",
    "trade_density_5m",
)
MANIPULATION_FEATURE_NAMES = (
    "danger",
    "confidence",
    "concentration",
    "repetition",
    "coordination",
    *INTEGRITY_FEATURE_NAMES,
)


def _coach_outcome_context_key(
    risk_mode: RiskMode,
    configuration_fingerprint: str | None,
    baseline_version: str,
    feature_schema_version: str,
    dependency_versions: dict[str, str],
) -> str:
    dependencies = ",".join(
        f"{skill}:{version}" for skill, version in sorted(dependency_versions.items())
    )
    material = "\n".join(
        (
            risk_mode.value,
            configuration_fingerprint or "",
            baseline_version,
            feature_schema_version,
            dependencies,
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _evidence_trajectory_key(
    *,
    lane: LearningEvidenceLane,
    mint: str,
    season_id: str | None,
    risk_mode: RiskMode,
    configuration_fingerprint: str | None,
    baseline_version: str,
    feature_schema_version: str,
) -> str:
    """Stable identity for one independent mint-season evidence trajectory."""

    material = "\n".join(
        (
            LEARNING_EVIDENCE_SCHEMA_VERSION,
            lane.value,
            season_id or "unseasoned",
            mint,
            risk_mode.value,
            configuration_fingerprint or "",
            baseline_version,
            feature_schema_version,
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _stable_digest(value: Any) -> str:
    payload = json.dumps(value, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _evidence_cohort_digest(
    rows: Sequence[tuple[LearningObservation | LearningEvidenceEpisode, float]],
) -> str:
    return _stable_digest(
        [
            {
                "id": getattr(item, "observation_id", getattr(item, "episode_id", "")),
                "mint": item.mint,
                "created_at": item.created_at.isoformat(),
                "outcome": outcome,
            }
            for item, outcome in rows
        ]
    )


def _policy_identity_key(item: LearningObservation | LearningEvidenceEpisode) -> str:
    return _policy_identity_digest(
        LEARNING_EVIDENCE_SCHEMA_VERSION,
        item.mint,
        item.risk_mode.value,
        item.configuration_fingerprint,
        item.baseline_version,
        item.feature_schema_version,
    )


@lru_cache(maxsize=16_384)
def _policy_identity_digest(
    evidence_schema: str,
    mint: str,
    risk_mode: str,
    configuration: str | None,
    baseline: str,
    feature_schema: str,
) -> str:
    # Only immutable identity material is reused. Eligibility, the retained first-episode
    # receipt, clocks and outcomes must still be checked against current evidence every time.
    # Bound the process-local cache across long runs, seasons and configuration changes.
    return _stable_digest(
        (evidence_schema, mint, risk_mode, configuration, baseline, feature_schema)
    )


def _policy_evidence_cohort(episodes: Sequence[LearningEvidenceEpisode]) -> str:
    """Fingerprint the immutable Policy population, including unavailable resolved labels."""
    key = str(PRIMARY_HORIZON_SECONDS)
    return "v1:" + _stable_digest(
        [
            {
                "id": item.episode_id,
                "contract": _policy_identity_key(item),
                "entry_at": item.entry_at.astimezone(UTC).isoformat(),
                "features": item.features,
                "outcome": item.checkpoints[key].net_return,
                "observed_at": item.checkpoints[key].observed_at.isoformat(),
                "missing_reason": item.checkpoints[key].missing_reason,
            }
            for item in sorted(episodes, key=lambda value: value.episode_id)
            if key in item.checkpoints
        ]
    )


def _policy_identity(episode: LearningEvidenceEpisode) -> tuple[str, str, str] | None:
    if not (
        episode.lane == LearningEvidenceLane.POLICY
        and episode.evidence_schema_version == LEARNING_EVIDENCE_SCHEMA_VERSION
        and episode.qualification_eligible
        and not episode.synthetic
        and episode.source_mode == "solana_mainnet"
    ):
        return None
    eligible = bool(
        episode.season_id is not None
        and episode.baseline_action == DecisionAction.ENTER
        and episode.baseline_actionable
        and episode.entry_at.utcoffset() is not None
        and _evidence_features_complete(episode)
    )
    return (
        _policy_identity_key(episode),
        episode.entry_at.astimezone(UTC).isoformat() if eligible else "",
        episode.episode_id if eligible else "",
    )


def _matches_policy_identity(episode: LearningEvidenceEpisode, identity: tuple[str, str]) -> bool:
    """A reused mint-season ID cannot turn a later entry into original forward proof."""
    if identity[1] != episode.episode_id:
        return False
    try:
        first_entry = datetime.fromisoformat(identity[0])
    except ValueError:
        return False
    return (
        first_entry.utcoffset() is not None
        and episode.entry_at.utcoffset() is not None
        and first_entry == episode.entry_at
    )


MANIPULATION_MINIMUM_IN_DISTRIBUTION_FRACTION = 0.90
MANIPULATION_MAXIMUM_WINNER_VETO_FRACTION = 0.35
SIZING_FEATURE_NAMES = (
    "opportunity",
    "danger",
    "execution",
    "confidence",
    "reserve_depth",
    "momentum",
    "drawdown",
    *INTEGRITY_FEATURE_NAMES,
)
SIZING_MULTIPLIERS = (0.5, 1.0, 1.5, 2.0)
CoachOperator = Literal["<=", ">="]
COACH_ENTRY_RULES: tuple[tuple[str, CoachOperator, float], ...] = (
    ("momentum", "<=", -0.05),
    ("momentum", "<=", 0.00),
    ("buy_ratio", "<=", 0.50),
    ("buy_ratio", "<=", 0.55),
    ("drawdown", ">=", 0.18),
    ("drawdown", ">=", 0.30),
    ("execution", "<=", 0.85),
    ("confidence", "<=", 0.72),
)
COACH_MANIPULATION_RULES: tuple[tuple[str, CoachOperator, float], ...] = (
    ("concentration", ">=", 0.35),
    ("concentration", ">=", 0.50),
    ("danger", ">=", 0.20),
    ("danger", ">=", 0.30),
    ("single_trade_wallet_ratio", ">=", 0.90),
    ("round_trip_wallet_ratio", ">=", 0.35),
    ("round_trip_volume_ratio", ">=", 0.50),
    ("net_quote_flow_ratio", "<=", 0.20),
    ("side_alternation_ratio", ">=", 0.75),
    ("quantized_amount_repeat_ratio", ">=", 0.40),
    ("slot_concentration_hhi", ">=", 0.30),
    ("price_direction_consistency", ">=", 0.90),
    ("microtrade_count_ratio", ">=", 0.75),
    ("microtrade_count_ratio", ">=", 0.90),
    ("meaningful_volume_ratio", "<=", 0.35),
    ("meaningful_wallet_ratio", "<=", 0.35),
    ("median_trade_quote_sol", "<=", 0.005),
    ("price_path_efficiency", "<=", 0.15),
    ("rapid_price_reversal_ratio", ">=", 0.60),
    ("trade_density_5m", ">=", 0.70),
)
COACH_MANIPULATION_COMBINATIONS: tuple[
    tuple[tuple[str, CoachOperator, float], tuple[str, CoachOperator, float]], ...
] = (
    (
        ("round_trip_volume_ratio", ">=", 0.50),
        ("net_quote_flow_ratio", "<=", 0.20),
    ),
    (
        ("side_alternation_ratio", ">=", 0.75),
        ("quantized_amount_repeat_ratio", ">=", 0.40),
    ),
    (
        ("single_trade_wallet_ratio", ">=", 0.90),
        ("slot_concentration_hhi", ">=", 0.30),
    ),
    (
        ("price_direction_consistency", ">=", 0.90),
        ("net_quote_flow_ratio", "<=", 0.20),
    ),
    (
        ("microtrade_count_ratio", ">=", 0.75),
        ("meaningful_volume_ratio", "<=", 0.35),
    ),
    (
        ("meaningful_wallet_ratio", "<=", 0.35),
        ("median_trade_quote_sol", "<=", 0.005),
    ),
    (
        ("price_path_efficiency", "<=", 0.15),
        ("rapid_price_reversal_ratio", ">=", 0.60),
    ),
)
SIZING_MINIMUM_POLICY_CHANGES = 5
SIZING_MAXIMUM_HARM_FRACTION = 0.35
FEATURE_NAMES = (
    "opportunity",
    "danger",
    "execution",
    "confidence",
    "buy_ratio",
    "wallet_breadth",
    "concentration",
    "repetition",
    "coordination",
    "curve_progress",
    "momentum",
    "drawdown",
    "reserve_depth",
    *INTEGRITY_FEATURE_NAMES,
)
FEATURE_LABELS = {
    "opportunity": "baseline opportunity",
    "danger": "measured danger",
    "execution": "execution quality",
    "confidence": "evidence confidence",
    "buy_ratio": "buy/sell balance",
    "wallet_breadth": "wallet participation",
    "concentration": "wallet concentration",
    "repetition": "repeated trade sizing",
    "coordination": "same-slot coordination",
    "curve_progress": "bonding-curve progress",
    "momentum": "short-term momentum",
    "drawdown": "recent token drawdown",
    "reserve_depth": "on-chain reserve depth",
    "single_trade_wallet_ratio": "one-trade wallet share",
    "round_trip_wallet_ratio": "wallet round trips",
    "round_trip_volume_ratio": "round-trip wallet volume",
    "net_quote_flow_ratio": "net flow versus gross volume",
    "side_alternation_ratio": "buy/sell alternation",
    "quantized_amount_repeat_ratio": "clustered trade sizing",
    "slot_concentration_hhi": "slot concentration",
    "price_direction_consistency": "one-way price path",
    "microtrade_count_ratio": "dust-sized trade share",
    "meaningful_volume_ratio": "economically meaningful volume share",
    "meaningful_wallet_ratio": "economically meaningful wallet share",
    "median_trade_quote_sol": "median trade size",
    "price_path_efficiency": "price-path efficiency",
    "rapid_price_reversal_ratio": "rapid price reversals",
    "trade_density_5m": "five-minute trade density",
}
STRUCTURAL_FLAGS = {
    "missing_curve_reserves",
    "stale_market_data",
    "curve_complete_route_unconfirmed",
    "unsupported_quote_mint_v1",
    "unsupported_token_program",
    "mint_safety_unverified",
    "mint_account_failed_safety_checks",
}


def _checkpoint_route_missing_reason(
    state: TokenState,
    now: datetime,
    *,
    stale_after_seconds: int,
    require_timestamp: bool,
) -> str | None:
    """Return a stable diagnostic when a cached state cannot support an executable exit quote."""

    if state.swap_blocked(Side.SELL):
        return "pool_sells_disabled"
    if state.reserve_blocker:
        return state.reserve_blocker
    if state.virtual_token_reserves <= 0 or state.virtual_quote_reserves <= 0:
        return "route_reserves_unavailable"
    if state.complete and state.venue == "pump_curve":
        return "migration_route_unconfirmed"
    if state.venue == "pump_swap" and not state.route_verified:
        return "pumpswap_route_unverified"
    if state.quote_mint not in {WRAPPED_SOL_MINT, NATIVE_SOL_MINT}:
        return "unsupported_quote_route"
    observed_at = state.last_reserve_at or state.last_event_at
    if observed_at is None:
        return "reserve_timestamp_unavailable" if require_timestamp else None
    if observed_at > now:
        return "future_route_timestamp"
    if (now - observed_at).total_seconds() > stale_after_seconds:
        return "stale_cached_route"
    return None


def _expired_checkpoint_reason(
    state: TokenState | None,
    now: datetime,
    *,
    stale_after_seconds: int,
    requires_pool: bool = False,
) -> str:
    if state is None:
        return "tracked_route_state_unavailable"
    if requires_pool and state.venue != "pump_swap":
        return "migration_route_unconfirmed"
    return (
        _checkpoint_route_missing_reason(
            state,
            now,
            stale_after_seconds=stale_after_seconds,
            require_timestamp=True,
        )
        or "checkpoint_window_elapsed"
    )


def _failed_quote_checkpoint(
    state: TokenState,
    now: datetime,
    horizon: int,
    error: ValueError,
    *,
    missing_reason: str = "executable_exit_quote_unavailable",
) -> LearningCheckpoint:
    """Keep bounded failure evidence without claiming a price or changing qualification."""
    observed = state.last_reserve_at or state.last_event_at
    return LearningCheckpoint(
        horizon_seconds=horizon,
        observed_at=now,
        missing_reason=missing_reason,
        route_source=state.reserve_source or state.venue,
        route_event_id=state.last_reserve_event_id or state.last_event_id,
        reserve_observed_at=observed,
        reserve_age_seconds=max(0.0, (now - observed).total_seconds()) if observed else None,
        route_snapshot={
            **(state.reserve_audit or {}),
            "quote_failure_reason": str(error)[:160],
            "virtual_token_reserves": state.virtual_token_reserves,
            "virtual_quote_reserves": state.virtual_quote_reserves,
            "real_quote_reserves": state.real_quote_reserves,
            "fee_bps": state.fee_bps,
        },
    )


@dataclass(slots=True)
class _PolicyInterval:
    """One readiness pass. Count new clocks and additional ties at a saved boundary."""

    needed: int
    cutoff: datetime | None = None
    tied: int = 0

    def observe(self, at: datetime) -> bool:
        if self.cutoff is None:
            self.needed -= 1
        elif at.tzinfo is None or at < self.cutoff:
            return False
        elif at == self.cutoff:
            self.tied += 1
        else:
            self.needed -= 1
        return self.needed <= max(0, self.tied)


_Trajectory = LearningObservation | LearningEvidenceEpisode


@dataclass(slots=True)
class _OutcomeBatch:
    changed: int = 0
    completed: bool = False
    cohorts: set[tuple[RiskMode, str | None]] = field(default_factory=set)
    failure: Exception | None = None


class LearningEngine:
    """Local, versioned challenger trained only on forward live-paper outcomes."""

    monitor: Investigation | None = None
    fit_result: str = "unknown"
    _discovery_due: bool = True

    def __init__(
        self,
        database: Database,
        settings: Settings,
        configuration_fingerprint: Callable[[], str | None] | None = None,
        baseline_version: Callable[[], str] | None = None,
    ) -> None:
        self.database = database
        self._status_policy_cache = threading.local()
        self.settings = settings
        self.coverage_policy_error: str | None = None
        try:
            saved_coverage = database.get_setting(coverage_policy.SETTING_KEY, None)
            if saved_coverage is not None and (
                not isinstance(saved_coverage, dict)
                or set(saved_coverage) != coverage_policy.POLICY_KEYS
            ):
                raise ValueError("invalid saved coverage setting")
            self.coverage_policy = coverage_policy.read_policy(saved_coverage or {})
        except (ValueError, TypeError, OverflowError):
            self.coverage_policy = coverage_policy.CoveragePolicy()
            self.coverage_policy_error = (
                "Saved coverage setting is invalid; save a requirement to repair it."
            )
        self.configuration_fingerprint = configuration_fingerprint or (lambda: None)
        # A locked predecessor season must finish on its own strategy generation after an
        # upgrade. Keeping the active Baseline callback beside the configuration fingerprint lets
        # its Challenger cohort continue honestly until the next season adopts the new policy.
        self.baseline_version = baseline_version or (lambda: BASELINE_VERSION)
        # Training is requested by the event path and executed by the orchestrator's quiet-time
        # worker. The tiny lock protects only this coalescing queue and never wraps fitting or
        # market processing.
        self._training_request_lock = threading.Lock()
        self._training_requests: dict[tuple[RiskMode, str | None], datetime] = {}
        self._checkpoint_served: dict[str, dict[str, int]] = {"cache": {}, "rpc": {}}
        self.collection_diagnostics = CollectionDiagnostics()
        # At most one private draft per affected pending row. No price lookup on retry.
        self._unsaved: dict[str, _Trajectory] = {}
        self._checkpoint_turn: dict[str, int] = {"cache": 0, "rpc": 0}
        self._training_active: tuple[RiskMode, str | None] | None = None
        self._training_last_started_at: datetime | None = None
        self._training_last_completed_at: datetime | None = None
        self._training_last_duration_seconds: float | None = None
        self._training_last_error: str | None = None
        self._training_runs = 0
        self._training_skipped = 0
        self._training_published_models = 0
        self._training_last_phases: dict[str, float] = {}
        self._training_last_fit: dict[str, Any] | None = None
        self._training_output: TrainingOutput | None = None
        self._coverage_quote_failures: dict[str, str] | None = None
        self._training_discarded = 0
        try:
            self.current_risk_mode = RiskMode(
                database.get_setting("risk_mode", RiskMode.BALANCED.value)
            )
        except ValueError:
            self.current_risk_mode = RiskMode.BALANCED
        self.observations = {item.mint: item for item in database.list_learning_observations()}
        self.evidence_episodes = {
            item.episode_id: item for item in database.list_learning_evidence_episodes()
        }
        self._evidence_episode_ids_by_mint: dict[str, list[str]] = {}
        for episode in self.evidence_episodes.values():
            self._evidence_episode_ids_by_mint.setdefault(episode.mint, []).append(
                episode.episode_id
            )
        database.remember_policy_identities(
            [
                identity
                for item in self.evidence_episodes.values()
                if (identity := _policy_identity(item)) is not None
            ]
        )
        self._policy_identities = database.policy_identities(
            {_policy_identity_key(item) for item in self.observations.values()}
            | {_policy_identity_key(item) for item in self.evidence_episodes.values()}
        )
        self.models = database.list_learning_models()
        self.skill_artifacts = {
            artifact.version: artifact for artifact in database.list_challenger_artifacts()
        }
        self._nonlinear_model_cache: dict[str, Any | None] = {}
        self.skill_states = {
            (state.cohort_key, state.skill): state
            for state in database.list_challenger_skill_states()
        }
        for state in self.skill_states.values():
            if (
                state.skill == ChallengerSkill.EXIT
                and state.champion_version
                and state.last_tournament.get("result") == "promoted"
                and state.last_tournament.get("proof_version") != TOURNAMENT_PROOF_VERSION
                and (
                    state.suspended_version != state.champion_version
                    or state.suspension_reason != "exit_comparison_proof_requires_requalification"
                )
            ):
                if state.suspended_version != state.champion_version or state.suspended_at is None:
                    state.suspended_at = datetime.now(UTC)
                state.suspended_version = state.champion_version
                state.suspension_reason = "exit_comparison_proof_requires_requalification"
                database.save_challenger_skill_state(state)
        # Timing validation is read on every active market event. Recompute it only when
        # a checkpoint/prune changes the chronological evidence, keeping long runs cheap.
        self._timing_revision = 0
        self._timing_cache: dict[RiskMode, tuple[int, dict[str, Any]]] = {}
        self.disabled_model_versions = set(database.get_setting("disabled_learning_models", []))
        self.reactivation_after_outcomes = int(
            database.get_setting("learning_reactivation_after_outcomes", 0)
        )
        saved_suspension = database.get_setting("learning_last_suspension", None)
        self.last_suspension = saved_suspension if isinstance(saved_suspension, dict) else None
        current_usable = len(self._training_rows())
        self.outcomes_seen = max(
            current_usable,
            int(database.get_setting("learning_outcomes_seen", current_usable)),
        )
        database.set_setting("learning_outcomes_seen", self.outcomes_seen)
        stored_context_counts = database.get_setting("learning_context_outcomes_seen", {})
        self.context_outcome_counts = (
            {
                str(key): max(0, int(value))
                for key, value in stored_context_counts.items()
                if isinstance(key, str) and isinstance(value, int | float)
            }
            if isinstance(stored_context_counts, dict)
            else {}
        )
        retained_context_counts: dict[str, int] = {}
        primary_key = str(PRIMARY_HORIZON_SECONDS)
        for observation in self.observations.values():
            checkpoint = observation.checkpoints.get(primary_key)
            if checkpoint is None or checkpoint.net_return is None:
                continue
            context_key = _coach_outcome_context_key(
                observation.risk_mode,
                observation.configuration_fingerprint,
                observation.baseline_version,
                observation.feature_schema_version,
                observation.active_skill_versions,
            )
            retained_context_counts[context_key] = retained_context_counts.get(context_key, 0) + 1
        for context_key, count in retained_context_counts.items():
            self.context_outcome_counts[context_key] = max(
                count,
                self.context_outcome_counts.get(context_key, 0),
            )
        database.set_setting("learning_context_outcomes_seen", self.context_outcome_counts)
        try:
            self.mode = LearningMode(
                database.get_setting("learning_mode", LearningMode.SHADOW.value)
            )
        except ValueError:
            self.mode = LearningMode.SHADOW
            database.set_setting("learning_mode", self.mode.value)
        self.consent_granted = (
            database.get_setting("challenger_consent_granted", self.mode == LearningMode.ACTIVE)
            is True
        )
        # New permission is explicit; an older consent or a saved crown never enables it.
        self.auto_participation = (
            database.get_setting("challenger_auto_participation", False) is True
        )
        self._participation_checks: dict[str, dict[str, Any]] = {}
        saved_active_skills = database.get_setting("active_challenger_skills", {})
        self.active_skill_versions = (
            {
                str(skill): str(version)
                for skill, version in saved_active_skills.items()
                if isinstance(skill, str) and isinstance(version, str)
            }
            if isinstance(saved_active_skills, dict)
            else {}
        )
        self._pending_authority_states: dict[tuple[str, ChallengerSkill], ChallengerSkillState] = {}
        self._restore_active_skill_versions()
        current_cohort_key = _challenger_cohort_key(
            self.current_risk_mode,
            self.configuration_fingerprint(),
            self.baseline_version(),
            FEATURE_SCHEMA_VERSION,
        )
        for (cohort_key, _skill), state in self.skill_states.items():
            if cohort_key != current_cohort_key:
                continue
            original = state.model_dump(mode="json")
            state.pending_versions = [
                version
                for version in state.pending_versions
                if version in self.skill_artifacts
                and version not in state.rejected_versions
                and version not in {state.testing_version, state.champion_version}
            ][-MAX_PENDING_CHALLENGERS:]
            self._start_next_skill_tournament(state)
            if state.model_dump(mode="json") != original:
                state.updated_at = datetime.now(UTC)
                self.database.save_challenger_skill_state(state)
        active_version = str(database.get_setting("active_learning_model", ""))
        self.active_model = next(
            (
                model
                for model in self.models
                if model.version == active_version
                and self._model_is_eligible(model, require_newer_than_suspension=False)
            ),
            None,
        )
        if self.mode != LearningMode.ACTIVE or not self.consent_granted:
            self.active_model = None
        if self.auto_participation and self.active_model is not None:
            self.active_model = None
            database.set_setting("active_learning_model", "")
        if (
            self.mode == LearningMode.ACTIVE
            and self.active_model is None
            and not self.active_skill_versions
        ):
            self.mode = LearningMode.SHADOW
            database.set_setting("learning_mode", self.mode.value)
            database.set_setting("active_learning_model", "")

    @property
    def pending_mints(self) -> set[str]:
        discovery = {
            mint
            for mint, observation in self.observations.items()
            if observation.status == LearningObservationStatus.PENDING
        }
        policy = {
            episode.mint
            for episode in self.evidence_episodes.values()
            if episode.lane == LearningEvidenceLane.POLICY
            and episode.status == LearningEvidenceStatus.PENDING
        }
        return discovery | policy

    def has_pending_mint(self, mint: str) -> bool:
        """Check one live outcome without rebuilding the complete pending-mint set."""

        observation = self.observations.get(mint)
        return bool(
            observation is not None and observation.status == LearningObservationStatus.PENDING
        ) or any(
            self.evidence_episodes[episode_id].lane == LearningEvidenceLane.POLICY
            and self.evidence_episodes[episode_id].status == LearningEvidenceStatus.PENDING
            for episode_id in self._evidence_episode_ids_by_mint.get(mint, ())
        )

    def has_due_market_work(self, mint: str, now: datetime) -> bool:
        """Check one mint under the owner's lock before dispatching checkpoint work.

        Keep the Discovery and Policy clocks separate. Overdue work still runs to record
        unavailable outcomes; a pending record with every checkpoint still needs closure.
        This does not change event admission, route validation or checkpoint deadlines.
        """

        def due(entered: datetime, checkpoints: dict[str, LearningCheckpoint]) -> bool:
            age = max(0.0, (now - entered).total_seconds())
            return len(checkpoints) == len(LEARNING_HORIZONS_SECONDS) or any(
                str(horizon) not in checkpoints and age >= horizon
                for horizon in LEARNING_HORIZONS_SECONDS
            )

        observation = self.observations.get(mint)
        if (
            observation is not None
            and observation.status == LearningObservationStatus.PENDING
            and due(observation.created_at, observation.checkpoints)
        ):
            return True
        for episode_id in self._evidence_episode_ids_by_mint.get(mint, ()):
            episode = self.evidence_episodes[episode_id]
            if (
                episode.lane == LearningEvidenceLane.POLICY
                and episode.status == LearningEvidenceStatus.PENDING
                and due(episode.entry_at, episode.checkpoints)
            ):
                return True
        return False

    def remember_committed_evidence(self, episode: LearningEvidenceEpisode) -> None:
        """Refresh the live read model after the broker commits execution evidence."""

        existing = self.evidence_episodes.get(episode.episode_id)
        if existing is not None and (
            existing.lane != episode.lane or existing.mint != episode.mint
        ):
            raise ValueError("committed evidence identity changed")
        self._invalidate_policy_selection()
        self.evidence_episodes[episode.episode_id] = episode.model_copy(deep=True)
        mint_ids = self._evidence_episode_ids_by_mint.setdefault(episode.mint, [])
        if episode.episode_id not in mint_ids:
            mint_ids.append(episode.episode_id)

    def pending_event_priority(self, mint: str, observed_at: datetime) -> int | None:
        """Classify saved outcome traffic without making its whole lifetime critical.

        Long-dated policy/discovery traffic remains retained and ahead of new candidates, but
        only the short exact-horizon window receives queue backpressure. Held positions and
        pending orders are independently critical in the broker.
        """

        entries: list[tuple[datetime, set[str]]] = []
        observation = self.observations.get(mint)
        if observation is not None and observation.status == LearningObservationStatus.PENDING:
            entries.append((observation.created_at, set(observation.checkpoints)))
        for episode_id in self._evidence_episode_ids_by_mint.get(mint, ()):
            episode = self.evidence_episodes[episode_id]
            if (
                episode.lane == LearningEvidenceLane.POLICY
                and episode.status == LearningEvidenceStatus.PENDING
            ):
                entries.append((episode.entry_at, set(episode.checkpoints)))
        if not entries:
            return None
        for entered_at, completed in entries:
            age = max(0.0, (observed_at - entered_at).total_seconds())
            if any(
                str(horizon) not in completed
                and horizon - LEARNING_EVENT_CRITICAL_LEAD_SECONDS
                <= age
                <= horizon + CHECKPOINT_GRACE_SECONDS
                for horizon in LEARNING_HORIZONS_SECONDS
            ):
                return 0
        return 1

    @timed_work("govern_retrain")
    def request_retraining(
        self,
        *,
        target_mode: RiskMode,
        target_configuration: str | None,
    ) -> None:
        """Coalesce repeated outcome completions into one bounded background job."""

        key = (target_mode, target_configuration)
        with self._training_request_lock:
            self._training_requests.setdefault(key, datetime.now(UTC))

    def request_current_training(self) -> None:
        """Reconsider retained evidence after restart without blocking startup."""

        self.request_retraining(
            target_mode=self.current_risk_mode,
            target_configuration=self.configuration_fingerprint(),
        )

    def has_pending_training(self) -> bool:
        with self._training_request_lock:
            return bool(self._training_requests)

    def coverage_settings_status(self) -> dict[str, Any]:
        return {
            "percent": self.coverage_policy.percent,
            "revision": self.coverage_policy.revision,
            "effective_at": (
                self.coverage_policy.effective_at.isoformat()
                if self.coverage_policy.effective_at
                else None
            ),
            "options": list(coverage_policy.PERCENTAGES),
            "error": self.coverage_policy_error,
            "coach_percent": 70,
        }

    def _coverage_minimum(
        self,
        artifact: ChallengerSkillArtifact | LearningModel | None = None,
    ) -> float:
        # Lower settings apply prospectively. Existing artifacts keep their stricter contract.
        return max(
            self.coverage_policy.fraction,
            coverage_policy.artifact_minimum(artifact) if artifact is not None else 0,
        )

    def _skill_eligible(self, artifact: ChallengerSkillArtifact) -> bool:
        return bool(
            self.coverage_policy_error is None
            and artifact.version not in self.disabled_model_versions
            and _skill_qualified(artifact)
            and coverage_policy.meets_current(artifact, self.coverage_policy.fraction)
        )

    def _matches_skill_context(self, artifact: ChallengerSkillArtifact) -> bool:
        """A current state key cannot vouch for a mismatched historical artifact."""
        return (
            artifact.risk_mode == self.current_risk_mode
            and artifact.configuration_fingerprint == self.configuration_fingerprint()
            and artifact.baseline_version == self.baseline_version()
            and artifact.feature_schema_version == FEATURE_SCHEMA_VERSION
        )

    def _support_coverage_minimum(
        self, artifact: ChallengerSkillArtifact, state: ChallengerSkillState | None
    ) -> float:
        # A later setting change cannot relax the contract of an existing activation.
        proof = state.activation_proof if state is not None else {}
        return max(
            self._coverage_minimum(artifact),
            coverage_policy.saved_minimum(proof)
            if proof.get("artifact_version") == artifact.version
            else 0,
        )

    def _coverage_receipt(
        self,
        artifact: ChallengerSkillArtifact,
        *,
        floor: float = 0,
        prospective: bool = False,
    ) -> dict[str, Any]:
        minimum = max(
            floor,
            self.coverage_policy.fraction,
            0.70
            if coverage_policy.is_coach(artifact)
            else 0
            if prospective
            else coverage_policy.artifact_minimum(artifact),
        )
        if not math.isfinite(minimum):
            return {"coverage_policy_version": "invalid"}
        return coverage_policy.CoveragePolicy(
            round(minimum * 100),
            self.coverage_policy.revision,
            datetime.now(UTC)
            if prospective and self.coverage_policy.revision
            else self.coverage_policy.effective_at,
        ).metadata()

    def _current_coverage_gates(
        self, artifact: ChallengerSkillArtifact | None, gates: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if artifact is not None and (
            self.coverage_policy_error is not None
            or self.coverage_policy.fraction > coverage_policy.artifact_minimum(artifact)
        ):
            passed = self.coverage_policy_error is None and coverage_policy.meets_current(
                artifact, self.coverage_policy.fraction
            )
            gates.append(
                {
                    "id": f"{artifact.skill.value}_current_coverage_policy",
                    "label": "Current coverage requirement",
                    "current": passed,
                    "target": True,
                    "comparison": "=",
                    "state": "passed" if passed else "not_met",
                    "unit": "boolean",
                    "detail": self.coverage_policy_error
                    or (
                        f"The current {self.coverage_policy.percent}% setting also applies to "
                        "eligibility. The saved generation's original checks remain unchanged."
                    ),
                }
            )
        return gates

    def _entry_coverage_ready(self, artifact: ChallengerSkillArtifact | LearningModel) -> bool:
        report = self.entry_outcome_availability()
        required = self._coverage_minimum(artifact)
        return bool(
            report["qualified"]
            and (
                required <= self.coverage_policy.fraction
                or report.get("availability_fraction", 0) >= required
            )
        )

    def set_coverage_policy(self, percent: int, expected_revision: int) -> None:
        """Commit settings and any authority revocations together at the event boundary."""
        if type(percent) is not int or percent not in coverage_policy.PERCENTAGES:
            raise ValueError("coverage must be 70, 65, 60 or 55 percent")
        if type(expected_revision) is not int or expected_revision != self.coverage_policy.revision:
            raise ValueError("coverage settings changed; refresh before saving")
        if percent == self.coverage_policy.percent and self.coverage_policy_error is None:
            return
        self._persist_revoked_authority()
        now = datetime.now(UTC)
        policy = coverage_policy.CoveragePolicy(percent, expected_revision + 1, now)
        staged = copy.copy(self)
        staged.coverage_policy = policy
        staged.coverage_policy_error = None
        staged.skill_states = {
            key: state.model_copy(deep=True) for key, state in self.skill_states.items()
        }
        versions = dict(self.active_skill_versions)
        changed: dict[tuple[str, ChallengerSkill], ChallengerSkillState] = {}
        order = (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        )
        # A stricter policy closes a less strict attempt; never reset it for another try.
        for key, state in staged.skill_states.items():
            if state.testing_version and policy.fraction > coverage_policy.saved_minimum(
                state.last_tournament
            ):
                state.rejected_versions = [
                    *state.rejected_versions,
                    state.testing_version,
                ][-MAX_MODEL_VERSIONS:]
                state.last_tournament = {
                    **state.last_tournament,
                    "result": "coverage_policy_changed",
                }
                state.testing_version = None
                changed[key] = state
            recovery = state.activation_proof.get("recovery")
            if (
                isinstance(recovery, dict)
                and recovery.get("status") in {"collecting", "passed"}
                and policy.fraction > coverage_policy.saved_minimum(recovery)
            ):
                recovery["status"] = "policy_changed"
                recovery["ready"] = False
                changed[key] = state
        for skill in order:
            version = versions.get(skill.value)
            if version is None:
                continue
            artifact = self.skill_artifacts.get(version)
            # Lowering cannot relabel an existing Champion's health or revive a suspension.
            if (
                artifact is not None
                and staged._skill_eligible(artifact)
                and (
                    policy.fraction <= self._coverage_minimum(artifact)
                    or staged._skill_health(skill, version)["state"]
                    not in {"unverifiable", "degraded", "suspended"}
                )
            ):
                continue
            for affected in order[order.index(skill) :]:
                removed = versions.pop(affected.value, None)
                affected_state = staged._current_skill_state(affected)
                if removed is None or affected_state is None:
                    continue
                affected_state.active_version = None
                affected_state.active_dependencies = {}
                if affected == skill:
                    affected_state.suspended_version = removed
                    affected_state.suspended_at = now
                    affected_state.suspension_reason = "coverage_policy_changed"
                changed[(affected_state.cohort_key, affected_state.skill)] = affected_state
            break
        legacy_revoked = bool(
            self.active_model is not None
            and (
                not staged._model_is_eligible(
                    self.active_model, require_newer_than_suspension=False
                )
                or (
                    policy.fraction > self._coverage_minimum(self.active_model)
                    and staged.active_model_health()["state"] in {"degraded", "unverifiable"}
                )
            )
        )
        disabled = set(self.disabled_model_versions)
        if legacy_revoked and self.active_model is not None:
            disabled.add(self.active_model.version)
        mode = self.mode
        if (
            mode == LearningMode.ACTIVE
            and not versions
            and (self.active_model is None or legacy_revoked)
        ):
            mode = LearningMode.SHADOW
        settings_update: dict[str, Any] = {coverage_policy.SETTING_KEY: policy.record()}
        if legacy_revoked:
            settings_update["disabled_learning_models"] = sorted(disabled)
        for state in changed.values():
            state.updated_at = now
        self.database.save_challenger_authority(
            list(changed.values()),
            versions,
            mode=mode.value,
            clear_legacy_model=legacy_revoked,
            coverage_settings=settings_update,
        )
        # No memory or dashboard state changes until the transaction succeeds.
        self.coverage_policy = policy
        self.coverage_policy_error = None
        self.skill_states.update(changed)
        self.active_skill_versions = versions
        self.disabled_model_versions = disabled
        self.mode = mode
        if legacy_revoked:
            self.active_model = None
        self._invalidate_timing_validation()
        self.request_current_training()

    def _training_authority_context(self) -> tuple[Any, ...]:
        return (
            self.current_risk_mode,
            self.configuration_fingerprint(),
            self.baseline_version(),
            self.coverage_policy,
            self.coverage_policy_error,
            self.mode,
            self.consent_granted,
            self.auto_participation,
            tuple(sorted(self.active_skill_versions.items())),
            tuple(
                sorted(
                    (
                        state.cohort_key,
                        state.skill.value,
                        state.champion_version,
                        state.testing_version,
                        state.active_version,
                        state.suspended_version,
                    )
                    for state in self.skill_states.values()
                )
            ),
        )

    def _policy_interval(
        self,
        skill: ChallengerSkill,
        mode: RiskMode,
        configuration: str | None,
    ) -> _PolicyInterval:
        sizing = skill == ChallengerSkill.SIZING
        baseline = self.baseline_version()
        prior = max(
            (
                a
                for a in self.skill_artifacts.values()
                if a.skill == skill
                and a.risk_mode == mode
                and a.configuration_fingerprint == configuration
                and a.baseline_version == baseline
                and a.feature_schema_version == FEATURE_SCHEMA_VERSION
                and a.schema_version == CHALLENGER_SKILL_SCHEMA_VERSION
                and a.recipe_version == (LINEAR_RECIPE_VERSION if sizing else "exit-horizon-v1")
                and not a.dependency_versions
            ),
            key=lambda a: a.created_at,
            default=None,
        )
        if prior is None:
            minimum = MINIMUM_FIT_SAMPLES if sizing else HOLD_TIMING_MINIMUM_SAMPLES
            return _PolicyInterval(minimum)
        saved = prior.metrics.get("policy_through_us")
        # Earlier artifacts predate independent scheduling.
        cutoff = (
            datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=saved)
            if isinstance(saved, int)
            else prior.created_at
        )
        tied = -int(prior.metrics.get("policy_at_cutoff") or 0)
        return _PolicyInterval(RETRAIN_SAMPLE_INTERVAL, cutoff, tied)

    def _policy_progress(
        self,
        skill: ChallengerSkill,
        rows: list[LearningEvidenceEpisode],
        mode: RiskMode,
        configuration: str | None,
        *,
        respect_interval: bool = True,
    ) -> dict[str, int] | None:
        """Gate repeated fits by newly resolved Policy clocks, including missing outcomes.

        Snapshot the latest resolution and its multiplicity. A heartbeat can mature
        many trajectories together. Using publication time would lose resolutions
        arriving while the worker was fitting. These metrics never grant authority.
        """
        sizing = skill == ChallengerSkill.SIZING
        horizon = PRIMARY_HORIZON_SECONDS if sizing else RISK_LIMITS[mode].max_hold_seconds
        keys = (
            (str(horizon),)
            if sizing
            else tuple(str(h) for h in LEARNING_HORIZONS_SECONDS if h <= horizon)
        )
        resolved = []
        for row in rows:
            if not all(key in row.checkpoints for key in keys):
                continue
            # An ambiguous earlier checkpoint can invalidate Exit's embargo
            # without changing the independent primary clock used by Sizing.
            if any(row.checkpoints[key].observed_at.utcoffset() is None for key in keys):
                self._skill_skip(skill.value, "unknown_clock")
                return None
            resolved.append(row.checkpoints[keys[-1]].observed_at)
        if len(resolved) < (MINIMUM_FIT_SAMPLES if sizing else HOLD_TIMING_MINIMUM_SAMPLES):
            return None
        if respect_interval:
            interval = self._policy_interval(skill, mode, configuration)
            if not any(interval.observe(at) for at in resolved):
                return None
        through = max(resolved)
        return {
            "policy_through_us": (through - datetime(1970, 1, 1, tzinfo=UTC))
            // timedelta(microseconds=1),
            "policy_at_cutoff": resolved.count(through),
        }

    def _policy_work_due(self, mode: RiskMode, configuration: str | None) -> bool:
        if (
            not configuration
            or mode != self.current_risk_mode
            or configuration != self.configuration_fingerprint()
            or len(self.evidence_episodes) < HOLD_TIMING_MINIMUM_SAMPLES
        ):
            return False
        # Reject unchanged work before scanning features, sorting or copying the
        # retained population under the market lock. All terminal clocks form an
        # upper bound only. Recheck exact membership and every horizon below.
        primary, exit_key = str(PRIMARY_HORIZON_SECONDS), str(RISK_LIMITS[mode].max_hold_seconds)
        sizing = self._policy_interval(ChallengerSkill.SIZING, mode, configuration)
        timing = self._policy_interval(ChallengerSkill.EXIT, mode, configuration)
        enough = len(self.evidence_episodes) >= MINIMUM_TRAINING_SAMPLES
        for episode in self.evidence_episodes.values():
            checkpoints = episode.checkpoints
            if (
                enough
                and (point := checkpoints.get(primary)) is not None
                and sizing.observe(point.observed_at)
            ):
                break
            if (point := checkpoints.get(exit_key)) is not None and timing.observe(
                point.observed_at
            ):
                break
        else:
            return False
        rows = self._policy_evidence(
            mode=mode,
            configuration_fingerprint=configuration,
            baseline_version=self.baseline_version(),
        )
        return any(
            len(rows) >= minimum and self._policy_progress(skill, rows, mode, configuration)
            for skill, minimum in (
                (ChallengerSkill.SIZING, MINIMUM_TRAINING_SAMPLES),
                (ChallengerSkill.EXIT, HOLD_TIMING_MINIMUM_SAMPLES),
            )
        )

    def prepare_next_training(self, runtime_context: tuple[Any, ...] = ()) -> TrainingJob | None:
        """Snapshot under the caller's event boundary; only fitting runs concurrently."""
        preparation_started = time.monotonic()
        with self._training_request_lock:
            if self._training_active is not None or not self._training_requests:
                return None
            key = min(self._training_requests, key=self._training_requests.__getitem__)
            requested_at = self._training_requests.pop(key)
            self._training_active = key
            self._training_last_started_at = datetime.now(UTC)
            self._training_last_error = None
        try:
            latest = self._latest_model_for_context(*key)
            discovery_due = (
                latest is None or self._new_outcomes_since_model(latest) >= RETRAIN_SAMPLE_INTERVAL
            )
            if latest is None and self.skill_artifacts:
                # A Policy-only installation can have artifacts but no Discovery
                # model. Use an upper bound here. Full eligibility stays on the worker.
                discovery_due = (
                    sum(
                        1
                        for row in self.observations.values()
                        if (row.risk_mode, row.configuration_fingerprint) == key
                        and str(PRIMARY_HORIZON_SECONDS) in row.checkpoints
                        and _policy_identity_key(row) not in self._policy_identities
                    )
                    >= MINIMUM_TRAINING_SAMPLES
                )
            if not discovery_due and not self._policy_work_due(*key):
                # New requests arriving during this check stay in the queue.
                with self._training_request_lock:
                    if self.monitor is not None:
                        self.monitor.count("training.readiness_interval")
                    self._training_skipped += 1
                    self._training_active = None
                    self._training_last_completed_at = datetime.now(UTC)
                    self._training_last_duration_seconds = time.monotonic() - preparation_started
                    self._training_last_phases = {
                        "readiness_seconds": time.monotonic() - preparation_started,
                    }
                return None
            workspace = copy.copy(self)
            workspace.monitor = None
            workspace._discovery_due = discovery_due
            workspace.fit_result = "unknown"
            requested_observations = (
                [
                    item
                    for item in self.observations.values()
                    if (item.risk_mode, item.configuration_fingerprint) == key
                ]
                if discovery_due
                else []
            )
            workspace._coverage_quote_failures = freeze_quote_failures(requested_observations)
            # Serialize while the event boundary owns the inputs. Reconstructing thousands of
            # nested Pydantic objects belongs to the fitting thread, not the market lock.
            # Only the requested risk/configuration can contribute to this fit or its policy twin.
            frozen_inputs = freeze_training_inputs(
                (
                    requested_observations,
                    [
                        item
                        for item in self.evidence_episodes.values()
                        if (item.risk_mode, item.configuration_fingerprint) == key
                    ],
                    self.models,
                    list(self.skill_artifacts.values()),
                    list(self.skill_states.values()),
                ),
            )
            workspace.observations = {}
            workspace.evidence_episodes = {}
            workspace._evidence_episode_ids_by_mint = {}
            workspace._policy_identities = dict(self._policy_identities)
            workspace.models = []
            workspace.skill_artifacts = {}
            workspace.skill_states = {}
            for name in (
                "settings",
                "active_skill_versions",
                "active_model",
                "disabled_model_versions",
                "context_outcome_counts",
                "last_suspension",
                "_participation_checks",
            ):
                setattr(workspace, name, copy.deepcopy(getattr(self, name)))
            configuration = self.configuration_fingerprint()
            baseline = self.baseline_version()
            workspace.configuration_fingerprint = lambda: configuration
            workspace.baseline_version = lambda: baseline
            workspace._timing_cache = {}
            workspace._nonlinear_model_cache = {}
            workspace.database = cast(Database, TrainingReader(self.database))
            workspace._training_output = TrainingOutput()
            return TrainingJob(
                workspace,
                key,
                requested_at,
                time.monotonic(),
                self._training_authority_context(),
                runtime_context,
                frozen_inputs,
                {"prepare_seconds": time.monotonic() - preparation_started},
            )
        except Exception:
            with self._training_request_lock:
                self._training_requests.setdefault(key, requested_at)
                self._training_active = None
            raise

    @staticmethod
    def fit_training_job(job: TrainingJob) -> None:
        started = time.monotonic()
        started_cpu = time.thread_time()
        with observe_training_gc(
            job.phase_seconds, enabled=job.workspace.settings.diagnostics_enabled
        ):
            observations, episodes, models, artifacts, states = thaw_training_inputs(
                job.frozen_inputs
            )
        # The isolated objects now own the inputs. Do not retain a second serialized copy
        # throughout fitting/publication or while the trainer waits for another cohort.
        job.frozen_inputs = ()
        workspace = job.workspace
        workspace.observations = {item.mint: item for item in observations}
        workspace.evidence_episodes = {item.episode_id: item for item in episodes}
        for item in episodes:
            workspace._evidence_episode_ids_by_mint.setdefault(item.mint, set()).add(
                item.episode_id
            )
        workspace.models = models
        workspace.skill_artifacts = {item.version: item for item in artifacts}
        workspace.skill_states = {(item.cohort_key, item.skill): item for item in states}
        job.phase_seconds["reconstruct_seconds"] = time.monotonic() - started
        job.phase_seconds["reconstruct_cpu_seconds"] = time.thread_time() - started_cpu
        started = time.monotonic()
        started_cpu = time.thread_time()
        job.workspace._retrain_if_ready(target_mode=job.key[0], target_configuration=job.key[1])
        job.phase_seconds["fit_seconds"] = time.monotonic() - started
        job.phase_seconds["fit_cpu_seconds"] = time.thread_time() - started_cpu

    def training_job_stale(self, job: TrainingJob, runtime_context: tuple[Any, ...]) -> bool:
        """The same validity fence applies before and after a deferred publication."""
        # Keep the original short-circuit order. Record only the first failed fence.
        if job.authority_context != self._training_authority_context():
            job.discard_reason = "authority_changed"
        elif job.runtime_context != runtime_context:
            job.discard_reason = "runtime_changed"
        elif training_job_expired(job, time.monotonic()):
            job.discard_reason = "age_limit"
        else:
            return False
        return True

    def release_unpublished_training_job(self, job: TrainingJob) -> None:
        """Release a cancelled owner's private workspace without losing its pending request."""
        with self._training_request_lock:
            if self._training_active == job.key:
                self._training_requests.setdefault(job.key, job.requested_at)
                self._training_active = None

    def finish_training_job(
        self,
        job: TrainingJob,
        *,
        runtime_context: tuple[Any, ...] = (),
        error: Exception | None = None,
    ) -> bool:
        """Publish prepared candidates against current state, never overwrite new outcomes."""
        publication_started = time.monotonic()
        try:
            if error is not None:
                raise error
            if self.training_job_stale(job, runtime_context):
                if self.monitor is not None:
                    self.monitor.count("training.stale." + job.discard_reason)
                self._training_discarded += 1
                self.request_current_training()
                return False
            output = job.workspace._training_output
            assert output is not None
            if not output.models and not output.artifacts:
                # A changed eligibility window can still yield no fit. Do not take writer locks
                # to prune unchanged history or count a no-op as a newly trained model.
                if self.monitor is not None:
                    self.monitor.count(
                        "training.skip." + getattr(job.workspace, "fit_result", "unknown")
                    )
                self._training_skipped += 1
                self._training_runs += 1
                return True
            affected = {(cohort, artifact.skill) for artifact, cohort, _ in output.artifacts}
            publication = copy.copy(self)
            publication.models = list(self.models)
            publication.skill_artifacts = dict(self.skill_artifacts)
            publication.skill_states = dict(self.skill_states)
            for key in affected:
                if key in self.skill_states:
                    publication.skill_states[key] = self.skill_states[key].model_copy(deep=True)
            with self.database.training_publication():
                for model in output.models:
                    self.database.save_learning_model(model)
                    if not any(
                        existing.version == model.version for existing in publication.models
                    ):
                        publication.models.append(model)
                for artifact, cohort_key, payload in output.artifacts:
                    publication._register_skill_artifact(
                        artifact, cohort_key, payload=payload, defer_tournament=True
                    )
            if self.monitor is not None:
                self.monitor.count("training.committed")
                self.monitor.count("training.models", len(output.models))
                self.monitor.count("training.artifacts", len(output.artifacts))
            # Even dashboard readers see only committed candidate state. The event boundary
            # protects decisions while the successfully enrolled records become visible here.
            self.models = publication.models
            self.skill_artifacts = publication.skill_artifacts
            self.skill_states = publication.skill_states
            for key in sorted(affected, key=lambda item: (item[0], item[1].value)):
                state = self.skill_states[key]
                self._start_next_skill_tournament(state)
                self.database.save_challenger_skill_state(state)
            self._advance_entry_tournaments()
            self._prune_model_history()
            self._govern_active_model()
            self._training_runs += 1
            self._training_published_models += len(output.models)
            return True
        except Exception as exc:
            with self._training_request_lock:
                self._training_requests.setdefault(job.key, job.requested_at)
                if self.monitor is not None:
                    self.monitor.count(
                        "training.fit_error" if error is not None else "training.publication_error"
                    )
                    self.monitor.count("training.requeued")
                self._training_last_error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            with self._training_request_lock:
                self._training_active = None
                self._training_last_completed_at = datetime.now(UTC)
                self._training_last_duration_seconds = max(
                    0, time.monotonic() - job.started_monotonic
                )
                self._training_last_phases = {
                    **job.phase_seconds,
                    "publish_seconds": time.monotonic() - publication_started,
                }
                # Readiness-only checks must not erase the last actual fit/publication timing.
                self._training_last_fit = {
                    "completed_at": self._training_last_completed_at.isoformat(),
                    "duration_seconds": self._training_last_duration_seconds,
                    "phase_seconds": dict(self._training_last_phases),
                    "failed": self._training_last_error is not None,
                    "runs": self._training_runs,
                    "published_models": self._training_published_models,
                }

    def run_next_training(self) -> bool:
        """Synchronous integration helper. Live use separates snapshot, fit and publication."""
        job = self.prepare_next_training()
        if job is None:
            return False
        try:
            self.fit_training_job(job)
        except Exception as exc:
            return self.finish_training_job(job, error=exc)
        return self.finish_training_job(job)

    def training_status(self) -> dict[str, Any]:
        with self._training_request_lock:
            active = self._training_active
            return {
                "coverage_policy": self.coverage_settings_status(),
                "state": "running"
                if active is not None
                else "queued"
                if self._training_requests
                else "idle",
                "queued": len(self._training_requests),
                "active_risk_mode": active[0].value if active is not None else None,
                "last_started_at": (
                    self._training_last_started_at.isoformat()
                    if self._training_last_started_at is not None
                    else None
                ),
                "last_completed_at": (
                    self._training_last_completed_at.isoformat()
                    if self._training_last_completed_at is not None
                    else None
                ),
                "last_duration_seconds": self._training_last_duration_seconds,
                "last_error": self._training_last_error,
                "runs": self._training_runs,
                "skipped_not_due": self._training_skipped,
                "published_models": self._training_published_models,
                "last_phase_seconds": dict(self._training_last_phases),
                "last_fit": self._training_last_fit,
                "discarded_stale_jobs": self._training_discarded,
            }

    @property
    def latest_model(self) -> LearningModel | None:
        return self._latest_model_for_context(
            self.current_risk_mode,
            self.configuration_fingerprint(),
        )

    def set_risk_mode(self, mode: RiskMode) -> None:
        """Keep influence inside the exact risk cohort that earned validation."""

        risk_mode_changed = self.current_risk_mode != mode
        self.current_risk_mode = mode
        if self.mode == LearningMode.ACTIVE and (
            (self.active_model is not None and self.active_model.risk_mode != mode)
            or (risk_mode_changed and bool(self.active_skill_versions))
        ):
            self.set_mode(LearningMode.SHADOW, preserve_participation=True)

    def configuration_changed(self) -> None:
        """A new fee/provider/latency policy invalidates an active artifact's provenance."""

        self._invalidate_timing_validation()
        if self.mode == LearningMode.ACTIVE and (
            (
                self.active_model is not None
                and self.active_model.configuration_fingerprint != self.configuration_fingerprint()
            )
            or bool(self.active_skill_versions)
        ):
            self.set_mode(LearningMode.SHADOW, preserve_participation=True)

    def set_participation(self, enabled: bool) -> None:
        """Persist permission without mistaking it for evidence or a manual promotion."""
        if enabled == self.auto_participation:
            return
        self.auto_participation = enabled
        self._participation_checks = {}
        self.database.set_setting("challenger_auto_participation", enabled)
        if enabled:
            self.consent_granted = True
            self.database.set_setting("challenger_consent_granted", True)
        # Switching policy requires a fresh activation receipt for the current composition.
        self.active_model = None
        self.database.set_setting("active_learning_model", "")
        self._deactivate_all_skills()
        if self.mode != LearningMode.OFF:
            self.mode = LearningMode.SHADOW
            self.database.set_setting("learning_mode", self.mode.value)
            if enabled:
                self._govern_skill_ensemble()

    def set_mode(self, mode: LearningMode, *, preserve_participation: bool = False) -> None:
        if mode == LearningMode.ACTIVE and self.auto_participation:
            raise ValueError(
                "automatic Champion support governs activation; disable it before "
                "selecting manual Active mode"
            )
        if (
            mode == LearningMode.SHADOW
            and self.mode != LearningMode.OFF
            and not preserve_participation
            and self.auto_participation
        ):
            self.auto_participation = False
            self.database.set_setting("challenger_auto_participation", False)
        if mode == LearningMode.ACTIVE:
            skill_candidate = self._skill_activation_candidate()
            if skill_candidate is not None:
                self._activate_skill(skill_candidate, grant_consent=True)
                return
            candidate = self._activation_candidate()
            if candidate is None:
                raise ValueError(
                    "the newest challenger must pass the current forward and suspension gates "
                    "before activation"
                )
            self._activate_model(candidate)
            self.consent_granted = True
            self.database.set_setting("challenger_consent_granted", True)
        elif self.mode == LearningMode.ACTIVE:
            self.active_model = None
            self.database.set_setting("active_learning_model", "")
            self._deactivate_all_skills()
        self.mode = mode
        self.database.set_setting("learning_mode", mode.value)

    def register(
        self,
        decision: Decision,
        state: TokenState,
        *,
        live: bool,
        evaluation_actionable: bool = False,
    ) -> bool:
        """Create discovery and actionable policy evidence without conflating their identity."""
        if not live or self.mode == LearningMode.OFF:
            return False
        if decision.action not in {DecisionAction.ENTER, DecisionAction.PASS}:
            return False
        if state.reserve_blocker or STRUCTURAL_FLAGS.intersection(
            decision.feature_snapshot.hard_flags
        ):
            return False
        features = decision.feature_snapshot
        if (
            features.number("age_seconds") < 15
            or features.number("trade_count_5m") < 8
            or features.number("unique_wallets_5m") < 5
        ):
            return False
        size_sol = decision.planned_order_size_sol or RISK_LIMITS[decision.risk_mode].order_size_sol
        fee_bps = (
            state.fee_bps
            if state.reserve_fee_components is not None
            else state.fee_bps or self.settings.pump_fee_bps
        )
        try:
            entry = quote_state(
                state,
                Side.BUY,
                trade_budget(size_sol),
                fee_bps,
                self.settings.network_fee_lamports + self.settings.priority_fee_lamports,
                now=decision.created_at,
                monitor=self.monitor,
                consumer="entry",
                stale_after=self.settings.stale_market_seconds,
            )
        except ValueError:
            return False
        feature_vector = _feature_vector(decision)
        if feature_vector is None:
            # The baseline can still act, but incomplete stream evidence must not become a
            # fabricated all-zero learner row.
            return False
        size_trials = self._build_size_trials(
            state,
            base_size_sol=size_sol,
            fee_bps=fee_bps,
            risk_mode=decision.risk_mode,
            baseline_entry=entry,
            entry_time=decision.created_at,
        )
        evaluation_model = (
            self.active_model
            if self.mode == LearningMode.ACTIVE
            and self.active_model is not None
            and self.active_model.risk_mode == decision.risk_mode
            and self.active_model.configuration_fingerprint == decision.configuration_fingerprint
            else None
        )
        evaluation_in_distribution = bool(
            evaluation_model is not None and _within_model_support(evaluation_model, feature_vector)
        )
        baseline_version = decision.model_version.split("+", maxsplit=1)[0]
        trajectory_key = _evidence_trajectory_key(
            lane=LearningEvidenceLane.POLICY,
            mint=decision.mint,
            season_id=decision.season_id,
            risk_mode=decision.risk_mode,
            configuration_fingerprint=decision.configuration_fingerprint,
            baseline_version=baseline_version,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
        )
        existing_policy = next(
            (
                episode
                for episode in self.evidence_episodes.values()
                if episode.lane == LearningEvidenceLane.POLICY
                and episode.trajectory_key == trajectory_key
            ),
            None,
        )
        discovery_exists = state.mint in self.observations
        if discovery_exists and (not evaluation_actionable or existing_policy is not None):
            return False

        observation = LearningObservation(
            checkpoint_network_fee_lamports=(
                self.settings.network_fee_lamports + self.settings.priority_fee_lamports
            ),
            observation_id="learning-" + decision.decision_id,
            decision_id=decision.decision_id,
            mint=decision.mint,
            symbol=decision.symbol,
            created_at=decision.created_at,
            baseline_action=decision.action,
            risk_mode=decision.risk_mode,
            baseline_edge_index=decision.score.net_edge_index,
            baseline_composite=decision.score.composite,
            features=feature_vector,
            requires_pool=completed_curve(state, entry),
            token_units=entry.token_units,
            entry_cost_lamports=entry.wallet_sol_lamports,
            entry_price_impact_fraction=entry.price_impact_fraction,
            fee_bps=fee_bps,
            evaluation_model_version=(
                evaluation_model.version if evaluation_model is not None else None
            ),
            evaluation_prediction=(
                _predict(evaluation_model, feature_vector) if evaluation_model is not None else None
            ),
            evaluation_validation_rmse=(
                evaluation_model.validation_rmse if evaluation_model is not None else None
            ),
            baseline_actionable=bool(evaluation_actionable),
            evaluation_actionable=bool(
                evaluation_model is not None
                and evaluation_actionable
                and evaluation_in_distribution
            ),
            baseline_reasons=list(decision.reasons),
            baseline_blockers=list(decision.blockers),
            opportunity_score=decision.score.opportunity,
            danger_score=decision.score.danger,
            execution_score=decision.score.execution,
            confidence_score=decision.score.confidence,
            season_id=decision.season_id,
            season_profile_fingerprint=decision.season_profile_fingerprint,
            configuration_fingerprint=decision.configuration_fingerprint,
            baseline_version=baseline_version,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            size_trials=size_trials,
            active_skill_versions=dict(self.active_skill_versions),
        )
        self._freeze_skill_evaluations(observation)
        self._freeze_sizing_bounds(observation, decision)
        created = False
        if (
            decision.action == DecisionAction.ENTER
            and evaluation_actionable
            and existing_policy is None
        ):
            episode = LearningEvidenceEpisode(
                checkpoint_network_fee_lamports=observation.checkpoint_network_fee_lamports,
                episode_id=f"policy-{trajectory_key}",
                idempotency_key=f"policy:{trajectory_key}",
                evidence_schema_version=LEARNING_EVIDENCE_SCHEMA_VERSION,
                lane=LearningEvidenceLane.POLICY,
                trajectory_key=trajectory_key,
                mint=decision.mint,
                symbol=decision.symbol,
                created_at=decision.created_at,
                entry_at=decision.created_at,
                qualification_eligible=True,
                decision_id=decision.decision_id,
                season_id=decision.season_id,
                season_profile_fingerprint=decision.season_profile_fingerprint,
                risk_mode=decision.risk_mode,
                configuration_fingerprint=decision.configuration_fingerprint,
                baseline_version=baseline_version,
                feature_schema_version=FEATURE_SCHEMA_VERSION,
                baseline_action=decision.action,
                baseline_actionable=True,
                features=dict(feature_vector),
                active_skill_versions=dict(self.active_skill_versions),
                challenger_evaluations=dict(observation.challenger_evaluations),
                size_trials={
                    key: trial.model_copy(deep=True) for key, trial in size_trials.items()
                },
                requires_pool=completed_curve(state, entry),
                token_units=entry.token_units,
                entry_cost_lamports=entry.wallet_sol_lamports,
                entry_price_impact_fraction=entry.price_impact_fraction,
                fee_bps=fee_bps,
                venue=state.venue,
                quote_mint=state.quote_mint,
                entry_route_event_id=state.last_reserve_event_id or state.last_event_id,
                entry_reserve_observed_at=state.last_reserve_at or state.last_event_at,
            )
            identity_key = _policy_identity_key(episode)
            self._invalidate_policy_selection()
            if identity_key not in self._policy_identities:
                self._policy_identities.update(self.database.policy_identities({identity_key}))
            reserved = self._policy_identities.get(identity_key)
            if (
                reserved is not None
                and reserved[1] == episode.episode_id
                and not _matches_policy_identity(episode, reserved)
            ):
                # Preserve the later journal entry, but a pruned original owns this identity.
                episode.qualification_eligible = False
            self.database.save_learning_evidence_episode(
                episode, activity_decision=decision, activity_quote=state.quote_mint
            )
            self.evidence_episodes[episode.episode_id] = episode
            self._evidence_episode_ids_by_mint.setdefault(episode.mint, []).append(
                episode.episode_id
            )
            if (identity := _policy_identity(episode)) is not None:
                self.database.remember_policy_identities([identity])
                self._policy_identities.update(self.database.policy_identities({identity[0]}))
            self._enroll_skill_recovery(episode)
            self.collection_diagnostics.enrolled("policy", episode.episode_id)
            if self.monitor is not None:
                self.monitor.count("enrolled.policy")
            created = True
        if not discovery_exists:
            self._invalidate_policy_selection()
            key = _policy_identity_key(observation)
            if key not in self._policy_identities:
                self._policy_identities.update(self.database.policy_identities({key}))
            self.database.save_learning_observation(
                observation, activity_decision=decision, activity_quote=state.quote_mint
            )
            self.observations[state.mint] = observation
            self.collection_diagnostics.enrolled("discovery", observation.observation_id)
            if self.monitor is not None:
                self.monitor.count("enrolled.discovery")
            created = True
        return created

    def _build_size_trials(
        self,
        state: TokenState,
        *,
        base_size_sol: float,
        fee_bps: int,
        risk_mode: RiskMode,
        baseline_entry: Any,
        entry_time: datetime,
    ) -> dict[str, ChallengerSizeTrial]:
        trials: dict[str, ChallengerSizeTrial] = {}
        network_fee = self.settings.network_fee_lamports + self.settings.priority_fee_lamports
        for multiplier in SIZING_MULTIPLIERS:
            key = _size_trial_key(multiplier)
            budget = trade_budget(base_size_sol, multiplier)
            try:
                quote = (
                    baseline_entry
                    if multiplier == 1.0
                    else quote_state(
                        state,
                        Side.BUY,
                        budget,
                        fee_bps,
                        network_fee,
                        now=entry_time,
                        monitor=self.monitor,
                        consumer="size",
                        stale_after=self.settings.stale_market_seconds,
                    )
                )
                eligible = bool(
                    quote.price_impact_fraction <= RISK_LIMITS[risk_mode].max_price_impact
                )
                trials[key] = ChallengerSizeTrial(
                    multiplier=multiplier,
                    budget_lamports=budget,
                    requires_pool=completed_curve(state, quote),
                    token_units=quote.token_units,
                    entry_cost_lamports=quote.wallet_sol_lamports,
                    entry_price_impact_fraction=quote.price_impact_fraction,
                    eligible_at_entry=eligible,
                    entry_missing_reason=None if eligible else "entry_impact_above_mode_limit",
                )
            except ValueError:
                trials[key] = ChallengerSizeTrial(
                    multiplier=multiplier,
                    budget_lamports=budget,
                    entry_missing_reason="entry_quote_unavailable",
                )
        return trials

    def link_policy_order(self, decision_id: str, order_id: str) -> None:
        """Mirror the database's atomic order link in the in-memory episode cache."""

        for episode in self.evidence_episodes.values():
            if episode.lane == LearningEvidenceLane.POLICY and episode.decision_id == decision_id:
                episode.order_id = order_id
                return

    def _save_outcomes(
        self,
        item: LearningObservation | LearningEvidenceEpisode,
        horizons: list[int],
        state: TokenState | None,
    ) -> None:
        # A collection attempt is not a storage acknowledgement. Keep the
        # original exception and let the existing owner handle recovery.
        started = perf_counter_ns()
        failure = None
        try:
            if isinstance(item, LearningObservation):
                self.database.save_learning_observation(item)
            else:
                self.database.save_learning_evidence_episode(item)
        except BaseException as exc:
            failure = exc
            raise
        finally:
            if self.monitor is not None:
                self.monitor.resolved(
                    "discovery" if isinstance(item, LearningObservation) else "policy",
                    item,
                    horizons,
                    state,
                    CHECKPOINT_GRACE_SECONDS,
                    perf_counter_ns() - started,
                    failure,
                )

    def _checkpoint_network_fee(self, item: LearningObservation | LearningEvidenceEpisode) -> int:
        if item.checkpoint_network_fee_lamports is not None:
            return item.checkpoint_network_fee_lamports
        if item.configuration_fingerprint != self.configuration_fingerprint():
            raise ValueError("original checkpoint fee context unavailable")
        return self.settings.network_fee_lamports + self.settings.priority_fee_lamports

    @timed_work("checkpoint_observe")
    def observe_market(
        self,
        state: TokenState,
        now: datetime,
        *,
        live: bool,
        cached: bool = False,
    ) -> int:
        if not live:
            return 0
        if not self.has_pending_mint(state.mint):
            return 0
        batch = _OutcomeBatch()
        missing = _checkpoint_route_missing_reason(
            state,
            now,
            stale_after_seconds=self.settings.stale_market_seconds,
            require_timestamp=cached,
        )
        for episode_id in self._evidence_episode_ids_by_mint.get(state.mint, ()):
            episode = self.evidence_episodes[episode_id]
            if (
                episode.lane == LearningEvidenceLane.POLICY
                and episode.status == LearningEvidenceStatus.PENDING
            ):
                self._resolve_due(batch, episode, now, state, missing)
        observation = self.observations.get(state.mint)
        if observation is not None and observation.status == LearningObservationStatus.PENDING:
            self._resolve_due(batch, observation, now, state, missing)
        return self._finish_batch(batch)

    def _finish_batch(self, batch: _OutcomeBatch) -> int:
        if batch.changed:
            self._invalidate_timing_validation()
            self._advance_primary_outcomes(batch.cohorts, outcomes_changed=True)
            if batch.completed and not self._unsaved:
                self._prune_complete_history()
        if batch.failure is not None:
            raise batch.failure
        return batch.changed

    def _resolve_due(
        self,
        batch: _OutcomeBatch,
        row: _Trajectory,
        now: datetime,
        state: TokenState | None,
        missing: str | None,
        *,
        expire_only: bool = False,
    ) -> None:
        """Stage only checkpoint maps. Published identities stay live for cached selections."""
        if isinstance(row, LearningObservation):
            lane, identity, entered = "discovery", row.observation_id, row.created_at
        else:
            lane, identity, entered = "policy", row.episode_id, row.entry_at
        age = (now - entered).total_seconds()
        if age < LEARNING_HORIZONS_SECONDS[0]:
            return
        if row.requires_pool and state is not None and state.venue != "pump_swap":
            missing = "migration_route_unconfirmed"
        draft = self._unsaved.get(identity)
        retry = draft is not None
        for horizon in LEARNING_HORIZONS_SECONDS:
            key = str(horizon)
            if age < horizon:
                break
            if key in (draft or row).checkpoints:
                continue
            late = age > horizon + CHECKPOINT_GRACE_SECONDS
            if expire_only:
                if not late:
                    continue
            else:
                row.checkpoint_attempts[key] = row.checkpoint_attempts.get(key, 0) + 1
                if missing is not None and not late:
                    if self.monitor is not None:
                        self.monitor.attempt(lane, horizon, missing)
                    continue
            if draft is None:
                draft = row.model_copy(
                    update={
                        "checkpoints": dict(row.checkpoints),
                        "size_trials": {
                            k: t.model_copy(update={"checkpoints": dict(t.checkpoints)})
                            for k, t in row.size_trials.items()
                        },
                    }
                )
            if late or row.token_units is None or row.entry_cost_lamports is None:
                reason = "policy_entry_economics_unavailable"
                if expire_only:
                    reason = missing or _expired_checkpoint_reason(
                        state,
                        now,
                        stale_after_seconds=self.settings.stale_market_seconds,
                        requires_pool=row.requires_pool,
                    )
                elif late:
                    reason = missing or "checkpoint_window_elapsed"
                draft.checkpoints[key] = LearningCheckpoint(
                    horizon_seconds=horizon,
                    observed_at=now,
                    missing_reason=reason,
                )
                self._mark_size_trials_missing(draft, horizon, now, reason)
                continue
            assert state is not None
            try:
                quote = quote_state(
                    state,
                    Side.SELL,
                    row.token_units,
                    state.fee_bps
                    if state.reserve_fee_components is not None
                    else state.fee_bps or row.fee_bps,
                    self._checkpoint_network_fee(row),
                    now=now,
                    monitor=self.monitor,
                    consumer=lane,
                    stale_after=self.settings.stale_market_seconds,
                    requires_pool=row.requires_pool,
                )
                net_return = (
                    quote.wallet_sol_lamports - row.entry_cost_lamports
                ) / row.entry_cost_lamports
                reserve_at = state.last_reserve_at or state.last_event_at or now
                draft.checkpoints[key] = LearningCheckpoint(
                    horizon_seconds=horizon,
                    observed_at=now,
                    net_return=max(-1.0, min(10.0, net_return)),
                    exit_value_lamports=quote.wallet_sol_lamports,
                    route_snapshot=state.reserve_audit,
                    route_source=state.reserve_source or state.venue,
                    route_event_id=state.last_reserve_event_id or state.last_event_id,
                    reserve_observed_at=reserve_at,
                    reserve_age_seconds=max(0.0, (now - reserve_at).total_seconds()),
                )
            except ValueError as exc:
                draft.checkpoints[key] = _failed_quote_checkpoint(state, now, horizon, exc)
            self._observe_size_checkpoint(draft, state, horizon, now)

        if draft is None:
            return
        complete = len(draft.checkpoints) == len(LEARNING_HORIZONS_SECONDS)
        if isinstance(draft, LearningEvidenceEpisode):
            assert isinstance(row, LearningEvidenceEpisode)
            draft.order_id = row.order_id
            if complete and draft.status != LearningEvidenceStatus.COMPLETE:
                draft.status = LearningEvidenceStatus.COMPLETE
                draft.completed_at = now
                draft.completion_reason = "all_horizons_resolved"
        elif complete:
            draft.status = LearningObservationStatus.COMPLETE
        resolved = [int(k) for k in draft.checkpoints if k not in row.checkpoints]
        try:
            # Both tables upsert by the original identity, including after a lost
            # acknowledgement. Never attribute a retry to a later market sample.
            self._save_outcomes(draft, resolved, None if retry else state)
        except BaseException as error:
            self._unsaved[identity] = draft
            if not isinstance(error, Exception):
                raise
            # Let the other lane collect this same observation before propagating.
            batch.failure = batch.failure or error
            return
        self._unsaved.pop(identity, None)
        row.checkpoints = draft.checkpoints
        for name, trial in row.size_trials.items():
            trial.checkpoints = draft.size_trials[name].checkpoints
        if isinstance(row, LearningEvidenceEpisode):
            assert isinstance(draft, LearningEvidenceEpisode)
            row.completed_at, row.completion_reason = draft.completed_at, draft.completion_reason
            row.status = draft.status
        else:
            assert isinstance(draft, LearningObservation)
            row.status = draft.status

        batch.changed += len(resolved)
        batch.completed |= complete
        for horizon in resolved:
            point = row.checkpoints[str(horizon)]
            expired = (
                point.observed_at - entered
            ).total_seconds() > horizon + CHECKPOINT_GRACE_SECONDS
            self.collection_diagnostics.record(
                lane,
                horizon,
                "expired"
                if expired
                else "usable"
                if point.net_return is not None
                else "unavailable",
                trajectory_id=identity,
            )
            if horizon == PRIMARY_HORIZON_SECONDS or (
                isinstance(row, LearningEvidenceEpisode)
                and horizon == RISK_LIMITS[row.risk_mode].max_hold_seconds
            ):
                batch.cohorts.add((row.risk_mode, row.configuration_fingerprint))
                if isinstance(row, LearningObservation) and point.net_return is not None:
                    self._record_usable_outcome(row)

    @timed_work("checkpoint_govern")
    def _advance_primary_outcomes(
        self,
        cohorts: set[tuple[RiskMode, str | None]],
        *,
        outcomes_changed: bool = False,
    ) -> None:
        """Advance safety immediately and queue fitting for every newly resolved cohort."""

        if not cohorts and not outcomes_changed:
            return
        # Forward health and suspension are inexpensive safety controls and remain on the
        # outcome boundary. Only coefficient fitting/publishing moves off the event path.
        with self._policy_selection_scope(reuse=True):
            self._govern_active_model()
            self._advance_entry_tournaments()
            for target_mode, target_configuration in sorted(
                cohorts,
                key=lambda item: (item[0].value, item[1] or ""),
            ):
                self.request_retraining(
                    target_mode=target_mode,
                    target_configuration=target_configuration,
                )
            self._govern_skill_ensemble()

    def _observe_size_checkpoint(
        self,
        observation: LearningObservation | LearningEvidenceEpisode,
        state: TokenState,
        horizon: int,
        now: datetime,
    ) -> None:
        key = str(horizon)
        for trial in observation.size_trials.values():
            if key in trial.checkpoints:
                continue
            if (
                not trial.eligible_at_entry
                or trial.token_units is None
                or trial.entry_cost_lamports is None
            ):
                trial.checkpoints[key] = LearningCheckpoint(
                    horizon_seconds=horizon,
                    observed_at=now,
                    missing_reason=trial.entry_missing_reason or "size_trial_ineligible_at_entry",
                )
                continue
            try:
                exit_quote = quote_state(
                    state,
                    Side.SELL,
                    trial.token_units,
                    state.fee_bps
                    if state.reserve_fee_components is not None
                    else state.fee_bps or observation.fee_bps,
                    self._checkpoint_network_fee(observation),
                    now=now,
                    monitor=self.monitor,
                    consumer="size_exit",
                    stale_after=self.settings.stale_market_seconds,
                    requires_pool=trial.requires_pool,
                )
                net_return = (
                    exit_quote.wallet_sol_lamports - trial.entry_cost_lamports
                ) / trial.entry_cost_lamports
                trial.checkpoints[key] = LearningCheckpoint(
                    horizon_seconds=horizon,
                    observed_at=now,
                    net_return=max(-1.0, min(10.0, net_return)),
                    exit_value_lamports=exit_quote.wallet_sol_lamports,
                    route_snapshot=state.reserve_audit,
                    route_source=state.reserve_source or state.venue,
                    route_event_id=state.last_reserve_event_id or state.last_event_id,
                    reserve_observed_at=state.last_reserve_at or state.last_event_at or now,
                    reserve_age_seconds=max(
                        0.0,
                        (
                            now - (state.last_reserve_at or state.last_event_at or now)
                        ).total_seconds(),
                    ),
                )
            except ValueError as exc:
                trial.checkpoints[key] = _failed_quote_checkpoint(
                    state,
                    now,
                    horizon,
                    exc,
                    missing_reason="size_trial_exit_quote_unavailable",
                )

    @staticmethod
    def _mark_size_trials_missing(
        observation: LearningObservation | LearningEvidenceEpisode,
        horizon: int,
        now: datetime,
        reason: str,
    ) -> None:
        key = str(horizon)
        for trial in observation.size_trials.values():
            if key not in trial.checkpoints:
                trial.checkpoints[key] = LearningCheckpoint(
                    horizon_seconds=horizon,
                    observed_at=now,
                    missing_reason=reason,
                )

    @timed_work("checkpoint_select")
    def due_checkpoint_mints(
        self,
        states: dict[str, TokenState],
        now: datetime,
        *,
        limit: int,
        fresh: bool,
        excluded_mints: set[str] | None = None,
        diagnostics: CollectionDiagnostics | None = None,
        selection: dict[str, list[tuple[str, int]]] | None = None,
        measure_selection: bool = False,
        selection_guards_passed: bool = False,
    ) -> list[str]:
        """Bound acquisition fairly: three Policy turns, one Discovery turn, with rotation.

        A mint shared by several trajectories is fetched once; each original clock still applies.
        Cached work excludes stale routes before spending its budget. RPC work excludes fresh
        routes. The final 15 seconds get priority within each lane; otherwise failed attempts
        rotate behind unserved mints. Within each urgency band prefer cache evidence
        that cannot wait another heartbeat. Never extend the original clock.
        """
        lanes: dict[str, dict[str, datetime]] = {"policy": {}, "discovery": {}}
        targets = CollectionTargets()
        channel = "cache" if fresh else "rpc"
        last_turn: set[str] = set()
        reserve_cutoff = now - timedelta(
            seconds=self.settings.stale_market_seconds - HEARTBEAT_SECONDS
        )
        checkpoint_cutoff = now - timedelta(seconds=CHECKPOINT_GRACE_SECONDS - HEARTBEAT_SECONDS)
        sample = (
            {lane: [[0] * 5 for _ in LEARNING_HORIZONS_SECONDS] for lane in lanes}
            if measure_selection
            and diagnostics is not None
            and not fresh
            and diagnostics.selection_sample_due()
            else None
        )
        clock_unclassified = {lane: 0 for lane in lanes} if sample is not None else {}
        items = [
            (
                "discovery",
                item.mint,
                item.created_at,
                item.checkpoints,
                getattr(item, "observation_id", ""),
                getattr(item, "requires_pool", False),
            )
            for item in self.observations.values()
            if item.status == LearningObservationStatus.PENDING
        ] + [
            (
                "policy",
                item.mint,
                item.entry_at,
                item.checkpoints,
                getattr(item, "episode_id", ""),
                getattr(item, "requires_pool", False),
            )
            for item in self.evidence_episodes.values()
            if item.lane == LearningEvidenceLane.POLICY
            and item.status == LearningEvidenceStatus.PENDING
        ]
        for lane, mint, entered_at, checkpoints, trajectory_id, requires_pool in items:
            excluded = not fresh and excluded_mints is not None and mint in excluded_mints
            state = states.get(mint)
            is_fresh = (
                state is not None
                and not excluded
                and _checkpoint_route_missing_reason(
                    state,
                    now,
                    stale_after_seconds=self.settings.stale_market_seconds,
                    require_timestamp=True,
                )
                is None
            )
            if excluded or state is None or is_fresh != fresh:
                if sample is not None:
                    unresolved = [
                        (index, horizon)
                        for index, horizon in enumerate(LEARNING_HORIZONS_SECONDS)
                        if str(horizon) not in checkpoints
                    ]
                    if unresolved:
                        # These records were already excluded from selection. Optional
                        # telemetry must not make their clocks fail the admitted pass.
                        try:
                            elapsed = now - entered_at
                        except (TypeError, OverflowError):
                            clock_unclassified[lane] += 1
                        else:
                            for horizon_index, horizon in unresolved:
                                if elapsed < timedelta(seconds=horizon):
                                    continue
                                reason = (
                                    4
                                    if elapsed
                                    > timedelta(seconds=horizon + CHECKPOINT_GRACE_SECONDS)
                                    else 2
                                    if excluded
                                    else 3
                                    if state is None
                                    else 1
                                )
                                sample[lane][horizon_index][reason] += 1
                continue
            for horizon_index, horizon in enumerate(LEARNING_HORIZONS_SECONDS):
                due_at = entered_at + timedelta(seconds=horizon)
                if str(horizon) not in checkpoints and due_at <= now:
                    expired = now > due_at + timedelta(seconds=CHECKPOINT_GRACE_SECONDS)
                    if sample is not None:
                        sample[lane][horizon_index][4 if expired else 0] += 1
                    if expired:
                        continue
                    if diagnostics is not None:
                        diagnostics.track(lane, horizon, trajectory_id)
                        diagnostics.record(lane, horizon, channel + "_due")
                    if fresh:
                        # The entry contract can require a verified pool even when a
                        # fresh curve exists. Keep the clock and its due denominator.
                        if requires_pool and state.venue != "pump_swap":
                            if self.monitor is not None:
                                self.monitor.attempt(lane, horizon, "migration_route_unconfirmed")
                            continue
                        observed = state.last_reserve_at or state.last_event_at
                        if due_at <= checkpoint_cutoff or (observed and observed <= reserve_cutoff):
                            last_turn.add(mint)
                    lanes[lane][mint] = min(lanes[lane].get(mint, due_at), due_at)
                    if selection is not None or diagnostics is not None:
                        targets.setdefault(mint, []).append((lane, horizon))
                        targets.identities.setdefault(mint, []).append(
                            (lane, horizon, trajectory_id)
                        )
        route_sample = {lane: [0, 0, 0, 0] for lane in lanes}
        route_bands: dict[str, dict[str, int]] = {lane: {} for lane in lanes}
        selected_bands = {lane: [0, 0, 0] for lane in lanes}
        if sample is not None:
            for lane, mints in lanes.items():
                for mint, due_at in mints.items():
                    remaining = CHECKPOINT_GRACE_SECONDS - (now - due_at).total_seconds()
                    band = 0 if remaining <= 5 else 1 if remaining <= 15 else 2
                    route_sample[lane][band] += 1
                    route_bands[lane][mint] = band
        for mint, policy_due in lanes["policy"].items():
            discovery_due = lanes["discovery"].pop(mint, None)
            if discovery_due is not None:
                # One Policy-lane fetch serves both clocks; retain the earlier eligible one.
                lanes["policy"][mint] = min(policy_due, discovery_due)
        served = self._checkpoint_served[channel]
        pending = set(lanes["policy"]) | set(lanes["discovery"])
        self._checkpoint_served[channel] = served = {
            mint: value for mint, value in served.items() if mint in pending
        }
        urgent_before = now - timedelta(
            seconds=CHECKPOINT_GRACE_SECONDS - CHECKPOINT_URGENT_SECONDS
        )
        queues = {
            lane: sorted(
                mints,
                key=lambda mint: (
                    mints[mint] > urgent_before,
                    mint not in last_turn,
                    served.get(mint, -1),
                    mints[mint],
                    mint,
                ),
            )
            for lane, mints in lanes.items()
        }
        selected: list[str] = []
        while len(selected) < max(0, limit) and any(queues.values()):
            turn = self._checkpoint_turn[channel]
            preferred = "discovery" if turn % 4 == 3 else "policy"
            lane = (
                preferred
                if queues[preferred]
                else ("policy" if preferred == "discovery" else "discovery")
            )
            mint = queues[lane].pop(0)
            selected.append(mint)
            served[mint] = turn
            self._checkpoint_turn[channel] = turn + 1
        if diagnostics is not None:
            diagnostics.record_targets(targets, channel + "_selected", selected)
            if sample is not None:
                for mint in selected:
                    for lane in {lane for lane, _ in targets[mint]}:
                        route_sample[lane][3] += 1
                        selected_bands[lane][route_bands[lane][mint]] += 1
                diagnostics.selection_sample(
                    now,
                    sample,
                    route_sample,
                    [max(0, limit), len(pending), len(selected)],
                    clock_unclassified=clock_unclassified,
                    selected_bands=selected_bands,
                    guards_passed=selection_guards_passed,
                )
        if selection is not None:
            selection.update({mint: targets[mint] for mint in selected})
            if isinstance(selection, CollectionTargets):
                selection.identities.update({mint: targets.identities[mint] for mint in selected})
        return selected

    def sample_due_checkpoints(
        self,
        states: dict[str, TokenState],
        now: datetime,
        *,
        live: bool,
        max_observations: int = MAX_CLOCK_CHECKPOINTS_PER_TICK,
    ) -> int:
        if not live:
            return 0
        # A single synchronous pass owns the same market boundary and timestamp. Only
        # population selection is reusable: checkpoint objects stay live, and every
        # outcome still triggers immediate governance. Pruning/enrollment clears reuse.
        with self._policy_selection_scope(checkpoint_pass=True):
            return sum(
                self.observe_market(states[mint], now, live=True, cached=True)
                for mint in self.due_checkpoint_mints(
                    states,
                    now,
                    limit=max_observations,
                    fresh=True,
                    diagnostics=self.collection_diagnostics,
                )
            )

    @timed_work("checkpoint_expire")
    def expire_checkpoints(
        self,
        now: datetime,
        *,
        states: dict[str, TokenState] | None = None,
    ) -> int:
        batch = _OutcomeBatch()
        missing = "no_fresh_trade_near_horizon" if states is None else None
        for row in self.observations.values():
            if row.status == LearningObservationStatus.PENDING:
                self._resolve_due(
                    batch,
                    row,
                    now,
                    states.get(row.mint) if states is not None else None,
                    missing,
                    expire_only=True,
                )
                if batch.failure:
                    break
        if not batch.failure:
            for episode in self.evidence_episodes.values():
                if (
                    episode.lane == LearningEvidenceLane.POLICY
                    and episode.status == LearningEvidenceStatus.PENDING
                ):
                    self._resolve_due(
                        batch,
                        episode,
                        now,
                        states.get(episode.mint) if states is not None else None,
                        missing,
                        expire_only=True,
                    )
                    if batch.failure:
                        break
        return self._finish_batch(batch)

    def assess(
        self,
        decision: Decision,
        *,
        live: bool,
        baseline_actionable: bool = True,
    ) -> Decision:
        if live and self.mode == LearningMode.ACTIVE and self.active_skill_versions:
            return self._assess_active_skills(
                decision,
                baseline_actionable=baseline_actionable,
            )
        model = (
            self.active_model
            if self.mode == LearningMode.ACTIVE
            else self._latest_model_for_context(
                decision.risk_mode,
                decision.configuration_fingerprint,
            )
        )
        if not live or model is None or not _model_shape_valid(model):
            return decision
        features = _feature_vector(decision)
        if features is None:
            return decision
        prediction = _predict(model, features)
        conservative = max(-1.0, min(10.0, prediction - model.validation_rmse))
        in_distribution = _within_model_support(model, features)
        applied = bool(
            self.mode == LearningMode.ACTIVE
            and self.active_model is not None
            and self.active_model.qualified
            and _entry_validation_current(self.active_model)
            and model.risk_mode == decision.risk_mode
            and model.configuration_fingerprint == decision.configuration_fingerprint
            and in_distribution
            and decision.action == DecisionAction.ENTER
            and baseline_actionable
        )
        verdict = (
            "out_of_distribution"
            if not in_distribution
            else "supports_entry"
            if conservative > 0
            else "caution"
        )
        assessment = LearningAssessment(
            model_version=model.version,
            predicted_net_return=prediction,
            conservative_net_return=conservative,
            validation_rmse=model.validation_rmse,
            applied=applied,
            verdict=verdict,
        )
        updates: dict[str, Any] = {"learning_assessment": assessment}
        if applied:
            updates["model_version"] = f"{decision.model_version}+{model.version}"
            if conservative <= 0:
                updates["action"] = DecisionAction.PASS
                updates["blockers"] = [
                    *decision.blockers,
                    "learner_conservative_return_not_positive",
                ]
                updates["reasons"] = [
                    *decision.reasons,
                    "The proven learner preserved cash because its conservative outcome "
                    "was not positive",
                ]
            else:
                updates["reasons"] = [
                    *decision.reasons,
                    "The proven learner also supports this baseline entry",
                ]
        return decision.model_copy(update=updates)

    def _assess_active_skills(
        self,
        decision: Decision,
        *,
        baseline_actionable: bool,
    ) -> Decision:
        features = _feature_vector(decision)
        if features is None:
            return decision
        assessments: dict[str, dict[str, Any]] = {}
        applied_versions: list[str] = []
        reasons = list(decision.reasons)
        blockers = list(decision.blockers)
        action = decision.action
        planned_size = decision.planned_order_size_sol
        policy_origin = self._decision_policy_origin(decision)
        legacy_assessment: LearningAssessment | None = None
        for skill in (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
        ):
            version = self.active_skill_versions.get(skill.value)
            artifact = self.skill_artifacts.get(version or "")
            state = self._current_skill_state(skill)
            if (
                artifact is None
                or state is None
                or artifact.skill != skill
                or state.active_version != artifact.version
                or state.suspended_version == artifact.version
                or any(
                    self.active_skill_versions.get(dependency) != dependency_version
                    for dependency, dependency_version in state.active_dependencies.items()
                )
                or artifact.risk_mode != decision.risk_mode
                or artifact.configuration_fingerprint != decision.configuration_fingerprint
                or artifact.baseline_version != decision.model_version.split("+", maxsplit=1)[0]
                or not self._skill_eligible(artifact)
                or (
                    artifact.skill == ChallengerSkill.EXIT
                    and not _exit_artifact_available(artifact)
                )
            ):
                continue
            prediction = self._predict_artifact(artifact, features)
            supported = self._artifact_in_support(artifact, features)
            rmse = float(artifact.metrics.get("validation_rmse") or 0.0)
            conservative = prediction - rmse if prediction is not None else None
            proposed = "baseline"
            applied = False
            if skill in {ChallengerSkill.ENTRY, ChallengerSkill.MANIPULATION}:
                proposed = (
                    "support"
                    if supported and conservative is not None and conservative > 0
                    else "veto"
                )
                applied = bool(action == DecisionAction.ENTER and baseline_actionable and supported)
                if skill == ChallengerSkill.ENTRY:
                    legacy_assessment = LearningAssessment(
                        model_version=artifact.version,
                        predicted_net_return=prediction or 0.0,
                        conservative_net_return=conservative or 0.0,
                        validation_rmse=rmse,
                        applied=applied,
                        verdict=(
                            "out_of_distribution"
                            if not supported
                            else "supports_entry"
                            if proposed == "support"
                            else "caution"
                        ),
                    )
                if applied and proposed == "veto":
                    action = DecisionAction.PASS
                    blockers.append(f"challenger_{skill.value}_veto")
                    reasons.append(f"The qualified Challenger {skill.value} skill preserved cash")
                elif applied:
                    reasons.append(f"The qualified Challenger {skill.value} skill agreed")
            else:
                selected = (
                    _nearest_size_multiplier(prediction)
                    if prediction is not None and supported
                    else 1.0
                )
                if selected > 1.0 and (
                    decision.integrity_assessment is None
                    or decision.integrity_assessment.state != MarketIntegrityState.CLEAN
                ):
                    selected = 1.0
                    proposed = "baseline_integrity_guard"
                elif (
                    selected > 1.0
                    and planned_size is not None
                    and decision.sizing_assessment is not None
                    and decision.sizing_assessment.maximum_size_sol is not None
                    and planned_size * selected > decision.sizing_assessment.maximum_size_sol + 1e-9
                ):
                    selected = 1.0
                    proposed = "baseline_capacity_guard"
                else:
                    proposed = _size_trial_key(selected)
                applied = bool(
                    action == DecisionAction.ENTER
                    and baseline_actionable
                    and supported
                    and planned_size is not None
                    and selected != 1.0
                )
                if applied and planned_size is not None:
                    planned_size = trade_budget(planned_size, selected) / 1_000_000_000
                    reasons.append(f"The qualified Challenger sizing skill selected {selected:g}x")
            receipt = ChallengerEvaluationReceipt(
                artifact_version=artifact.version,
                skill=skill,
                evaluated_at=decision.created_at,
                prediction=prediction,
                conservative_value=conservative,
                in_distribution=supported,
                proposed_action=proposed,
                baseline_actionable=baseline_actionable,
                parameters={
                    "applied": applied,
                    **self._support_evidence(artifact, features, supported=supported),
                    **policy_origin,
                    **(
                        {
                            "selected_multiplier": selected,
                            "baseline_size_sol": (
                                decision.planned_order_size_sol
                                if decision.planned_order_size_sol is not None
                                else 0.0
                            ),
                        }
                        if skill == ChallengerSkill.SIZING
                        else {}
                    ),
                },
            )
            assessments[skill.value] = receipt.model_dump(mode="json")
            if applied:
                applied_versions.append(artifact.version)
        model_version = decision.model_version
        if applied_versions:
            model_version = "+".join((model_version, *applied_versions))
        return decision.model_copy(
            update={
                "action": action,
                "reasons": reasons,
                "blockers": blockers,
                "planned_order_size_sol": planned_size,
                "model_version": model_version,
                "learning_assessment": legacy_assessment,
                "challenger_assessments": assessments,
            }
        )

    def _decision_policy_origin(
        self, decision: Decision
    ) -> dict[str, float | int | bool | str | None]:
        """Link retained receipts without a history scan, new query or proof reservation.

        Missing cache entries stay unknown. The durable first identity still controls proof;
        this annotation grants no authority and never substitutes a later retry for it.
        """
        key = _policy_identity_digest(
            LEARNING_EVIDENCE_SCHEMA_VERSION,
            decision.mint,
            decision.risk_mode.value,
            decision.configuration_fingerprint,
            decision.model_version.split("+", maxsplit=1)[0],
            FEATURE_SCHEMA_VERSION,
        )
        identity = self._policy_identities.get(key)
        if identity is None or not identity[1]:
            return {"policy_origin_status": "unavailable"}
        try:
            first_at = datetime.fromisoformat(identity[0])
        except ValueError:
            return {"policy_origin_status": "invalid_clock"}
        if (
            first_at.utcoffset() is None
            or decision.created_at.utcoffset() is None
            or first_at > decision.created_at
        ):
            return {"policy_origin_status": "invalid_clock"}
        original = self.evidence_episodes.get(identity[1])
        # An episode ID can be reused after pruning; require the original clock too.
        same_decision = bool(
            original is not None
            and _matches_policy_identity(original, identity)
            and original.decision_id == decision.decision_id
        )
        relation = "same_time_unconfirmed"
        if same_decision:
            relation = "original_decision"
        elif first_at < decision.created_at:
            relation = "later_attempt"
        return {
            "policy_origin_status": "recorded",
            "policy_origin_episode_id": identity[1],
            "policy_origin_at": first_at.isoformat(),
            "policy_origin_relation": relation,
        }

    def _support_evidence(
        self,
        artifact: ChallengerSkillArtifact,
        features: dict[str, float],
        *,
        supported: bool,
    ) -> dict[str, float | int | bool | str | None]:
        """Explain the existing verdict only. No model load, new fit or authority change."""
        detail: dict[str, float | int | bool | str | None] = {"support_evidence_version": 1}
        if supported:
            return {**detail, "support_reason": "within_support"}
        if isinstance(artifact.parameters.get("coach_policy"), dict):
            return {**detail, "support_reason": "coach_support_unavailable"}
        # Reuse native validation before attributing a failure to a feature. An invalid
        # linear payload must not be presented as a merely unfamiliar market.
        if artifact.model_family != StatisticalModelFamily.XGBOOST:
            parts = _skill_artifact_parts(artifact)
            if parts is None:
                return {**detail, "support_reason": "invalid_support_parameters"}
            means, scales, _ = parts
        else:
            try:
                means = [float(value) for value in artifact.parameters["means"]]
                scales = [float(value) for value in artifact.parameters["scales"]]
            except (KeyError, TypeError, ValueError):
                return {**detail, "support_reason": "invalid_support_parameters"}
            if (
                tuple(artifact.feature_names)
                not in {FEATURE_NAMES, MANIPULATION_FEATURE_NAMES, SIZING_FEATURE_NAMES}
                or len(means) != len(artifact.feature_names)
                or len(scales) != len(artifact.feature_names)
                or any(not math.isfinite(value) for value in means)
                or any(not math.isfinite(value) or value <= 0 for value in scales)
            ):
                return {**detail, "support_reason": "invalid_support_parameters"}
        failures = 0
        for name, mean, scale in zip(artifact.feature_names, means, scales, strict=True):
            value = features.get(name, 0.0)
            z_score = (value - mean) / max(scale, 1e-6)
            if abs(z_score) <= MODEL_SUPPORT_Z_SCORE:
                continue
            failures += 1
            if failures == 1:
                detail.update(
                    {
                        "support_feature": name,
                        "support_feature_value": value if math.isfinite(value) else None,
                        "support_feature_present": name in features,
                        "support_feature_mean": mean,
                        "support_feature_scale": scale,
                        "support_feature_z": z_score if math.isfinite(z_score) else None,
                    }
                )
        reason = "support_unavailable"
        if failures:
            reason = "outside_feature_support"
        elif artifact.model_family == StatisticalModelFamily.XGBOOST:
            reason = "nonlinear_payload_unavailable"
        return {
            **detail,
            "support_reason": reason,
            "support_failed_feature_count": failures,
            "support_z_limit": MODEL_SUPPORT_Z_SCORE,
        }

    def _cache_nonlinear_model(self, version: str, model: Any | None) -> None:
        # Only decoded runtime objects are evicted. Durable artifacts and Champion receipts
        # keep their existing retention rules; a later use reloads and verifies the payload.
        self._nonlinear_model_cache.pop(version, None)
        self._nonlinear_model_cache[version] = model
        while len(self._nonlinear_model_cache) > MAX_CACHED_NONLINEAR_MODELS:
            self._nonlinear_model_cache.pop(next(iter(self._nonlinear_model_cache)))

    def _load_nonlinear_artifact(self, artifact: ChallengerSkillArtifact) -> Any | None:
        """Load a verified application-owned model, caching both success and failure."""

        if artifact.model_family != StatisticalModelFamily.XGBOOST:
            return None
        if artifact.version in self._nonlinear_model_cache:
            model = self._nonlinear_model_cache[artifact.version]
            self._cache_nonlinear_model(artifact.version, model)
            return model
        try:
            stored = self.database.load_statistical_model_artifact(artifact.version)
            if (
                stored is None
                or stored["family"] != StatisticalModelFamily.XGBOOST.value
                or stored["payload_format"] != artifact.payload_format
                or stored["payload_digest"] != artifact.payload_digest
                or not isinstance(stored["payload"], bytes)
            ):
                model = None
            else:
                model = load_xgboost(stored["payload"])
        except (TypeError, ValueError):
            model = None
        self._cache_nonlinear_model(artifact.version, model)
        return model

    def _predict_artifact(
        self,
        artifact: ChallengerSkillArtifact,
        features: dict[str, float],
    ) -> float | None:
        if artifact.model_family != StatisticalModelFamily.XGBOOST:
            return _predict_skill_artifact(artifact, features)
        model = self._load_nonlinear_artifact(artifact)
        try:
            row = [float(features[name]) for name in artifact.feature_names]
        except (KeyError, TypeError, ValueError):
            return None
        if model is None or any(not math.isfinite(value) for value in row):
            return None
        try:
            predictions = predict_xgboost(model, [row])
        except (TypeError, ValueError):
            return None
        return predictions[0] if predictions else None

    def _artifact_in_support(
        self,
        artifact: ChallengerSkillArtifact,
        features: dict[str, float],
    ) -> bool:
        return bool(
            _within_skill_artifact_support(artifact, features)
            and (
                artifact.model_family != StatisticalModelFamily.XGBOOST
                or self._load_nonlinear_artifact(artifact) is not None
            )
        )

    def status(
        self, *, demo_mode: bool, impact_context: tuple[str | None, str | None, int] | None = None
    ) -> dict[str, Any]:
        # The owner keeps observations fixed throughout this synchronous read. Reuse only
        # feature-vector validation and Policy selection within this thread/response;
        # outcomes, reservations, health and qualification are still checked by each caller.
        previous = getattr(self._status_policy_cache, "features", None)
        previous_twins = getattr(self._status_policy_cache, "twins", None)
        self._status_policy_cache.features = {}
        self._status_policy_cache.twins = {}
        try:
            with self._policy_selection_scope():
                return self._status(demo_mode=demo_mode, impact_context=impact_context)
        finally:
            self._status_policy_cache.features = previous
            self._status_policy_cache.twins = previous_twins

    def _complete_discovery_features(self, observation: LearningObservation) -> bool:
        checks: dict[int, bool] | None = getattr(self._status_policy_cache, "features", None)
        if checks is None:
            return _observation_features_complete(observation)
        key = id(observation)
        if key not in checks:
            checks[key] = _observation_features_complete(observation)
        return checks[key]

    @contextmanager
    def _policy_selection_scope(
        self, *, reuse: bool = False, checkpoint_pass: bool = False
    ) -> Iterator[None]:
        # Selection ignores checkpoint values, which may advance during a synchronous
        # cached-checkpoint pass. Every proof/health calculation reads those current
        # objects again. No selection survives this call, a yield, or membership change.
        previous = getattr(self._status_policy_cache, "rows", None)
        previous_owner = getattr(self._status_policy_cache, "checkpoint_rows", None)
        rows = previous if reuse and previous is not None and previous is previous_owner else {}
        self._status_policy_cache.rows = rows
        # A dashboard/other nested scope must never become an outcome cache owner.
        self._status_policy_cache.checkpoint_rows = (
            rows if checkpoint_pass else previous_owner if rows is previous else None
        )
        try:
            yield
        finally:
            if previous is not None and rows is not previous:
                # A separately scoped nested operation may have changed membership.
                previous.clear()
            self._status_policy_cache.rows = previous
            self._status_policy_cache.checkpoint_rows = previous_owner

    def _invalidate_policy_selection(self) -> None:
        rows = getattr(self._status_policy_cache, "rows", None)
        if rows is not None:
            rows.clear()

    def _status(
        self, *, demo_mode: bool, impact_context: tuple[str | None, str | None, int] | None = None
    ) -> dict[str, Any]:
        training_mode = self.current_risk_mode
        training_configuration = self.configuration_fingerprint()
        samples = self._training_rows(
            mode=training_mode,
            configuration_fingerprint=training_configuration,
            match_configuration=True,
        )
        timing_validation = {mode.value: self.hold_timing_validation(mode) for mode in RISK_LIMITS}
        activation_candidate = self._activation_candidate()
        skill_activation_candidate = self._skill_activation_candidate()
        entry_active_version = self.active_skill_versions.get(ChallengerSkill.ENTRY.value)
        active_health = (
            self._skill_health(ChallengerSkill.ENTRY, entry_active_version)
            if entry_active_version is not None
            else self.active_model_health()
        )
        active_health = {
            "supported_count": 0,
            "vetoed_count": 0,
            "winner_vetoed_count": 0,
            "baseline_mean_return": None,
            "learner_mean_return": None,
            **active_health,
        }
        entry_availability = self.entry_outcome_availability()
        pending = sum(
            item.status == LearningObservationStatus.PENDING for item in self.observations.values()
        )
        missing = sum(
            (checkpoint := item.checkpoints.get(str(PRIMARY_HORIZON_SECONDS))) is not None
            and checkpoint.net_return is None
            for item in self.observations.values()
        )
        unavailable_reasons: dict[str, int] = {}
        for item in self.observations.values():
            checkpoint = item.checkpoints.get(str(PRIMARY_HORIZON_SECONDS))
            if checkpoint is None or checkpoint.net_return is not None:
                continue
            reason = checkpoint.missing_reason or "unspecified"
            unavailable_reasons[reason] = unavailable_reasons.get(reason, 0) + 1
        latest = self.latest_model
        if self.mode == LearningMode.OFF:
            state = "paused"
        elif self.mode == LearningMode.ACTIVE:
            state = "active"
        elif latest is None:
            state = "collecting"
        elif activation_candidate is not None or skill_activation_candidate is not None:
            state = "ready"
        else:
            state = "challenger_testing"
        next_training = (
            max(0, MINIMUM_TRAINING_SAMPLES - len(samples))
            if latest is None
            else max(0, RETRAIN_SAMPLE_INTERVAL - self._new_outcomes_since_model(latest))
        )
        qualification_gates = _entry_qualification_gates(
            latest,
            usable_outcomes=len(samples),
            current_availability=entry_availability,
            activation_available=(
                activation_candidate is not None or skill_activation_candidate is not None
            ),
        )
        skill_statuses = self.skill_statuses(demo_mode=demo_mode)
        journey_page = self.champion_journey_page(limit=8)
        journey_cohort_key = _challenger_cohort_key(
            self.current_risk_mode,
            self.configuration_fingerprint(),
            self.baseline_version(),
            FEATURE_SCHEMA_VERSION,
        )
        evidence_lanes = self.evidence_lane_status(
            training_summary=(training_mode, training_configuration, len(samples))
        )
        return {
            "mode": self.mode.value,
            "state": state,
            "demo_excluded": True,
            "collecting_from_current_source": not demo_mode,
            "live_only": True,
            "observation_count": len(self.observations),
            "usable_outcome_count": len(samples),
            "pending_count": pending,
            "unavailable_outcome_count": missing,
            "unavailable_outcome_reasons": unavailable_reasons,
            "clock_checkpoint_limit": MAX_CLOCK_CHECKPOINTS_PER_TICK,
            "minimum_training_samples": MINIMUM_TRAINING_SAMPLES,
            "retained_observation_limit": MAX_COMPLETED_OBSERVATIONS,
            "retained_model_limit": MAX_MODEL_VERSIONS,
            "model_window_observations": MODEL_WINDOW_OBSERVATIONS,
            "coverage_policy": self.coverage_settings_status(),
            "entry_outcome_availability": entry_availability,
            "outcomes_until_next_training": next_training,
            "challenger_interval_outcomes": RETRAIN_SAMPLE_INTERVAL,
            "horizons_seconds": list(LEARNING_HORIZONS_SECONDS),
            "horizon_performance": self.horizon_performance(),
            "recommended_hold_seconds": {
                mode.value: self.recommended_hold_seconds(mode) for mode in RISK_LIMITS
            },
            "hold_timing_validation": timing_validation,
            "adaptive_hold_applied": any(
                self.mode == LearningMode.ACTIVE
                and (
                    ChallengerSkill.EXIT.value in self.active_skill_versions
                    or (
                        self.active_model is not None and timing_validation[mode.value]["qualified"]
                    )
                )
                for mode in RISK_LIMITS
            ),
            "latest_model": _model_summary(latest),
            "active_model": _model_summary(self.active_model),
            "active_model_health": active_health,
            "activation_available": (
                activation_candidate is not None or skill_activation_candidate is not None
            ),
            "consent_granted": self.consent_granted,
            "auto_participation": self.auto_participation,
            "active_skill_versions": dict(self.active_skill_versions),
            "skills": skill_statuses,
            "champion_impact": (
                self.champion_impact(skill_statuses, impact_context, demo_mode=demo_mode)
                if impact_context is not None
                else None
            ),
            "nonlinear_entry": self.nonlinear_entry_status(),
            "champion_records": self.champion_records(),
            "champion_journey": journey_page["events"],
            "champion_journey_total": journey_page["total"],
            "champion_journey_next_cursor": journey_page["next_cursor"],
            "champion_journey_cohort_key": journey_cohort_key,
            "evidence_lanes": evidence_lanes,
            "baseline_scorecard": self.baseline_scorecard(),
            "evidence_contract": {
                "evidence_schema_version": LEARNING_EVIDENCE_SCHEMA_VERSION,
                "feature_schema_version": FEATURE_SCHEMA_VERSION,
                "baseline_version": self.baseline_version(),
                "collection_started_at": next(
                    (
                        episode.entry_at.isoformat()
                        for episode in self._policy_evidence(
                            mode=self.current_risk_mode,
                            configuration_fingerprint=self.configuration_fingerprint(),
                            baseline_version=self.baseline_version(),
                        )
                    ),
                    None,
                ),
            },
            "challenger_common_forward_minimum": TOURNAMENT_MINIMUM_COMMON_OUTCOMES,
            "challenger_minimum_availability": self.coverage_policy.fraction,
            "qualification_gates": qualification_gates,
            "qualification_passed": sum(gate["state"] == "passed" for gate in qualification_gates),
            "qualification_total": len(qualification_gates),
            "entry_proof": self.entry_proof_status(
                qualification_gates,
                activation_candidate=activation_candidate,
                skill_activation_candidate=skill_activation_candidate,
            ),
            "lessons": _lessons(latest),
            "guardrails": [
                "Never trains on synthetic Demo Market data",
                "Never overrides structural safety, confidence, danger, impact, or drawdown gates",
                "Can veto a baseline entry but cannot invent a new entry",
                "Entry, manipulation, sizing, and exit qualify and suspend independently",
                "One consent lets later skills join only after fresh combined forward proof",
                "Sizing stays inside Baseline impact, exposure, cash, and integrity limits",
                "Uses forward outcomes after modeled entry, exit, protocol, and network costs",
                "Missing exit liquidity lowers a horizon's utility without inventing a sale price",
                f"Entry activation requires at least {self.coverage_policy.percent}% "
                "recent executable "
                "outcome availability; older and Coach proof can require more",
                "Hold timing needs its own chronological validation before it can shorten a review",
                "Learned timing cannot postpone a review or bypass the absolute exit ceiling",
                "Outcome overlap is embargoed before every chronological validation section",
                "An active model returns to shadow if later unseen outcomes show confident harm",
                "Risk/configuration changes and unfamiliar features restore the baseline",
            ],
        }

    def evidence_lane_status(
        self, *, training_summary: tuple[RiskMode, str | None, int] | None = None
    ) -> list[dict[str, Any]]:
        """Summarize distinct evidence lanes without implying that all rows can qualify policy."""

        feature_check = (
            self._complete_discovery_features
            if getattr(self._status_policy_cache, "features", None) is not None
            else _observation_features_complete
        )
        mode = self.current_risk_mode
        configuration = self.configuration_fingerprint()
        baseline = self.baseline_version()
        # A dashboard already selected these exact Discovery training rows. Reuse only its
        # count, never Policy proof/coverage populations or a cache surviving this response.
        # Standalone callers and a changed cohort still perform their own fresh selection.
        training_count = (
            training_summary[2]
            if training_summary is not None and training_summary[:2] == (mode, configuration)
            else len(
                self._training_rows(
                    mode=mode,
                    configuration_fingerprint=configuration,
                    match_configuration=True,
                )
            )
        )
        discovery = [
            observation
            for observation in self.observations.values()
            if observation.source_mode == "solana_mainnet"
            and observation.risk_mode == self.current_risk_mode
            and observation.configuration_fingerprint == configuration
            and observation.baseline_version == baseline
            and observation.feature_schema_version == FEATURE_SCHEMA_VERSION
            and feature_check(observation)
            and not self._observation_has_policy_twin(observation)
        ]
        policy = self._policy_evidence(
            mode=self.current_risk_mode,
            configuration_fingerprint=configuration,
            baseline_version=baseline,
        )
        execution = [
            episode
            for episode in self.evidence_episodes.values()
            if episode.lane == LearningEvidenceLane.EXECUTION
            and episode.evidence_schema_version == LEARNING_EVIDENCE_SCHEMA_VERSION
            and not episode.synthetic
            and episode.source_mode == "solana_mainnet"
            and episode.risk_mode == self.current_risk_mode
            and episode.configuration_fingerprint == configuration
            and episode.baseline_version == baseline
            and episode.feature_schema_version == FEATURE_SCHEMA_VERSION
        ]
        primary_key = str(PRIMARY_HORIZON_SECONDS)
        policy_usable = sum(
            (checkpoint := episode.checkpoints.get(primary_key)) is not None
            and checkpoint.net_return is not None
            for episode in policy
        )
        policy_unavailable = sum(
            (checkpoint := episode.checkpoints.get(primary_key)) is not None
            and checkpoint.net_return is None
            for episode in policy
        )
        execution_usable = sum(
            episode.status == LearningEvidenceStatus.COMPLETE
            and episode.realized_return_fraction is not None
            for episode in execution
        )
        execution_unavailable = sum(
            episode.status == LearningEvidenceStatus.UNAVAILABLE for episode in execution
        )
        return [
            {
                "id": "discovery",
                "label": "Discovery",
                "purpose": "Finds associations and proposes bounded contenders.",
                "observed_count": len(discovery),
                "usable_count": training_count,
                "pending_count": sum(
                    observation.status == LearningObservationStatus.PENDING
                    for observation in discovery
                ),
                "unavailable_count": sum(
                    (checkpoint := observation.checkpoints.get(primary_key)) is not None
                    and checkpoint.net_return is None
                    for observation in discovery
                ),
                "qualification_role": "proposal",
            },
            {
                "id": "policy",
                "label": "Policy proof",
                "purpose": "Judges untouched Baseline entries in this exact personality.",
                "observed_count": len(policy),
                "usable_count": policy_usable,
                "pending_count": len(policy) - policy_usable - policy_unavailable,
                "unavailable_count": policy_unavailable,
                "qualification_role": "authoritative",
            },
            {
                "id": "execution",
                "label": "Paper executions",
                "purpose": "Audits actual fills, exits, fees, and unresolved routes.",
                "observed_count": len(execution),
                "usable_count": execution_usable,
                "pending_count": sum(
                    episode.status == LearningEvidenceStatus.PENDING for episode in execution
                ),
                "unavailable_count": execution_unavailable,
                "qualification_role": "audit",
            },
        ]

    def champion_impact(
        self,
        skill_statuses: list[dict[str, Any]],
        context: tuple[str | None, str | None, int],
        *,
        demo_mode: bool,
    ) -> dict[str, Any]:
        """Spectator-only view, sharing the status pass's bounded Policy selection."""
        versions = dict(self.active_skill_versions)
        boundaries = []
        valid = self.mode == LearningMode.ACTIVE and not demo_mode and bool(versions)
        for skill in skill_statuses:
            version = versions.get(skill["skill"])
            if version is None:
                continue
            state = self._current_skill_state(ChallengerSkill(skill["skill"]))
            artifact = self.skill_artifacts.get(version)
            if (
                state is None
                or artifact is None
                or state.joined_at is None
                or state.active_version != version
                or state.champion_version != version
                or not self._skill_eligible(artifact)
                or artifact.skill != skill["skill"]
                or artifact.version != version
                or not self._matches_skill_context(artifact)
                or state.suspended_version == version
                or skill["health"]["state"] in {"suspended", "degraded", "unverifiable"}
            ):
                valid = False
                continue
            for boundary in (
                state.joined_at,
                artifact.created_at,
                artifact.training_cutoff_at,
                artifact.evidence_ended_at,
            ):
                if boundary is not None:
                    if boundary.utcoffset() is None:
                        valid = False
                    else:
                        boundaries.append(boundary)
        valid = valid and set(versions) <= {s["skill"] for s in skill_statuses}
        rows = (
            self._policy_evidence(
                mode=self.current_risk_mode,
                configuration_fingerprint=self.configuration_fingerprint(),
                baseline_version=self.baseline_version(),
            )
            if valid
            else []
        )
        report = build_impact(
            rows,
            versions=versions,
            since=max(boundaries) if valid else None,
            season_id=context[0],
            profile=context[1],
            normal_hold=context[2],
            now=datetime.now(UTC),
            stale_after=self.settings.stale_market_seconds,
        )
        report["baseline_version"] = self.baseline_version()
        return report

    def baseline_scorecard(self) -> dict[str, Any]:
        """Describe current Baseline evidence without changing policy or inventing returns."""

        configuration = self.configuration_fingerprint()
        baseline = self.baseline_version()
        primary_key = str(PRIMARY_HORIZON_SECONDS)
        policy = self._policy_evidence(
            mode=self.current_risk_mode,
            configuration_fingerprint=configuration,
            baseline_version=baseline,
        )
        policy_observed = [episode for episode in policy if primary_key in episode.checkpoints]
        now = datetime.now(UTC)
        policy_returns = []
        for episode in policy_observed:
            try:
                result = economic_return(
                    episode, PRIMARY_HORIZON_SECONDS, now, self.settings.stale_market_seconds
                )
            except (TypeError, ValueError, OverflowError):
                continue
            if result is not None:
                policy_returns.append(result)
        policy_impacts = [
            float(episode.entry_price_impact_fraction)
            for episode in policy
            if episode.entry_price_impact_fraction is not None
        ]

        execution = [
            episode
            for episode in self.evidence_episodes.values()
            if episode.lane == LearningEvidenceLane.EXECUTION
            and episode.evidence_schema_version == LEARNING_EVIDENCE_SCHEMA_VERSION
            and not episode.synthetic
            and episode.source_mode == "solana_mainnet"
            and episode.risk_mode == self.current_risk_mode
            and episode.configuration_fingerprint == configuration
            and episode.baseline_version == baseline
            and episode.feature_schema_version == FEATURE_SCHEMA_VERSION
        ]
        execution_by_currency: dict[str, list[LearningEvidenceEpisode]] = {}
        for episode in execution:
            currency = episode.account_currency.value if episode.account_currency else "unknown"
            execution_by_currency.setdefault(currency, []).append(episode)
        execution_groups: list[dict[str, Any]] = []
        for currency, episodes in sorted(execution_by_currency.items()):
            realized = [
                episode
                for episode in episodes
                if episode.status == LearningEvidenceStatus.COMPLETE
                and episode.entry_account_minor
                and episode.entry_account_minor > 0
                and episode.realized_account_minor is not None
                and episode.realized_account_minor >= 0
            ]
            returns = [
                (proceeds - cost) / cost
                for episode in realized
                if (cost := episode.entry_account_minor)
                and (proceeds := episode.realized_account_minor) is not None
            ]
            holds = [
                max(0.0, (episode.completed_at - episode.entry_at).total_seconds())
                for episode in realized
                if episode.completed_at is not None
            ]
            execution_groups.append(
                {
                    "currency": currency,
                    "observed_count": len(episodes),
                    "realized_count": len(realized),
                    "unresolved_count": len(episodes) - len(realized),
                    "mean_return": fmean(returns) if returns else None,
                    "median_return": median(returns) if returns else None,
                    "conservative_return": _mean_lower_bound(
                        returns,
                        z_score=ENTRY_POLICY_Z_SCORE,
                    ),
                    "positive_fraction": (
                        sum(value > 0 for value in returns) / len(returns) if returns else None
                    ),
                    "total_entry_minor": sum(
                        int(episode.entry_account_minor or 0) for episode in episodes
                    ),
                    "total_fee_minor": sum(
                        int(episode.total_fee_account_minor) for episode in episodes
                    ),
                    "median_hold_seconds": median(holds) if holds else None,
                }
            )

        decisions = [
            observation
            for observation in self.observations.values()
            if observation.source_mode == "solana_mainnet"
            and observation.risk_mode == self.current_risk_mode
            and observation.configuration_fingerprint == configuration
            and observation.baseline_version == baseline
            and observation.feature_schema_version == FEATURE_SCHEMA_VERSION
        ]
        actions = Counter(observation.baseline_action.value for observation in decisions)
        blockers = Counter(
            blocker for observation in decisions for blocker in observation.baseline_blockers
        )
        return {
            "risk_mode": self.current_risk_mode.value,
            "configuration_fingerprint": configuration,
            "baseline_version": baseline,
            "policy": {
                "observed_count": len(policy_observed),
                "usable_count": len(policy_returns),
                "availability_fraction": (
                    len(policy_returns) / len(policy_observed) if policy_observed else 0.0
                ),
                "mean_return": fmean(policy_returns) if policy_returns else None,
                "median_return": median(policy_returns) if policy_returns else None,
                "conservative_return": _mean_lower_bound(
                    policy_returns,
                    z_score=ENTRY_POLICY_Z_SCORE,
                ),
                "positive_fraction": (
                    sum(value > 0 for value in policy_returns) / len(policy_returns)
                    if policy_returns
                    else None
                ),
                "median_entry_impact_fraction": (
                    median(policy_impacts) if policy_impacts else None
                ),
                "cost_basis": "modeled_entry_exit_protocol_and_network_costs",
            },
            "executions": execution_groups,
            "decisions": {
                "observed_count": len(decisions),
                "actions": dict(sorted(actions.items())),
                "top_blockers": [
                    {"reason": reason, "count": count} for reason, count in blockers.most_common(5)
                ],
            },
            "changes_policy": False,
        }

    def skill_statuses(self, *, demo_mode: bool = False) -> list[dict[str, Any]]:
        statuses: list[dict[str, Any]] = []
        for skill in (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        ):
            state = self._current_skill_state(skill)
            latest = (
                self.skill_artifacts.get(state.latest_candidate_version or "")
                if state is not None
                else None
            )
            champion = (
                self.skill_artifacts.get(state.champion_version or "")
                if state is not None
                else None
            )
            testing = (
                self.skill_artifacts.get(state.testing_version or "") if state is not None else None
            )
            gate_artifact = testing or latest
            active_version = self.active_skill_versions.get(skill.value)
            if (
                state is not None
                and state.suspended_version is not None
                and state.suspended_version == state.champion_version
            ):
                status = "suspended"
            elif active_version:
                status = "active"
            elif state is not None and state.testing_version:
                status = "candidate_testing"
            elif champion is not None:
                status = "qualified"
            elif latest is not None:
                status = "collecting_proof"
            else:
                status = "collecting"
            health = (
                self._skill_health(skill, active_version)
                if active_version is not None
                else {
                    "state": "suspended" if status == "suspended" else "inactive",
                    "model_version": active_version,
                    "observed_count": 0,
                    "usable_count": 0,
                    "minimum_samples": ACTIVE_HEALTH_MINIMUM_SAMPLES,
                    "availability_fraction": 0.0,
                    "estimated_uplift": None,
                    "uplift_upper_bound": None,
                }
            )
            join = self._participation_checks.get(skill.value)
            if not champion or not join or join.get("artifact_version") != champion.version:
                join = None
            blockers = []
            if not active_version:
                if self.mode == LearningMode.OFF or demo_mode:
                    blockers.append("Live learning paused")
                if not self.consent_granted or (
                    not self.auto_participation and self.mode != LearningMode.ACTIVE
                ):
                    blockers.append("Activation permission required")
                if not champion:
                    blockers.append("No retained Champion for this context")
                elif not self._matches_skill_context(champion) or champion.skill != skill:
                    blockers.append("Champion belongs to a different evidence contract")
                elif not self._skill_eligible(champion):
                    blockers.append("Champion unavailable under current qualification rules")
                elif status == "suspended":
                    blockers.append("Suspended pending recovery or replacement")
                elif join and not join["ready"]:
                    if join["usable_count"] < TOURNAMENT_MINIMUM_COMMON_OUTCOMES:
                        needed = TOURNAMENT_MINIMUM_COMMON_OUTCOMES - join["usable_count"]
                        blockers.append(f"Need {needed} more usable forward pairs")
                    if join["availability_fraction"] < join["minimum_availability_fraction"]:
                        blockers.append("Forward coverage below the required minimum")
                    if join["uplift_lower_bound"] is None or join["uplift_lower_bound"] <= 0:
                        blockers.append("Positive lower bound on forward advantage required")
                    if join["harm_fraction"] > SIZING_MAXIMUM_HARM_FRACTION:
                        blockers.append(f"Forward harm exceeds {SIZING_MAXIMUM_HARM_FRACTION:.0%}")
                if not blockers:
                    blockers.append("Awaiting current activation checks")
            statuses.append(
                {
                    "skill": skill.value,
                    "activation_blockers": blockers,
                    "promotion_blockers": _promotion_blockers(state.last_tournament)
                    if state
                    else [],
                    "label": {
                        ChallengerSkill.ENTRY: "Entry selection",
                        ChallengerSkill.MANIPULATION: "Manipulation defence",
                        ChallengerSkill.SIZING: "Position sizing",
                        ChallengerSkill.EXIT: "Exit timing",
                    }[skill],
                    "state": status,
                    "latest_candidate": _skill_artifact_summary(latest),
                    "testing_version": state.testing_version if state is not None else None,
                    "testing_candidate": _skill_artifact_summary(testing),
                    "pending_versions": list(state.pending_versions) if state is not None else [],
                    "champion": _skill_artifact_summary(champion),
                    "champion_generation": (
                        self.database.champion_record(state)["champion_generation"]
                        if state is not None
                        else None
                    ),
                    "active_version": active_version,
                    "support_proof": join,
                    "common_forward_count": (
                        state.common_forward_count if state is not None else 0
                    ),
                    "tournament": {
                        **state.last_tournament,
                        "minimum_availability_fraction": _finite_coverage(
                            coverage_policy.saved_minimum(state.last_tournament)
                        ),
                    }
                    if state is not None
                    else {},
                    "health": health,
                    "suspension": self.skill_suspension_summary(state) if state else None,
                    "latest_policy_unchanged": bool(
                        state
                        and latest
                        and self._redundant_exit_candidate(state, latest)
                        and latest.version != state.champion_version
                    ),
                    "gates": self._current_coverage_gates(
                        gate_artifact, _skill_qualification_gates(skill, gate_artifact)
                    ),
                    "gate_artifact_version": gate_artifact.version if gate_artifact else None,
                    "gate_subject": "testing_candidate"
                    if testing is not None
                    else "latest_candidate",
                }
            )
        return statuses

    @staticmethod
    def skill_suspension_summary(state: ChallengerSkillState) -> dict[str, Any] | None:
        """Read-only, bounded lifecycle context; never expose the enrolled Policy IDs."""
        recovery = state.activation_proof.get("recovery")
        recovery = recovery if isinstance(recovery, dict) else {}
        suspended = bool(
            state.suspended_version and state.suspended_version == state.champion_version
        )
        if not suspended and recovery.get("status") != "restored":
            return None
        rows = recovery.get("rows")
        return {
            "reason": state.suspension_reason,
            "since": state.suspended_at.isoformat() if state.suspended_at else None,
            "status": recovery.get(
                "status",
                "waiting" if state.suspension_reason in {"degraded", "unverifiable"} else "blocked",
            ),
            "enrolled_count": min(len(rows), ACTIVE_HEALTH_WINDOW) if isinstance(rows, list) else 0,
            "observed_count": recovery.get("observed_count", 0),
            "usable_count": recovery.get("usable_count", 0),
            "availability_fraction": recovery.get("availability_fraction", 0.0),
            "window_size": ACTIVE_HEALTH_WINDOW,
            "minimum_availability_fraction": _finite_coverage(
                coverage_policy.saved_minimum(recovery or state.activation_proof)
            ),
            "restored_at": recovery.get("restored_at"),
            # Report recorded terminal checks only; never recompute proof from later markets.
            "failed_checks": recovery.get("failed_checks"),
        }

    def _champion_event_view(
        self,
        event: ChallengerChampionEvent,
        generation: int | None,
        retained_metadata: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        def metadata(version: str | None) -> dict[str, Any]:
            if retained_metadata is not None:
                if (version or "") not in retained_metadata:
                    archived = self.database.archived_challenger_artifact(version)
                    retained_metadata[version or ""] = {
                        **(archived or {}),
                        "payload_state": "archived" if archived else "missing",
                    }
                return retained_metadata[version or ""]
            artifact = self.skill_artifacts.get(version or "")
            if artifact is not None:
                return {**artifact.model_dump(mode="json"), "payload_state": "retained"}
            archived = self.database.archived_challenger_artifact(version)
            return {**(archived or {}), "payload_state": "archived" if archived else "missing"}

        candidate = metadata(event.candidate_version)
        champion = metadata(event.champion_version)
        previous = metadata(event.previous_champion_version)
        resolution = {
            "first_champion": (
                "The first policy for this skill passed its independent proof and "
                "established the saved Champion."
            ),
            "promoted": (
                "The contender proved the required safe advantage on shared forward "
                "outcomes and replaced the saved Champion."
            ),
            "defended": (
                "The contender did not prove the safe advantage required for replacement, "
                "so the saved Champion retained the crown."
            ),
            "inconclusive": (
                "The battle completed without enough trustworthy advantage to replace "
                "the saved Champion."
            ),
        }[event.kind]
        return {
            **event.model_dump(mode="json"),
            "champion_generation": generation,
            "candidate_codename": _challenger_codename(
                event.candidate_version,
                event.skill,
            ),
            "previous_champion_codename": (
                _challenger_codename(event.previous_champion_version, event.skill)
                if event.previous_champion_version is not None
                else None
            ),
            "champion_codename": _challenger_codename(
                event.champion_version,
                event.skill,
            ),
            "candidate_model_family": candidate.get("model_family"),
            "candidate_recipe_version": candidate.get("recipe_version"),
            "champion_model_family": champion.get("model_family"),
            "champion_recipe_version": champion.get("recipe_version"),
            "previous_champion_model_family": previous.get("model_family"),
            "candidate_payload_state": candidate["payload_state"],
            "champion_payload_state": champion["payload_state"],
            "resolution": resolution,
        }

    def champion_journey_cohort(self) -> str | None:
        return _challenger_cohort_key(
            self.current_risk_mode,
            self.configuration_fingerprint(),
            self.baseline_version(),
            FEATURE_SCHEMA_VERSION,
        )

    def champion_journey_metadata(self) -> dict[str, dict[str, Any]]:
        """Copy display scalars under the caller's market boundary, never model payloads."""
        return {
            version: {
                "model_family": artifact.model_family.value,
                "recipe_version": artifact.recipe_version,
                "payload_state": "retained",
            }
            for version, artifact in self.skill_artifacts.items()
        }

    def champion_journey_page(
        self,
        *,
        limit: int,
        cursor: str | None = None,
        cohort: str | None = None,
        retained_metadata: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Page immutable battle history without shipping an unbounded dashboard payload."""

        # Supplying captured metadata also freezes an absent cohort. Never recalculate
        # mutable configuration in the off-thread reader, even when it was unavailable.
        if cohort is None and retained_metadata is None:
            cohort = self.champion_journey_cohort()
        page = self.database.champion_events_page(cohort, limit=min(50, limit), cursor=cursor)
        return {
            **page,
            "events": [
                self._champion_event_view(event, generation, retained_metadata)
                for event, generation in page["events"]
            ],
        }

    def champion_replay(self, event_id: str, cohort: str) -> dict[str, Any]:
        current = _challenger_cohort_key(
            self.current_risk_mode,
            self.configuration_fingerprint(),
            self.baseline_version(),
            FEATURE_SCHEMA_VERSION,
        )
        if cohort != current:
            raise ValueError("The learning cohort changed; reopen the saved result.")
        return {
            "event_id": event_id,
            "cohort_key": cohort,
            "timeline": self.database.champion_battle_replay(cohort, event_id),
        }

    def champion_journey(self) -> list[dict[str, Any]]:
        """Return a compatibility-sized recent view of the exact active cohort."""

        return cast(
            list[dict[str, Any]],
            self.champion_journey_page(limit=RECENT_CHAMPION_JOURNEY_EVENTS)["events"],
        )

    def champion_records(self) -> list[dict[str, Any]]:
        """Describe each reigning Champion from complete durable cohort history."""

        records: list[dict[str, Any]] = []
        for skill in (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        ):
            state = self._current_skill_state(skill)
            if state is None or state.champion_version is None:
                continue
            champion_version = state.champion_version
            artifact = self.skill_artifacts.get(champion_version)
            record = self.database.champion_record(state)
            records.append(
                {
                    "skill": skill.value,
                    "champion_version": champion_version,
                    "champion_codename": _challenger_codename(champion_version, skill),
                    "champion_generation": record["champion_generation"],
                    "model_family": artifact.model_family.value if artifact else None,
                    "recipe_version": artifact.recipe_version if artifact else None,
                    **record,
                    "active": (
                        state.active_version == champion_version
                        and state.suspended_version != champion_version
                    ),
                    "influence_state": (
                        "suspended"
                        if state.suspended_version == champion_version
                        else ("active" if state.active_version == champion_version else "shadow")
                    ),
                }
            )
        return records

    def entry_proof_status(
        self,
        qualification_gates: list[dict[str, Any]],
        *,
        activation_candidate: LearningModel | None,
        skill_activation_candidate: ChallengerSkillArtifact | None,
    ) -> dict[str, Any]:
        """Read-only, identity-bound explanations; never select, qualify or activate an artifact."""
        state = self._current_skill_state(ChallengerSkill.ENTRY)
        latest: dict[StatisticalModelFamily, ChallengerSkillArtifact] = {}
        artifact: ChallengerSkillArtifact | None
        configuration = self.configuration_fingerprint()
        baseline = self.baseline_version()
        for artifact in self.skill_artifacts.values():
            if (
                artifact.skill != ChallengerSkill.ENTRY
                or artifact.model_family
                not in {StatisticalModelFamily.LINEAR, StatisticalModelFamily.XGBOOST}
                or artifact.risk_mode != self.current_risk_mode
                or artifact.configuration_fingerprint != configuration
                or artifact.baseline_version != baseline
                or artifact.feature_schema_version != FEATURE_SCHEMA_VERSION
            ):
                continue
            previous = latest.get(artifact.model_family)
            if previous is None or (artifact.created_at, artifact.version) > (
                previous.created_at,
                previous.version,
            ):
                latest[artifact.model_family] = artifact

        families = []
        for family in (StatisticalModelFamily.LINEAR, StatisticalModelFamily.XGBOOST):
            artifact = latest.get(family)
            role = (
                "collecting"
                if artifact is None
                else "qualified"
                if self._skill_eligible(artifact)
                else "proof_not_met"
            )
            if state is not None and artifact is not None:
                if state.suspended_version == artifact.version:
                    role = "suspended"
                elif (
                    self.active_skill_versions.get(ChallengerSkill.ENTRY.value) == artifact.version
                ):
                    role = "active"
                elif state.champion_version == artifact.version:
                    role = "champion"
                elif state.testing_version == artifact.version:
                    role = "testing"
                elif artifact.version in state.pending_versions:
                    role = "queued"
                elif artifact.version in state.rejected_versions:
                    role = "previously_tested"
            # Early Linear artifacts did not copy this metric. Recover only from their exact
            # source version in the same context, never from the newest unrelated Linear model.
            source = (
                next(
                    (
                        model
                        for model in reversed(self.models)
                        if artifact is not None
                        and artifact.version
                        == f"{SKILL_ARTIFACT_VERSION_PREFIX}entry-{model.version}"
                        and model.risk_mode == artifact.risk_mode
                        and model.configuration_fingerprint == artifact.configuration_fingerprint
                    ),
                    None,
                )
                if family == StatisticalModelFamily.LINEAR
                else None
            )
            families.append(
                {
                    "family": family.value,
                    "artifact": _skill_artifact_summary(artifact),
                    "state": role,
                    "gates": self._current_coverage_gates(
                        artifact, _entry_family_proof_gates(artifact, source=source)
                    ),
                }
            )

        champion = self.skill_artifacts.get(state.champion_version or "") if state else None
        selected = skill_activation_candidate or activation_candidate
        subject = selected or champion
        active = (
            self.skill_artifacts.get(self.active_skill_versions.get("entry", ""))
            or self.active_model
        )

        def identity(item: ChallengerSkillArtifact | LearningModel | None) -> dict[str, Any] | None:
            if item is None:
                return None
            return {
                "version": item.version,
                "model_family": item.model_family.value,
                "codename": _challenger_codename(item.version, ChallengerSkill.ENTRY)
                if isinstance(item, ChallengerSkillArtifact)
                else "Legacy Linear model",
            }

        activation_gates = [
            dict(gate)
            for gate in qualification_gates
            if gate["id"]
            in {"current_outcome_availability", "current_observed_outcomes", "activation_ready"}
        ]
        for gate in activation_gates:
            if gate["id"] == "current_outcome_availability" and subject is not None:
                required = self._coverage_minimum(subject)
                gate["target"] = _finite_coverage(required)
                gate["state"] = (
                    "passed"
                    if (isinstance(gate["current"], int | float) and gate["current"] >= required)
                    else "not_met"
                )
            if gate["id"] == "activation_ready":
                gate["detail"] = (
                    "The engine checks the eligible Entry artifact, current context, coverage, "
                    "loadability and suspension history. Consent is separate."
                )
        return {
            "version": "entry-proof-v1",
            "families": families,
            "activation": {
                "champion": identity(champion),
                "subject": identity(subject),
                "source": "skill_champion"
                if isinstance(subject, ChallengerSkillArtifact)
                else "legacy_linear"
                if subject is not None
                else None,
                "ready": selected is not None,
                "active": identity(active),
                "consent_granted": self.consent_granted,
                "gates": activation_gates,
            },
        }

    def nonlinear_entry_status(self) -> dict[str, Any]:
        """Expose XGBoost eligibility honestly without implying promotion progress."""

        state = self._current_skill_state(ChallengerSkill.ENTRY)
        configuration = self.configuration_fingerprint()
        baseline = self.baseline_version()
        current_entry_artifacts = sorted(
            (
                artifact
                for artifact in self.skill_artifacts.values()
                if artifact.skill == ChallengerSkill.ENTRY
                and artifact.risk_mode == self.current_risk_mode
                and artifact.configuration_fingerprint == configuration
                and artifact.baseline_version == baseline
                and artifact.feature_schema_version == FEATURE_SCHEMA_VERSION
            ),
            key=lambda artifact: (artifact.created_at, artifact.version),
        )
        latest_linear = next(
            (
                artifact
                for artifact in reversed(current_entry_artifacts)
                if artifact.model_family == StatisticalModelFamily.LINEAR
            ),
            None,
        )
        nonlinear_artifacts = [
            artifact
            for artifact in current_entry_artifacts
            if artifact.model_family == StatisticalModelFamily.XGBOOST
        ]
        latest_nonlinear = nonlinear_artifacts[-1] if nonlinear_artifacts else None
        latest_fit = max(
            (artifact for artifact in (latest_linear, latest_nonlinear) if artifact is not None),
            key=lambda artifact: (artifact.created_at, artifact.version),
            default=None,
        )
        eligible_training_count = latest_fit.training_count if latest_fit is not None else 0
        status = "collecting"
        if latest_nonlinear is not None:
            if state is not None and state.suspended_version == latest_nonlinear.version:
                status = "suspended"
            elif (
                state is not None
                and state.active_version == latest_nonlinear.version
                and _entry_validation_current(latest_nonlinear)
            ):
                status = "active"
            elif state is not None and state.champion_version == latest_nonlinear.version:
                status = "champion"
            elif (
                state is not None
                and state.testing_version == latest_nonlinear.version
                and _entry_validation_current(latest_nonlinear)
            ):
                status = "testing"
            elif (
                state is not None
                and latest_nonlinear.version in state.pending_versions
                and _entry_validation_current(latest_nonlinear)
            ):
                status = "queued"
            elif (
                latest_linear is not None and latest_linear.created_at > latest_nonlinear.created_at
            ):
                status = (
                    "eligible"
                    if eligible_training_count >= XGBOOST_MINIMUM_TRAINING_SAMPLES
                    else "collecting"
                )
            elif state is not None and latest_nonlinear.version in state.rejected_versions:
                status = "linear_retained"
            elif self._skill_eligible(latest_nonlinear):
                status = "qualified"
            else:
                status = "proof_not_met"
        elif eligible_training_count >= XGBOOST_MINIMUM_TRAINING_SAMPLES:
            status = "eligible"
        return {
            "state": status,
            "eligible_training_count": eligible_training_count,
            "training_count_at": latest_fit.created_at.isoformat() if latest_fit else None,
            "minimum_training_samples": XGBOOST_MINIMUM_TRAINING_SAMPLES,
            "required_linear_improvement_fraction": NONLINEAR_COMPLEXITY_MARGIN,
            "latest_artifact": _skill_artifact_summary(latest_nonlinear),
            "entry_only": True,
        }

    def horizon_performance(self) -> list[dict[str, Any]]:
        """Compare executable horizons while conservatively penalizing unavailable exits."""

        rows: list[dict[str, Any]] = []
        for horizon in LEARNING_HORIZONS_SECONDS:
            key = str(horizon)
            checkpoints = [
                checkpoint
                for observation in self.observations.values()
                if (checkpoint := observation.checkpoints.get(key)) is not None
            ]
            returns = [
                checkpoint.net_return
                for checkpoint in checkpoints
                if checkpoint.net_return is not None
            ]
            available_count = len(returns)
            observed_count = len(checkpoints)
            availability = available_count / observed_count if observed_count else 0.0
            mean_return = fmean(returns) if returns else None
            standard_error: float | None
            if len(returns) >= 2 and mean_return is not None:
                variance = sum((value - mean_return) ** 2 for value in returns) / (len(returns) - 1)
                standard_error = math.sqrt(variance / len(returns))
            else:
                standard_error = 1.0 if returns else None
            conservative_return = (
                max(-1.0, mean_return - standard_error)
                if mean_return is not None and standard_error is not None
                else None
            )
            # No price is fabricated for missing checkpoints. For horizon selection only,
            # inability to obtain an executable quote carries worst-case utility.
            utility = (
                availability * conservative_return - (1 - availability)
                if conservative_return is not None
                else None
            )
            rows.append(
                {
                    "horizon_seconds": horizon,
                    "observed_count": observed_count,
                    "available_count": available_count,
                    "availability_fraction": availability,
                    "mean_net_return": mean_return,
                    "conservative_utility": utility,
                }
            )
        return rows

    def _active_exit_artifact(self, mode: RiskMode) -> ChallengerSkillArtifact | None:
        exit_version = self.active_skill_versions.get(ChallengerSkill.EXIT.value)
        exit_artifact = self.skill_artifacts.get(exit_version or "")
        exit_state = self._current_skill_state(ChallengerSkill.EXIT)
        if (
            self.mode == LearningMode.ACTIVE
            and exit_artifact is not None
            and self._skill_eligible(exit_artifact)
            and exit_artifact.skill == ChallengerSkill.EXIT
            and exit_artifact.risk_mode == mode
            and exit_artifact.configuration_fingerprint == self.configuration_fingerprint()
            and exit_artifact.baseline_version == self.baseline_version()
            and exit_artifact.feature_schema_version == FEATURE_SCHEMA_VERSION
            and _exit_artifact_available(exit_artifact)
            and exit_state is not None
            and exit_state.active_version == exit_artifact.version
            and exit_state.champion_version == exit_artifact.version
            and exit_state.suspended_version != exit_artifact.version
            and all(
                self.active_skill_versions.get(key) == value
                for key, value in exit_state.active_dependencies.items()
            )
            and (
                not exit_context.is_contextual(exit_artifact)
                or (
                    self.consent_granted
                    and self._valid_activation_proof(
                        exit_state, exit_artifact, self._recovery_dependencies(ChallengerSkill.EXIT)
                    )
                )
            )
        ):
            return exit_artifact
        return None

    def freeze_exit_timing_plan(self, decision: Decision) -> dict[str, Any] | None:
        """Select once, before order latency. Existing positions never acquire invented context."""
        artifact = self._active_exit_artifact(decision.risk_mode)
        state = self._current_skill_state(ChallengerSkill.EXIT)
        if (
            artifact is None
            or not exit_context.is_contextual(artifact)
            or state is None
            or state.joined_at is None
            or not self.consent_granted
            or decision.action != DecisionAction.ENTER
            or decision.created_at <= max(artifact.created_at, state.joined_at)
            or decision.configuration_fingerprint != artifact.configuration_fingerprint
            or decision.model_version.split("+", maxsplit=1)[0] != artifact.baseline_version
        ):
            return None
        features = _feature_vector(decision)
        policy = exit_context.load_policy(artifact)
        if features is None or policy is None:
            return None
        selected, supported = policy.select(features)
        if not supported:
            return None
        return exit_context.ExitTimingPlan(
            decision_id=decision.decision_id,
            artifact_version=artifact.version,
            payload_digest=artifact.payload_digest or "",
            selected_horizon_seconds=selected,
            created_at=decision.created_at,
            risk_mode=decision.risk_mode,
            configuration_fingerprint=artifact.configuration_fingerprint,
            baseline_version=artifact.baseline_version,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            joined_at=state.joined_at.isoformat(),
            dependencies=dict(state.active_dependencies),
            dependency_epochs=self._recovery_dependency_epochs(ChallengerSkill.EXIT),
            features={name: features[name] for name in exit_context.FEATURES},
        ).model_dump(mode="json")

    def recommended_hold_seconds(self, mode: RiskMode, position: Position | None = None) -> int:
        """Apply qualified timing; contextual authority requires an entry-frozen receipt."""
        return self._hold_seconds_for_artifact(mode, position, self._active_exit_artifact(mode))

    def exit_timing_selection(
        self, mode: RiskMode, position: Position | None = None
    ) -> tuple[int, dict[str, str] | None]:
        """Select timing and its attribution in one synchronous authority check, never a cache."""
        artifact = self._active_exit_artifact(mode)
        seconds = self._hold_seconds_for_artifact(mode, position, artifact)
        participant = self._exit_participant_for_selection(mode, seconds, artifact, seconds)
        return seconds, participant

    def _hold_seconds_for_artifact(
        self,
        mode: RiskMode,
        position: Position | None,
        exit_artifact: ChallengerSkillArtifact | None,
    ) -> int:
        limits = RISK_LIMITS[mode]
        if exit_artifact is not None:
            if exit_context.is_contextual(exit_artifact):
                plan = exit_context.read_plan(position.exit_timing_plan) if position else None
                state = self._current_skill_state(ChallengerSkill.EXIT)
                if (
                    plan is not None
                    and position is not None
                    and self.consent_granted
                    and state is not None
                    and state.joined_at is not None
                    and plan.artifact_version == exit_artifact.version
                    and plan.payload_digest == exit_artifact.payload_digest
                    and plan.risk_mode == mode == position.risk_mode_at_entry
                    and plan.baseline_version
                    == exit_artifact.baseline_version
                    == position.baseline_version_at_entry
                    and plan.configuration_fingerprint == exit_artifact.configuration_fingerprint
                    and plan.feature_schema_version == FEATURE_SCHEMA_VERSION
                    and plan.joined_at == state.joined_at.isoformat()
                    and plan.dependencies == state.active_dependencies
                    and plan.dependency_epochs
                    == self._recovery_dependency_epochs(ChallengerSkill.EXIT)
                    and max(exit_artifact.created_at, state.joined_at)
                    < plan.created_at
                    <= position.opened_at
                ):
                    return plan.selected_horizon_seconds
                return limits.max_hold_seconds
            selected = _bounded_exit_horizon(exit_artifact)
            if selected is not None:
                return selected
        retained_exit = self.skill_artifacts.get(self.active_skill_versions.get("exit", ""))
        if retained_exit is not None and exit_context.is_contextual(retained_exit):
            return limits.max_hold_seconds
        if (
            self.mode != LearningMode.ACTIVE
            or self.active_model is None
            or not self._model_is_eligible(
                self.active_model,
                require_newer_than_suspension=False,
            )
            or self.active_model.risk_mode != mode
        ):
            return limits.max_hold_seconds
        assessment = self.hold_timing_validation(mode)
        return (
            int(assessment["selected_horizon_seconds"])
            if assessment["qualified"]
            else limits.max_hold_seconds
        )

    def exit_timing_participant(
        self, mode: RiskMode, selected_seconds: int, position: Position | None = None
    ) -> dict[str, str] | None:
        """Describe an already selected timing policy without changing its qualification."""
        if (
            self.mode != LearningMode.ACTIVE
            or selected_seconds >= RISK_LIMITS[mode].max_hold_seconds
        ):
            return None
        artifact = self._active_exit_artifact(mode)
        contextual_seconds = (
            self._hold_seconds_for_artifact(mode, position, artifact)
            if artifact is not None and exit_context.is_contextual(artifact)
            else selected_seconds
        )
        return self._exit_participant_for_selection(
            mode, selected_seconds, artifact, contextual_seconds
        )

    def _exit_participant_for_selection(
        self,
        mode: RiskMode,
        selected_seconds: int,
        artifact: ChallengerSkillArtifact | None,
        contextual_seconds: int,
    ) -> dict[str, str] | None:
        if (
            self.mode != LearningMode.ACTIVE
            or selected_seconds >= RISK_LIMITS[mode].max_hold_seconds
        ):
            return None
        if (
            artifact is not None
            and self._skill_eligible(artifact)
            and artifact.skill == ChallengerSkill.EXIT
            and artifact.risk_mode == mode
            and artifact.configuration_fingerprint == self.configuration_fingerprint()
            and (
                contextual_seconds == selected_seconds
                if exit_context.is_contextual(artifact)
                else artifact.parameters.get("selected_horizon_seconds") == selected_seconds
            )
        ):
            return {"kind": "champion", "skill": "exit", "version": artifact.version}
        if self.active_model is not None:
            return {"kind": "learner", "skill": "exit", "version": self.active_model.version}
        return None

    def hold_timing_validation(self, mode: RiskMode) -> dict[str, Any]:
        """Choose on older outcomes, then qualify only on a newer untouched section."""

        cached = self._timing_cache.get(mode)
        if cached is not None and cached[0] == self._timing_revision:
            return cached[1]

        baseline = RISK_LIMITS[mode].max_hold_seconds
        configuration = self.configuration_fingerprint()
        candidates = [horizon for horizon in LEARNING_HORIZONS_SECONDS if horizon <= baseline]
        rows = [
            observation
            for observation in sorted(self.observations.values(), key=lambda item: item.created_at)
            if observation.risk_mode == mode
            and observation.configuration_fingerprint == configuration
            and str(baseline) in observation.checkpoints
            and all(str(horizon) in observation.checkpoints for horizon in candidates)
        ][-HOLD_TIMING_WINDOW_OBSERVATIONS:]
        sample_count = len(rows)
        validation_count = max(MINIMUM_VALIDATION_SAMPLES, sample_count // 3)
        raw_training = rows[: max(0, sample_count - validation_count)]
        validation = rows[len(raw_training) :]
        validation_start = validation[0].created_at if validation else None
        training = [
            observation
            for observation in raw_training
            if validation_start is not None
            and all(
                observation.checkpoints[str(horizon)].observed_at <= validation_start
                for horizon in candidates
            )
        ]
        training_count = len(training)
        embargoed_count = len(raw_training) - training_count
        empty = {
            "qualified": False,
            "selected_horizon_seconds": baseline,
            "baseline_horizon_seconds": baseline,
            "sample_count": sample_count,
            "training_count": training_count,
            "validation_count": min(validation_count, sample_count),
            "embargoed_count": embargoed_count,
            "selected_training_utility": None,
            "baseline_training_utility": None,
            "selected_validation_utility": None,
            "baseline_validation_utility": None,
            "validation_uplift_lower_bound": None,
            "validation_availability_fraction": 0.0,
        }
        if (
            sample_count < HOLD_TIMING_MINIMUM_SAMPLES
            or training_count < MINIMUM_VALIDATION_SAMPLES
        ):
            self._timing_cache[mode] = (self._timing_revision, empty)
            return empty

        training_utilities = {
            horizon: _mean_horizon_utility(training, horizon) for horizon in candidates
        }
        selected = max(
            candidates,
            key=lambda horizon: (training_utilities[horizon], horizon == baseline),
        )
        selected_training = training_utilities[selected]
        baseline_training = training_utilities[baseline]
        selected_validation = _mean_horizon_utility(validation, selected)
        baseline_validation = _mean_horizon_utility(validation, baseline)
        validation_deltas = [
            _checkpoint_utility(observation, selected) - _checkpoint_utility(observation, baseline)
            for observation in validation
        ]
        validation_uplift = fmean(validation_deltas)
        if len(validation_deltas) >= 2:
            variance = sum((value - validation_uplift) ** 2 for value in validation_deltas) / (
                len(validation_deltas) - 1
            )
            validation_uplift_lower = validation_uplift - HOLD_TIMING_Z_SCORE * math.sqrt(
                variance / len(validation_deltas)
            )
        else:
            validation_uplift_lower = validation_uplift
        validation_available = sum(
            observation.checkpoints[str(selected)].net_return is not None
            for observation in validation
        ) / len(validation)
        qualified = bool(
            selected != baseline
            and selected_training >= baseline_training + HOLD_TIMING_MINIMUM_UPLIFT
            and validation_uplift_lower >= HOLD_TIMING_MINIMUM_UPLIFT
            # This is the legacy learner's non-artifact timing fallback. Native Exit
            # candidates carry their own configurable, immutable qualification policy.
            and validation_available >= HOLD_TIMING_MINIMUM_AVAILABILITY
        )
        result = {
            **empty,
            "qualified": qualified,
            "selected_horizon_seconds": selected,
            "selected_training_utility": selected_training,
            "baseline_training_utility": baseline_training,
            "selected_validation_utility": selected_validation,
            "baseline_validation_utility": baseline_validation,
            "validation_uplift_lower_bound": validation_uplift_lower,
            "validation_availability_fraction": validation_available,
        }
        self._timing_cache[mode] = (self._timing_revision, result)
        return result

    def active_model_health(self) -> dict[str, Any]:
        """Evaluate only predictions frozen before their later five-minute outcomes existed."""

        model = self.active_model if self.mode == LearningMode.ACTIVE else None
        if model is None:
            if self.last_suspension is not None:
                return dict(self.last_suspension)
            return {
                "state": "inactive",
                "model_version": None,
                "observed_count": 0,
                "usable_count": 0,
                "minimum_samples": ACTIVE_HEALTH_MINIMUM_SAMPLES,
                "availability_fraction": 0.0,
                "baseline_mean_return": None,
                "learner_mean_return": None,
                "estimated_uplift": None,
                "uplift_upper_bound": None,
                "supported_count": 0,
                "vetoed_count": 0,
                "winner_vetoed_count": 0,
            }

        resolved = [
            observation
            for observation in sorted(self.observations.values(), key=lambda item: item.created_at)
            if observation.evaluation_model_version == model.version
            and observation.baseline_action == DecisionAction.ENTER
            and observation.evaluation_actionable
            and str(PRIMARY_HORIZON_SECONDS) in observation.checkpoints
            and observation.evaluation_prediction is not None
            and observation.evaluation_validation_rmse is not None
        ][-ACTIVE_HEALTH_WINDOW:]
        usable = [
            observation
            for observation in resolved
            if observation.checkpoints[str(PRIMARY_HORIZON_SECONDS)].net_return is not None
        ]
        observed_count = len(resolved)
        usable_count = len(usable)
        availability = usable_count / observed_count if observed_count else 0.0
        baseline_returns = [
            observation.checkpoints[str(PRIMARY_HORIZON_SECONDS)].net_return
            for observation in usable
        ]
        supported = [
            bool(
                observation.evaluation_prediction is not None
                and observation.evaluation_validation_rmse is not None
                and observation.evaluation_prediction - observation.evaluation_validation_rmse > 0
            )
            for observation in usable
        ]
        learned_returns = [
            outcome if support else 0.0
            for outcome, support in zip(baseline_returns, supported, strict=True)
            if outcome is not None
        ]
        numeric_baseline = [outcome for outcome in baseline_returns if outcome is not None]
        deltas = [
            learned - baseline
            for learned, baseline in zip(learned_returns, numeric_baseline, strict=True)
        ]
        baseline_mean = fmean(numeric_baseline) if numeric_baseline else None
        learner_mean = fmean(learned_returns) if learned_returns else None
        uplift = fmean(deltas) if deltas else None
        uplift_upper: float | None
        if len(deltas) >= 2 and uplift is not None:
            variance = sum((value - uplift) ** 2 for value in deltas) / (len(deltas) - 1)
            uplift_upper = uplift + ACTIVE_HEALTH_Z_SCORE * math.sqrt(variance / len(deltas))
        else:
            uplift_upper = uplift
        enough_evidence = bool(
            usable_count >= ACTIVE_HEALTH_MINIMUM_SAMPLES
            and availability >= self._coverage_minimum(model)
        )
        unverifiable = bool(
            observed_count >= ACTIVE_HEALTH_MINIMUM_SAMPLES
            and availability < self._coverage_minimum(model)
        )
        degraded = bool(
            enough_evidence
            and uplift_upper is not None
            and uplift_upper < -ACTIVE_HEALTH_HARM_MARGIN
        )
        state = (
            "unverifiable"
            if unverifiable
            else "degraded"
            if degraded
            else "healthy"
            if enough_evidence
            else "collecting"
        )
        return {
            "state": state,
            "model_version": model.version,
            "minimum_availability_fraction": self._coverage_minimum(model),
            "observed_count": observed_count,
            "usable_count": usable_count,
            "minimum_samples": ACTIVE_HEALTH_MINIMUM_SAMPLES,
            "availability_fraction": availability,
            "baseline_mean_return": baseline_mean,
            "learner_mean_return": learner_mean,
            "estimated_uplift": uplift,
            "uplift_upper_bound": uplift_upper,
            "supported_count": sum(supported),
            "vetoed_count": len(supported) - sum(supported),
            "winner_vetoed_count": sum(
                not support and outcome is not None and outcome > 0
                for support, outcome in zip(supported, baseline_returns, strict=True)
            ),
        }

    def entry_outcome_availability(
        self,
        mode: RiskMode | None = None,
        configuration_fingerprint: str | None = None,
        minimum: float | None = None,
    ) -> dict[str, Any]:
        """Measure recent primary-label observability without inventing missing returns."""

        feature_check = (
            self._complete_discovery_features
            if getattr(self._status_policy_cache, "features", None) is not None
            else _observation_features_complete
        )
        selected_mode = mode or self.current_risk_mode
        selected_configuration = (
            self.configuration_fingerprint()
            if configuration_fingerprint is None
            else configuration_fingerprint
        )
        required = self.coverage_policy.fraction if minimum is None else minimum
        key = str(PRIMARY_HORIZON_SECONDS)
        discovery_resolved = [
            observation
            for observation in sorted(self.observations.values(), key=lambda item: item.created_at)
            if observation.risk_mode == selected_mode
            and observation.configuration_fingerprint == selected_configuration
            and observation.source_mode == "solana_mainnet"
            and observation.feature_schema_version == FEATURE_SCHEMA_VERSION
            and observation.baseline_version == self.baseline_version()
            and feature_check(observation)
            and not self._observation_has_policy_twin(observation)
            and key in observation.checkpoints
        ]
        policy_resolved = [
            episode
            for episode in self._policy_evidence(
                mode=selected_mode,
                configuration_fingerprint=selected_configuration,
                baseline_version=self.baseline_version(),
            )
            if key in episode.checkpoints
        ]
        # Availability is an operational observability gate, not model fitting.  It may combine
        # the disjoint Discovery and Policy lanes while still counting each mint only once.
        resolved_by_mint: dict[str, LearningObservation | LearningEvidenceEpisode] = {}
        combined_resolved: list[LearningObservation | LearningEvidenceEpisode] = [
            *discovery_resolved,
            *policy_resolved,
        ]
        for item in sorted(
            combined_resolved,
            key=lambda value: value.created_at,
        ):
            resolved_by_mint.setdefault(item.mint, item)
        resolved = list(resolved_by_mint.values())[-MODEL_WINDOW_OBSERVATIONS:]
        available_count = sum(
            observation.checkpoints[key].net_return is not None for observation in resolved
        )
        observed_count = len(resolved)
        fraction = available_count / observed_count if observed_count else 0.0
        return {
            "observed_count": observed_count,
            "available_count": available_count,
            "availability_fraction": fraction,
            "minimum_fraction": required,
            "qualified": bool(
                observed_count >= MINIMUM_TRAINING_SAMPLES
                and fraction >= required
                and self.coverage_policy_error is None
            ),
        }

    def _freeze_skill_evaluations(self, observation: LearningObservation) -> None:
        """Freeze candidate/champion predictions before the later outcome can exist."""

        cohort_key = _challenger_cohort_key(
            observation.risk_mode,
            observation.configuration_fingerprint,
            observation.baseline_version,
            observation.feature_schema_version,
        )
        if cohort_key is None:
            return
        for skill in (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        ):
            state = self.skill_states.get((cohort_key, skill))
            if state is None:
                continue
            # Queued contenders start a fresh common-forward window only when selected for a
            # tournament. Freezing every queued version would let waiting time become hidden proof.
            versions = {
                version
                for version in (state.testing_version, state.champion_version)
                if version is not None
            }
            for version in versions:
                artifact = self.skill_artifacts.get(version)
                if artifact is None or artifact.skill != skill:
                    continue
                if artifact.schema_version == "challenger-skill-coach-v1" and not (
                    self._coach_evaluation_context(artifact, state, observation)
                ):
                    continue
                if skill == ChallengerSkill.EXIT:
                    contextual = exit_context.is_contextual(artifact)
                    policy = exit_context.load_policy(artifact) if contextual else None
                    if contextual and (
                        policy is None or observation.created_at <= artifact.created_at
                    ):
                        continue
                    if contextual and (
                        artifact.risk_mode != observation.risk_mode
                        or artifact.configuration_fingerprint
                        != observation.configuration_fingerprint
                        or artifact.baseline_version != observation.baseline_version
                        or artifact.feature_schema_version != observation.feature_schema_version
                    ):
                        continue
                    selected_horizon, supported = (
                        policy.select(observation.features)
                        if policy is not None
                        else (_bounded_exit_horizon(artifact), True)
                    )
                    if selected_horizon is None:
                        continue
                    observation.challenger_evaluations[version] = ChallengerEvaluationReceipt(
                        artifact_version=version,
                        skill=skill,
                        evaluated_at=observation.created_at,
                        in_distribution=supported,
                        proposed_action=str(selected_horizon),
                        baseline_actionable=observation.baseline_actionable,
                        parameters={
                            "timing_contract": exit_context.RECIPE,
                            "payload_digest": artifact.payload_digest,
                            # A contender's battle cannot become its own activation proof,
                            # including when the previous Champion had no active influence.
                            "champion_version_at_evaluation": state.champion_version,
                        }
                        if contextual
                        else {},
                    )
                    continue
                prediction = self._predict_artifact(artifact, observation.features)
                in_distribution = self._artifact_in_support(artifact, observation.features)
                validation_rmse = float(artifact.metrics.get("validation_rmse") or 0.0)
                conservative = (
                    prediction - validation_rmse
                    if prediction is not None and skill != ChallengerSkill.SIZING
                    else prediction
                )
                proposed_action = (
                    _size_trial_key(_nearest_size_multiplier(prediction))
                    if skill == ChallengerSkill.SIZING
                    and prediction is not None
                    and in_distribution
                    else "1"
                    if skill == ChallengerSkill.SIZING
                    else "support"
                    if in_distribution and conservative is not None and conservative > 0
                    else "veto"
                )
                observation.challenger_evaluations[version] = ChallengerEvaluationReceipt(
                    artifact_version=version,
                    skill=skill,
                    evaluated_at=observation.created_at,
                    prediction=prediction,
                    conservative_value=conservative,
                    in_distribution=in_distribution,
                    proposed_action=proposed_action,
                    baseline_actionable=observation.baseline_actionable,
                    parameters=self._support_evidence(
                        artifact, observation.features, supported=in_distribution
                    ),
                )

    def _coach_evaluation_context(
        self,
        artifact: ChallengerSkillArtifact,
        state: ChallengerSkillState,
        observation: LearningObservation,
    ) -> bool:
        """Separate research/battle context from a fresh crown join and active health."""
        if state.champion_version != artifact.version:
            return observation.active_skill_versions == artifact.dependency_versions
        order = (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        )
        dependencies = {
            skill.value: self.active_skill_versions[skill.value]
            for skill in order[: order.index(artifact.skill)]
            if skill.value in self.active_skill_versions
        }
        downstream = {skill.value for skill in order[order.index(artifact.skill) + 1 :]}
        context = {
            name: version
            for name, version in observation.active_skill_versions.items()
            if name not in downstream
        }
        if self.active_skill_versions.get(artifact.skill.value) == artifact.version:
            return bool(
                self._valid_activation_proof(state, artifact, dependencies)
                and context == {**dependencies, artifact.skill.value: artifact.version}
                and state.joined_at is not None
                and observation.created_at > state.joined_at
            )
        if context != dependencies:
            return False
        proof = state.activation_proof
        if (
            proof.get("policy") != "coach-join-v2"
            or proof.get("artifact_version") != artifact.version
            or proof.get("dependencies") != dependencies
        ):
            # Start only on a real pre-outcome observation, never while rendering status.
            # A replacement must not inherit the old crown's activation evidence.
            state.activation_proof = {
                **({"recovery": proof["recovery"]} if "recovery" in proof else {}),
                "policy": "coach-join-v2",
                "artifact_version": artifact.version,
                "dependencies": dependencies,
                "started_at": observation.created_at.isoformat(),
            }
            self.database.save_challenger_skill_state(state)
        return True

    @staticmethod
    def _freeze_sizing_bounds(observation: LearningObservation, decision: Decision) -> None:
        """Save the same integrity/capacity clamp used by live sizing before outcomes exist."""
        for receipt in observation.challenger_evaluations.values():
            if receipt.skill != ChallengerSkill.SIZING:
                continue
            try:
                selected = float(receipt.proposed_action) if receipt.in_distribution else 1.0
            except ValueError:
                selected = 1.0
            planned = decision.planned_order_size_sol
            if selected not in SIZING_MULTIPLIERS or planned is None:
                selected = 1.0
            if selected > 1.0 and (
                decision.integrity_assessment is None
                or decision.integrity_assessment.state != MarketIntegrityState.CLEAN
                or (
                    decision.sizing_assessment is not None
                    and decision.sizing_assessment.maximum_size_sol is not None
                    and planned is not None
                    and planned * selected > decision.sizing_assessment.maximum_size_sol + 1e-9
                )
            ):
                selected = 1.0
            receipt.parameters.update(
                {"bounds_policy": "sizing-authority-v1", "bounded_multiplier": selected}
            )

    def _publish_entry_artifact(
        self,
        model: LearningModel,
        *,
        baseline_version: str,
        evidence_started_at: datetime | None,
        evidence_ended_at: datetime | None,
        defer_tournament: bool = False,
        policy_evidence_cohort: str | None = None,
        coverage_metrics: dict[str, int] | None = None,
    ) -> None:
        configuration = model.configuration_fingerprint
        if (
            model.risk_mode is None
            or not configuration
            or baseline_version not in LEARNABLE_BASELINE_VERSIONS
        ):
            # Legacy/ambiguous cohorts remain fully available through LearningModel, but are not
            # silently relabelled as v1 multi-skill evidence.
            return
        cohort_key = _challenger_cohort_key(
            model.risk_mode,
            configuration,
            baseline_version,
            FEATURE_SCHEMA_VERSION,
        )
        if cohort_key is None:
            return
        artifact = ChallengerSkillArtifact(
            version=f"{SKILL_ARTIFACT_VERSION_PREFIX}entry-{model.version}",
            schema_version=CHALLENGER_SKILL_SCHEMA_VERSION,
            skill=ChallengerSkill.ENTRY,
            created_at=model.created_at,
            model_family=model.model_family,
            implementation_version=model.implementation_version,
            recipe_version=model.recipe_version,
            hyperparameters=dict(model.hyperparameters),
            training_seed=model.training_seed,
            training_cutoff_at=model.training_cutoff_at,
            evidence_cohort_digest=model.evidence_cohort_digest,
            payload_format=model.payload_format,
            payload_digest=model.payload_digest,
            risk_mode=model.risk_mode,
            configuration_fingerprint=configuration,
            baseline_version=baseline_version,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            evidence_started_at=evidence_started_at,
            evidence_ended_at=evidence_ended_at,
            outcomes_seen=model.outcomes_seen,
            sample_count=model.sample_count,
            training_count=model.training_count,
            validation_count=model.validation_count,
            embargoed_count=model.embargoed_count,
            feature_names=list(model.feature_names),
            parameters={
                "means": list(model.means),
                "scales": list(model.scales),
                "coefficients": list(model.coefficients),
                "policy_evidence_cohort": policy_evidence_cohort,
            },
            metrics={
                **(coverage_metrics or {}),
                "validation_rmse": model.validation_rmse,
                "naive_rmse": model.naive_rmse,
                "rank_fit": model.learner_correlation,
                "baseline_rank_fit": model.baseline_correlation,
                "top_return": model.learner_top_mean_return,
                "baseline_top_return": model.baseline_top_mean_return,
                "in_distribution_fraction": model.validation_in_distribution_fraction,
                "top_uplift": (model.learner_top_mean_return - model.baseline_top_mean_return),
                "outcome_availability": model.outcome_availability_fraction,
                "policy_samples": model.policy_validation_count,
                "policy_observed": model.policy_observed_count,
                "policy_outcome_availability": model.policy_outcome_availability_fraction,
                "policy_supported": model.policy_supported_count,
                "policy_vetoes": model.policy_veto_count,
                "policy_winner_vetoes": model.policy_winner_veto_count,
                "policy_winner_veto_fraction": model.policy_winner_veto_fraction,
                "policy_uplift_lower": model.policy_uplift_lower_bound,
                "evidence_schema_current": bool(
                    model.qualification_evidence_schema_version == LEARNING_EVIDENCE_SCHEMA_VERSION
                ),
            },
            qualified=model.qualified and _entry_validation_current(model),
            qualification_reasons=([] if model.qualified else ["entry_proof_gates_not_met"]),
        )
        self._register_skill_artifact(
            artifact,
            cohort_key,
            defer_tournament=defer_tournament,
        )

    def _skill_skip(self, family: str, reason: str) -> None:
        # Private training result only. Never write into a model or its proof.
        if self._training_output is not None:
            self._training_output.skips.setdefault(family, reason)

    def _publish_nonlinear_entry_artifact(
        self,
        *,
        linear_model: LearningModel,
        baseline_version: str,
        rows: list[tuple[LearningObservation, float]],
        resolved_count: int,
        training: list[tuple[LearningObservation, float]],
        validation: list[tuple[LearningObservation, float]],
        embargoed_count: int,
        coverage_metrics: dict[str, int] | None = None,
    ) -> ChallengerSkillArtifact | None:
        """Fit the predeclared nonlinear family and submit it to the same proof path."""

        risk_mode = linear_model.risk_mode
        configuration = linear_model.configuration_fingerprint
        if (
            risk_mode is None
            or not configuration
            or baseline_version not in LEARNABLE_BASELINE_VERSIONS
            or len(training) < XGBOOST_MINIMUM_TRAINING_SAMPLES
            or not validation
        ):
            self._skill_skip(
                "nonlinear_entry",
                "training_rows" if len(training) < XGBOOST_MINIMUM_TRAINING_SAMPLES else "context",
            )
            return None
        cohort_key = _challenger_cohort_key(
            risk_mode,
            configuration,
            baseline_version,
            FEATURE_SCHEMA_VERSION,
        )
        if cohort_key is None:
            self._skill_skip("nonlinear_entry", "context")
            return None
        training_matrix = [
            [float(observation.features[name]) for name in FEATURE_NAMES]
            for observation, _ in training
        ]
        payload = fit_xgboost(training_matrix, [outcome for _, outcome in training])
        if payload is None:
            self._skill_skip("nonlinear_entry", "fit_unavailable")
            return None
        booster = load_xgboost(payload)
        validation_matrix = [
            [float(observation.features[name]) for name in FEATURE_NAMES]
            for observation, _ in validation
        ]
        predictions = predict_xgboost(booster, validation_matrix)
        outcomes = [outcome for _, outcome in validation]
        learner_rmse = _rmse(predictions, outcomes)
        training_mean = fmean(outcome for _, outcome in training)
        naive_rmse = _rmse([training_mean] * len(outcomes), outcomes)
        baseline_predictions = [item.baseline_edge_index for item, _ in validation]
        learner_correlation = _correlation(predictions, outcomes)
        baseline_correlation = _correlation(baseline_predictions, outcomes)
        learner_top_mean = _top_mean(predictions, outcomes)
        baseline_top_mean = _top_mean(baseline_predictions, outcomes)
        support_parts = (linear_model.means, linear_model.scales, [0.0] * (len(FEATURE_NAMES) + 1))
        in_distribution = [
            _within_named_parts_support(support_parts, item.features, FEATURE_NAMES)
            for item, _ in validation
        ]
        in_distribution_fraction = sum(in_distribution) / len(in_distribution)
        primary_key = str(PRIMARY_HORIZON_SECONDS)
        validation_start = validation[0][0].created_at
        policy_evidence = self._policy_evidence(
            mode=risk_mode,
            configuration_fingerprint=configuration,
            baseline_version=baseline_version,
            not_before=validation_start,
        )
        policy_observed = [
            episode for episode in policy_evidence if primary_key in episode.checkpoints
        ]
        policy_resolved = [
            episode
            for episode in policy_observed
            if episode.checkpoints[primary_key].net_return is not None
        ]
        policy_predictions = predict_xgboost(
            booster,
            [
                [float(episode.features[name]) for name in FEATURE_NAMES]
                for episode in policy_resolved
            ],
        )
        policy_rows = [
            (
                episode,
                cast(float, episode.checkpoints[primary_key].net_return),
                prediction,
                _within_named_parts_support(support_parts, episode.features, FEATURE_NAMES),
            )
            for episode, prediction in zip(policy_resolved, policy_predictions, strict=True)
        ]
        policy_keep = [
            not supported or prediction - learner_rmse > 0
            for _, _, prediction, supported in policy_rows
        ]
        policy_deltas = [
            _bounded_policy_delta(outcome, keep=keep)
            for (_, outcome, _, _), keep in zip(policy_rows, policy_keep, strict=True)
        ]
        policy_supported_count = sum(supported for _, _, _, supported in policy_rows)
        policy_veto_count = len(policy_keep) - sum(policy_keep)
        policy_winner_veto_count = sum(
            not keep and outcome > 0
            for (_, outcome, _, _), keep in zip(policy_rows, policy_keep, strict=True)
        )
        policy_winner_veto_fraction = (
            policy_winner_veto_count / policy_veto_count if policy_veto_count else 0.0
        )
        policy_outcome_availability = (
            len(policy_rows) / len(policy_observed) if policy_observed else 0.0
        )
        policy_uplift_lower = _mean_lower_bound(policy_deltas, z_score=ENTRY_POLICY_Z_SCORE)
        outcome_availability = len(rows) / resolved_count if resolved_count else 0.0
        complexity_earned = bool(
            linear_model.validation_rmse > 0
            and learner_rmse <= linear_model.validation_rmse * (1 - NONLINEAR_COMPLEXITY_MARGIN)
        )
        qualified = bool(
            complexity_earned
            and outcome_availability >= self.coverage_policy.fraction
            and learner_rmse <= naive_rmse * (1 - ENTRY_MINIMUM_RMSE_RELATIVE_IMPROVEMENT)
            and learner_correlation >= max(0.10, baseline_correlation + 0.03)
            and learner_top_mean >= ENTRY_MINIMUM_TOP_RETURN
            and learner_top_mean >= baseline_top_mean + ENTRY_MINIMUM_TOP_UPLIFT
            and in_distribution_fraction >= ENTRY_MINIMUM_IN_DISTRIBUTION_FRACTION
            and len(policy_rows) >= ENTRY_MINIMUM_POLICY_SAMPLES
            and policy_outcome_availability >= self.coverage_policy.fraction
            and policy_supported_count >= ENTRY_MINIMUM_POLICY_SUPPORTED
            and policy_veto_count >= ENTRY_MINIMUM_POLICY_VETOES
            and policy_winner_veto_fraction <= ENTRY_MAXIMUM_WINNER_VETO_FRACTION
            and policy_uplift_lower is not None
            and policy_uplift_lower > ENTRY_MINIMUM_POLICY_UPLIFT
        )
        created_at = datetime.now(UTC)
        cohort_digest = _evidence_cohort_digest([*training, *validation])
        version = (
            f"{SKILL_ARTIFACT_VERSION_PREFIX}entry-xgboost-{risk_mode.value}-"
            f"{configuration}-{cohort_digest[:12]}-{int(created_at.timestamp())}"
        )
        parameters = {
            "means": list(linear_model.means),
            "scales": list(linear_model.scales),
            "policy_evidence_cohort": _policy_evidence_cohort(policy_observed),
        }
        artifact = ChallengerSkillArtifact(
            version=version,
            schema_version=CHALLENGER_SKILL_SCHEMA_VERSION,
            skill=ChallengerSkill.ENTRY,
            created_at=created_at,
            model_family=StatisticalModelFamily.XGBOOST,
            implementation_version=XGBOOST_IMPLEMENTATION_VERSION,
            recipe_version=XGBOOST_RECIPE_VERSION,
            hyperparameters={
                **XGBOOST_PARAMETERS,
                "rounds": XGBOOST_ROUNDS,
                "entry_validation_version": ENTRY_VALIDATION_VERSION,
            },
            training_seed=XGBOOST_TRAINING_SEED,
            training_cutoff_at=validation_start,
            evidence_cohort_digest=cohort_digest,
            payload_format="json",
            payload_digest=xgboost_payload_digest(payload),
            risk_mode=risk_mode,
            configuration_fingerprint=configuration,
            baseline_version=baseline_version,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            evidence_started_at=rows[0][0].created_at,
            evidence_ended_at=rows[-1][0].created_at,
            outcomes_seen=self.outcomes_seen,
            sample_count=len(rows),
            training_count=len(training),
            validation_count=len(validation),
            embargoed_count=embargoed_count,
            feature_names=list(FEATURE_NAMES),
            parameters=parameters,
            metrics={
                **(coverage_metrics or {}),
                "validation_rmse": learner_rmse,
                "linear_validation_rmse": linear_model.validation_rmse,
                "complexity_earned": complexity_earned,
                "naive_rmse": naive_rmse,
                "rank_fit": learner_correlation,
                "baseline_rank_fit": baseline_correlation,
                "top_return": learner_top_mean,
                "baseline_top_return": baseline_top_mean,
                "top_uplift": learner_top_mean - baseline_top_mean,
                "outcome_availability": outcome_availability,
                "in_distribution_fraction": in_distribution_fraction,
                "policy_samples": len(policy_rows),
                "policy_observed": len(policy_observed),
                "policy_outcome_availability": policy_outcome_availability,
                "policy_supported": policy_supported_count,
                "policy_vetoes": policy_veto_count,
                "policy_winner_vetoes": policy_winner_veto_count,
                "policy_winner_veto_fraction": policy_winner_veto_fraction,
                "policy_mean_uplift": fmean(policy_deltas) if policy_deltas else None,
                "policy_uplift_lower": policy_uplift_lower,
                "evidence_schema_current": True,
            },
            qualified=qualified,
            qualification_reasons=([] if qualified else ["entry_nonlinear_proof_gates_not_met"]),
        )
        self._register_skill_artifact(
            artifact,
            cohort_key,
            payload=payload,
            defer_tournament=True,
        )
        self._cache_nonlinear_model(artifact.version, booster)
        return artifact

    def _publish_manipulation_artifact(
        self,
        *,
        risk_mode: RiskMode,
        configuration_fingerprint: str | None,
        baseline_version: str,
        rows: list[tuple[LearningObservation, float]],
        training: list[tuple[LearningObservation, float]],
        validation: list[tuple[LearningObservation, float]],
        resolved_count: int,
        embargoed_count: int,
        coverage_metrics: dict[str, int] | None = None,
    ) -> None:
        if (
            not configuration_fingerprint
            or baseline_version not in LEARNABLE_BASELINE_VERSIONS
            or not training
            or not validation
        ):
            self._skill_skip("manipulation", "context_or_split")
            return
        cohort_key = _challenger_cohort_key(
            risk_mode,
            configuration_fingerprint,
            baseline_version,
            FEATURE_SCHEMA_VERSION,
        )
        fitted = _fit(training, feature_names=MANIPULATION_FEATURE_NAMES)
        if cohort_key is None or fitted is None:
            self._skill_skip("manipulation", "context" if cohort_key is None else "fit_unavailable")
            return
        predictions = [
            _predict_named_parts(fitted, item.features, MANIPULATION_FEATURE_NAMES)
            for item, _ in validation
        ]
        outcomes = [outcome for _, outcome in validation]
        rmse = _rmse(predictions, outcomes)
        naive_mean = fmean(outcome for _, outcome in training)
        naive_rmse = _rmse([naive_mean] * len(outcomes), outcomes)
        in_distribution = [
            _within_named_parts_support(fitted, item.features, MANIPULATION_FEATURE_NAMES)
            for item, _ in validation
        ]
        primary_key = str(PRIMARY_HORIZON_SECONDS)
        policy_evidence = self._policy_evidence(
            mode=risk_mode,
            configuration_fingerprint=configuration_fingerprint,
            baseline_version=baseline_version,
            not_before=validation[0][0].created_at,
        )
        policy_observed = [
            episode for episode in policy_evidence if primary_key in episode.checkpoints
        ]
        policy_rows: list[tuple[LearningEvidenceEpisode, float, float, bool]] = []
        for episode in policy_observed:
            outcome = episode.checkpoints[primary_key].net_return
            if outcome is None:
                continue
            policy_rows.append(
                (
                    episode,
                    outcome,
                    _predict_named_parts(fitted, episode.features, MANIPULATION_FEATURE_NAMES),
                    _within_named_parts_support(
                        fitted,
                        episode.features,
                        MANIPULATION_FEATURE_NAMES,
                    ),
                )
            )
        policy_keep = [
            not supported or prediction - rmse > 0 for _, _, prediction, supported in policy_rows
        ]
        policy_deltas = [
            _bounded_policy_delta(float(outcome), keep=keep)
            for (_, outcome, _, _), keep in zip(policy_rows, policy_keep, strict=True)
        ]
        policy_supported = sum(supported for _, _, _, supported in policy_rows)
        policy_vetoes = len(policy_keep) - sum(policy_keep)
        winner_vetoes = sum(
            not keep and float(outcome) > 0
            for (_, outcome, _, _), keep in zip(policy_rows, policy_keep, strict=True)
        )
        uplift_lower = _mean_lower_bound(policy_deltas, z_score=ENTRY_POLICY_Z_SCORE)
        in_distribution_fraction = sum(in_distribution) / len(in_distribution)
        outcome_availability = len(rows) / resolved_count if resolved_count else 0.0
        policy_availability = len(policy_rows) / len(policy_observed) if policy_observed else 0.0
        winner_veto_fraction = winner_vetoes / policy_vetoes if policy_vetoes else 0.0
        qualified = bool(
            outcome_availability >= self.coverage_policy.fraction
            and in_distribution_fraction >= MANIPULATION_MINIMUM_IN_DISTRIBUTION_FRACTION
            and len(policy_rows) >= ENTRY_MINIMUM_POLICY_SAMPLES
            and policy_availability >= self.coverage_policy.fraction
            and policy_supported >= ENTRY_MINIMUM_POLICY_SUPPORTED
            and policy_vetoes >= ENTRY_MINIMUM_POLICY_VETOES
            and uplift_lower is not None
            and uplift_lower > 0
            and winner_veto_fraction <= MANIPULATION_MAXIMUM_WINNER_VETO_FRACTION
        )
        means, scales, coefficients = fitted
        parameters = {
            "means": means,
            "scales": scales,
            "coefficients": coefficients,
        }
        artifact = ChallengerSkillArtifact(
            version=(
                f"{SKILL_ARTIFACT_VERSION_PREFIX}manipulation-{risk_mode.value}-"
                f"{configuration_fingerprint}-{self.outcomes_seen}-"
                f"{int(datetime.now(UTC).timestamp())}"
            ),
            schema_version=CHALLENGER_SKILL_SCHEMA_VERSION,
            skill=ChallengerSkill.MANIPULATION,
            model_family=StatisticalModelFamily.LINEAR,
            implementation_version=LINEAR_IMPLEMENTATION_VERSION,
            recipe_version=LINEAR_RECIPE_VERSION,
            hyperparameters={
                "intercept_ridge": 1e-6,
                "feature_ridge": 2.0,
                "recency_half_life_rows": 500,
            },
            training_seed=LINEAR_TRAINING_SEED,
            training_cutoff_at=validation[0][0].created_at,
            evidence_cohort_digest=_evidence_cohort_digest([*training, *validation]),
            payload_format="inline",
            payload_digest=_stable_digest(parameters),
            risk_mode=risk_mode,
            configuration_fingerprint=configuration_fingerprint,
            baseline_version=baseline_version,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            evidence_started_at=rows[0][0].created_at,
            evidence_ended_at=rows[-1][0].created_at,
            outcomes_seen=self.outcomes_seen,
            sample_count=len(rows),
            training_count=len(training),
            validation_count=len(validation),
            embargoed_count=embargoed_count,
            feature_names=list(MANIPULATION_FEATURE_NAMES),
            parameters=parameters,
            metrics={
                **(coverage_metrics or {}),
                "validation_rmse": rmse,
                "naive_rmse": naive_rmse,
                "outcome_availability": outcome_availability,
                "in_distribution_fraction": in_distribution_fraction,
                "policy_samples": len(policy_rows),
                "policy_observed": len(policy_observed),
                "policy_outcome_availability": policy_availability,
                "policy_supported": policy_supported,
                "policy_vetoes": policy_vetoes,
                "policy_winner_vetoes": winner_vetoes,
                "policy_winner_veto_fraction": winner_veto_fraction,
                "policy_mean_uplift": fmean(policy_deltas) if policy_deltas else None,
                "policy_uplift_lower": uplift_lower,
            },
            qualified=qualified,
            qualification_reasons=([] if qualified else ["manipulation_proof_gates_not_met"]),
        )
        self._register_skill_artifact(artifact, cohort_key)

    def _publish_sizing_artifact(
        self,
        *,
        risk_mode: RiskMode,
        configuration_fingerprint: str | None,
        baseline_version: str,
        rows: list[tuple[LearningObservation, float]] | None = None,
        training: list[tuple[LearningObservation, float]] | None = None,
        validation: list[tuple[LearningObservation, float]] | None = None,
        embargoed_count: int = 0,
    ) -> None:
        if not configuration_fingerprint or baseline_version not in LEARNABLE_BASELINE_VERSIONS:
            self._skill_skip("sizing", "context")
            return
        cohort_key = _challenger_cohort_key(
            risk_mode,
            configuration_fingerprint,
            baseline_version,
            FEATURE_SCHEMA_VERSION,
        )
        evidence = self._policy_evidence(
            mode=risk_mode,
            configuration_fingerprint=configuration_fingerprint,
            baseline_version=baseline_version,
        )
        if len(evidence) < MINIMUM_TRAINING_SAMPLES:
            self._skill_skip("sizing", "policy_rows")
            return
        progress = self._policy_progress(
            ChallengerSkill.SIZING,
            evidence,
            risk_mode,
            configuration_fingerprint,
            respect_interval=self._training_output is not None,
        )
        if progress is None:
            enough = (
                sum(str(PRIMARY_HORIZON_SECONDS) in row.checkpoints for row in evidence)
                >= MINIMUM_FIT_SAMPLES
            )
            self._skill_skip("sizing", "readiness_interval" if enough else "usable_targets")
            return
        evidence_validation_count = max(MINIMUM_VALIDATION_SAMPLES, len(evidence) // 3)
        raw_training_evidence = evidence[:-evidence_validation_count]
        validation_evidence = evidence[-evidence_validation_count:]
        validation_start = validation_evidence[0].entry_at
        training_evidence = [
            episode
            for episode in raw_training_evidence
            if (checkpoint := episode.checkpoints.get(str(PRIMARY_HORIZON_SECONDS))) is not None
            and checkpoint.observed_at <= validation_start
        ]
        training_targets = [
            (episode, target)
            for episode in training_evidence
            if (target := _best_size_multiplier(episode)) is not None
        ]
        fitted = (
            _fit(training_targets, feature_names=SIZING_FEATURE_NAMES)
            if len(training_targets) >= MINIMUM_FIT_SAMPLES
            else None
        )
        if cohort_key is None or len(training_targets) < MINIMUM_FIT_SAMPLES or fitted is None:
            self._skill_skip(
                "sizing",
                "context"
                if cohort_key is None
                else "usable_targets"
                if len(training_targets) < MINIMUM_FIT_SAMPLES
                else "fit_unavailable",
            )
            return
        policy_rows: list[tuple[LearningEvidenceEpisode, float, float, bool]] = []
        in_distribution_count = 0
        for episode in validation_evidence:
            supported = _within_named_parts_support(fitted, episode.features, SIZING_FEATURE_NAMES)
            in_distribution_count += int(supported)
            predicted = _predict_named_parts(fitted, episode.features, SIZING_FEATURE_NAMES)
            selected = _nearest_size_multiplier(predicted) if supported else 1.0
            selected_value = _size_trial_value(episode, selected)
            baseline_value = _size_trial_value(episode, 1.0)
            if selected_value is None or baseline_value is None:
                continue
            policy_rows.append((episode, selected_value, baseline_value, supported))
        policy_deltas = [
            max(-1.0, min(1.0, selected - baseline)) for _, selected, baseline, _ in policy_rows
        ]
        changes = sum(
            _nearest_size_multiplier(
                _predict_named_parts(fitted, episode.features, SIZING_FEATURE_NAMES)
            )
            != 1.0
            for episode, _, _, supported in policy_rows
            if supported
        )
        harm_count = sum(delta < 0 for delta in policy_deltas)
        harm_fraction = harm_count / len(policy_deltas) if policy_deltas else 0.0
        availability = len(policy_rows) / len(validation_evidence) if validation_evidence else 0.0
        in_distribution_fraction = (
            in_distribution_count / len(validation_evidence) if validation_evidence else 0.0
        )
        uplift_lower = _mean_lower_bound(policy_deltas, z_score=ENTRY_POLICY_Z_SCORE)
        qualified = bool(
            len(policy_rows) >= ENTRY_MINIMUM_POLICY_SAMPLES
            and availability >= self.coverage_policy.fraction
            and in_distribution_fraction >= MANIPULATION_MINIMUM_IN_DISTRIBUTION_FRACTION
            and changes >= SIZING_MINIMUM_POLICY_CHANGES
            and uplift_lower is not None
            and uplift_lower > 0
            and harm_fraction <= SIZING_MAXIMUM_HARM_FRACTION
        )
        means, scales, coefficients = fitted
        parameters = {
            "means": means,
            "scales": scales,
            "coefficients": coefficients,
            "multipliers": list(SIZING_MULTIPLIERS),
        }
        artifact = ChallengerSkillArtifact(
            version=(
                f"{SKILL_ARTIFACT_VERSION_PREFIX}sizing-{risk_mode.value}-"
                f"{configuration_fingerprint}-{self.outcomes_seen}-"
                f"{progress['policy_through_us']}-{progress['policy_at_cutoff']}"
            ),
            schema_version=CHALLENGER_SKILL_SCHEMA_VERSION,
            skill=ChallengerSkill.SIZING,
            model_family=StatisticalModelFamily.LINEAR,
            implementation_version=LINEAR_IMPLEMENTATION_VERSION,
            recipe_version=LINEAR_RECIPE_VERSION,
            hyperparameters={
                "intercept_ridge": 1e-6,
                "feature_ridge": 2.0,
                "recency_half_life_rows": 500,
            },
            training_seed=LINEAR_TRAINING_SEED,
            training_cutoff_at=validation_start,
            evidence_cohort_digest=_evidence_cohort_digest(training_targets),
            payload_format="inline",
            payload_digest=_stable_digest(parameters),
            risk_mode=risk_mode,
            configuration_fingerprint=configuration_fingerprint,
            baseline_version=baseline_version,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            evidence_started_at=evidence[0].entry_at,
            evidence_ended_at=evidence[-1].entry_at,
            outcomes_seen=self.outcomes_seen,
            sample_count=len(evidence),
            training_count=len(training_targets),
            validation_count=len(validation_evidence),
            embargoed_count=len(raw_training_evidence) - len(training_evidence),
            feature_names=list(SIZING_FEATURE_NAMES),
            parameters=parameters,
            metrics={
                **progress,
                "policy_samples": len(policy_rows),
                "policy_changes": changes,
                "outcome_availability": availability,
                "in_distribution_fraction": in_distribution_fraction,
                "mean_uplift": fmean(policy_deltas) if policy_deltas else None,
                "uplift_lower_bound": uplift_lower,
                "harm_count": harm_count,
                "harm_fraction": harm_fraction,
            },
            qualified=qualified,
            qualification_reasons=[] if qualified else ["sizing_proof_gates_not_met"],
        )
        self._register_skill_artifact(artifact, cohort_key)

    def _publish_exit_artifact(
        self,
        *,
        risk_mode: RiskMode,
        configuration_fingerprint: str | None,
        baseline_version: str,
    ) -> None:
        if not configuration_fingerprint or baseline_version not in LEARNABLE_BASELINE_VERSIONS:
            self._skill_skip("exit", "context")
            return
        cohort_key = _challenger_cohort_key(
            risk_mode,
            configuration_fingerprint,
            baseline_version,
            FEATURE_SCHEMA_VERSION,
        )
        if cohort_key is None:
            self._skill_skip("exit", "context")
            return
        baseline_horizon = RISK_LIMITS[risk_mode].max_hold_seconds
        candidates = tuple(
            horizon for horizon in LEARNING_HORIZONS_SECONDS if horizon <= baseline_horizon
        )
        evidence = [
            episode
            for episode in self._policy_evidence(
                mode=risk_mode,
                configuration_fingerprint=configuration_fingerprint,
                baseline_version=baseline_version,
            )
            if all(str(horizon) in episode.checkpoints for horizon in candidates)
        ][-HOLD_TIMING_WINDOW_OBSERVATIONS:]
        if len(evidence) < HOLD_TIMING_MINIMUM_SAMPLES:
            self._skill_skip("exit", "complete_horizons")
            return
        progress = self._policy_progress(
            ChallengerSkill.EXIT,
            evidence,
            risk_mode,
            configuration_fingerprint,
            respect_interval=self._training_output is not None,
        )
        if progress is None:
            self._skill_skip("exit", "readiness_interval")
            return
        validation_count = max(MINIMUM_VALIDATION_SAMPLES, len(evidence) // 3)
        raw_training = evidence[:-validation_count]
        validation = evidence[-validation_count:]
        validation_start = validation[0].entry_at
        training = [
            episode
            for episode in raw_training
            if all(
                episode.checkpoints[str(horizon)].observed_at <= validation_start
                for horizon in candidates
            )
        ]
        if len(training) < MINIMUM_FIT_SAMPLES:
            self._skill_skip("exit", "embargo")
            return
        training_utilities = {
            horizon: _mean_horizon_utility(training, horizon) for horizon in candidates
        }
        selected = max(
            candidates,
            key=lambda horizon: (
                training_utilities[horizon],
                horizon == baseline_horizon,
            ),
        )
        validation_deltas = [
            _checkpoint_utility(observation, selected)
            - _checkpoint_utility(observation, baseline_horizon)
            for observation in validation
        ]
        uplift_lower = _mean_lower_bound(validation_deltas, z_score=HOLD_TIMING_Z_SCORE)
        availability = sum(
            observation.checkpoints[str(selected)].net_return is not None
            and observation.checkpoints[str(baseline_horizon)].net_return is not None
            for observation in validation
        ) / len(validation)
        qualified = bool(
            selected < baseline_horizon
            and training_utilities[selected]
            >= training_utilities[baseline_horizon] + HOLD_TIMING_MINIMUM_UPLIFT
            and uplift_lower is not None
            and uplift_lower >= HOLD_TIMING_MINIMUM_UPLIFT
            and availability >= self.coverage_policy.fraction
        )
        parameters = {
            "selected_horizon_seconds": selected,
            "baseline_horizon_seconds": baseline_horizon,
            "hard_max_hold_seconds": RISK_LIMITS[risk_mode].hard_max_hold_seconds,
        }
        artifact = ChallengerSkillArtifact(
            version=(
                f"{SKILL_ARTIFACT_VERSION_PREFIX}exit-{risk_mode.value}-"
                f"{configuration_fingerprint}-{self.outcomes_seen}-"
                f"{progress['policy_through_us']}-{progress['policy_at_cutoff']}"
            ),
            schema_version=CHALLENGER_SKILL_SCHEMA_VERSION,
            skill=ChallengerSkill.EXIT,
            model_family=StatisticalModelFamily.DETERMINISTIC,
            implementation_version="bounded-horizon-selector-v1",
            recipe_version="exit-horizon-v1",
            training_seed=0,
            training_cutoff_at=validation_start,
            evidence_cohort_digest=_stable_digest(
                [
                    {
                        "episode_id": episode.episode_id,
                        "mint": episode.mint,
                        "entry_at": episode.entry_at.isoformat(),
                    }
                    for episode in [*training, *validation]
                ]
            ),
            payload_format="inline",
            payload_digest=_stable_digest(parameters),
            risk_mode=risk_mode,
            configuration_fingerprint=configuration_fingerprint,
            baseline_version=baseline_version,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            evidence_started_at=evidence[0].entry_at,
            evidence_ended_at=evidence[-1].entry_at,
            outcomes_seen=self.outcomes_seen,
            sample_count=len(evidence),
            training_count=len(training),
            validation_count=len(validation),
            embargoed_count=len(raw_training) - len(training),
            parameters=parameters,
            metrics={
                **progress,
                "selected_training_utility": training_utilities[selected],
                "baseline_training_utility": training_utilities[baseline_horizon],
                "selected_validation_utility": _mean_horizon_utility(validation, selected),
                "baseline_validation_utility": _mean_horizon_utility(validation, baseline_horizon),
                "validation_uplift_lower_bound": uplift_lower,
                "validation_availability_fraction": availability,
            },
            qualified=qualified,
            qualification_reasons=[] if qualified else ["exit_proof_gates_not_met"],
        )
        self._register_skill_artifact(artifact, cohort_key)
        self._publish_contextual_exit(artifact, cohort_key, training, validation)

    def _publish_contextual_exit(
        self,
        reference: ChallengerSkillArtifact,
        cohort_key: str,
        training: list[LearningEvidenceEpisode],
        validation: list[LearningEvidenceEpisode],
    ) -> None:
        """One predeclared small family, compared on the fixed selector's exact cohort.

        Unknown markets may not train a return regression, but remain in the validation
        denominator. No validation outcome chooses features, ridge strength or horizons.
        """
        baseline = RISK_LIMITS[reference.risk_mode].max_hold_seconds
        horizons = tuple(h for h in LEARNING_HORIZONS_SECONDS if h <= baseline)
        models: dict[str, Any] = {}
        for horizon in horizons:
            rows: list[tuple[LearningObservation | LearningEvidenceEpisode, float]] = [
                (row, value)
                for row in training
                if all(
                    name in row.features and math.isfinite(row.features[name])
                    for name in exit_context.FEATURES
                )
                and (value := row.checkpoints[str(horizon)].net_return) is not None
            ]
            if len(rows) < MINIMUM_FIT_SAMPLES:
                self._skill_skip("contextual_exit", f"usable_{horizon}")
                return
            parts = _fit(rows, feature_names=exit_context.FEATURES)
            if parts is None:
                self._skill_skip("contextual_exit", f"fit_{horizon}")
                return
            models[str(horizon)] = dict(
                zip(("means", "scales", "coefficients"), parts, strict=True)
            )
        parameters = {"baseline_horizon_seconds": baseline, "models": models}
        artifact = reference.model_copy(
            update={
                "version": reference.version + "-context",
                "created_at": datetime.now(UTC),
                "model_family": StatisticalModelFamily.LINEAR,
                "implementation_version": exit_context.IMPLEMENTATION,
                "recipe_version": exit_context.RECIPE,
                "feature_names": list(exit_context.FEATURES),
                "parameters": parameters,
                "payload_digest": _stable_digest(parameters),
                "hyperparameters": {
                    "ridge": 2.0,
                    "target_min": -1.0,
                    "target_max": 3.0,
                    "minimum_predicted_edge": exit_context.MINIMUM_PREDICTED_EDGE,
                },
                "qualified": False,
            }
        )
        policy = exit_context.load_policy(artifact)
        if policy is None:
            return
        reference_horizon = int(reference.parameters["selected_horizon_seconds"])
        deltas: list[float] = []
        reference_deltas: list[float] = []
        supported = changed = 0
        for row in validation:
            selected, in_support = policy.select(row.features)
            supported += in_support
            changed += selected != baseline
            actual = row.checkpoints[str(selected)].net_return
            original = row.checkpoints[str(baseline)].net_return
            fixed = row.checkpoints[str(reference_horizon)].net_return
            if actual is not None and original is not None:
                deltas.append(actual - original)
            if actual is not None and fixed is not None:
                reference_deltas.append(actual - fixed)
        training_deltas = []
        for row in training:
            selected, _ = policy.select(row.features)
            actual = row.checkpoints[str(selected)].net_return
            original = row.checkpoints[str(baseline)].net_return
            if actual is not None and original is not None:
                training_deltas.append(actual - original)
        availability = len(deltas) / len(validation)
        reference_availability = len(reference_deltas) / len(validation)
        lower = _mean_lower_bound(deltas, z_score=HOLD_TIMING_Z_SCORE)
        reference_lower = _mean_lower_bound(reference_deltas, z_score=HOLD_TIMING_Z_SCORE)
        familiar = supported / len(validation)
        harm = sum(delta < 0 for delta in deltas) / len(deltas) if deltas else 1.0
        checks = {
            "contextual_training_value": bool(training_deltas)
            and fmean(training_deltas) >= HOLD_TIMING_MINIMUM_UPLIFT,
            "contextual_usable_outcomes": len(deltas) >= MINIMUM_VALIDATION_SAMPLES,
            "contextual_coverage": availability >= self.coverage_policy.fraction,
            "contextual_advantage": lower is not None and lower >= HOLD_TIMING_MINIMUM_UPLIFT,
            "contextual_reference_coverage": reference_availability
            >= self.coverage_policy.fraction,
            "contextual_reference_advantage": reference_lower is not None
            and reference_lower >= HOLD_TIMING_MINIMUM_UPLIFT,
            "contextual_familiar_evidence": familiar >= 0.90,
            "contextual_changed_cases": changed >= 5,
            "contextual_harm": harm <= SIZING_MAXIMUM_HARM_FRACTION,
        }
        artifact.metrics = {
            "validation_availability_fraction": availability,
            "validation_uplift_lower_bound": lower,
            "reference_availability_fraction": reference_availability,
            "reference_uplift_lower_bound": reference_lower,
            "in_distribution_fraction": familiar,
            "policy_changes": changed,
            "harm_fraction": harm,
            "usable_validation_count": len(deltas),
            "selected_training_uplift": fmean(training_deltas) if training_deltas else None,
        }
        artifact.qualified = all(checks.values())
        artifact.qualification_reasons = [name for name, passed in checks.items() if not passed]
        self._register_skill_artifact(artifact, cohort_key)

    def _register_skill_artifact(
        self,
        artifact: ChallengerSkillArtifact,
        cohort_key: str,
        *,
        payload: bytes | None = None,
        defer_tournament: bool = False,
    ) -> None:
        if (
            not coverage_policy.is_coach(artifact)
            and self.coverage_policy.revision
            and not coverage_policy.POLICY_KEYS.intersection(artifact.hyperparameters)
        ):
            artifact.hyperparameters.update(self.coverage_policy.metadata())
            fresh = self.coverage_policy.fresh(artifact.training_cutoff_at)
            artifact.hyperparameters["coverage_fresh_validation"] = fresh
            if not fresh or self.coverage_policy_error is not None:
                artifact.qualified = False
                artifact.qualification_reasons.append("coverage_requirement_needs_fresh_validation")
        if artifact.model_family == StatisticalModelFamily.XGBOOST and payload is None:
            raise ValueError("XGBoost challenger artifact requires its verified payload")
        if artifact.model_family != StatisticalModelFamily.XGBOOST and payload is not None:
            raise ValueError("inline challenger artifact cannot carry an external payload")
        if self._training_output is not None:
            self._training_output.artifacts.append(
                (artifact.model_copy(deep=True), cohort_key, payload)
            )
            self.skill_artifacts[artifact.version] = artifact
            return
        if payload is None:
            self.database.save_challenger_artifact(artifact)
        else:
            self.database.save_challenger_artifact_with_payload(artifact, payload)
        self.skill_artifacts[artifact.version] = artifact
        key = (cohort_key, artifact.skill)
        state = self.skill_states.get(key) or ChallengerSkillState(
            cohort_key=cohort_key,
            skill=artifact.skill,
            risk_mode=artifact.risk_mode,
            configuration_fingerprint=artifact.configuration_fingerprint,
            baseline_version=artifact.baseline_version,
            feature_schema_version=artifact.feature_schema_version,
        )
        state.latest_candidate_version = artifact.version
        if self._skill_eligible(artifact) and not self._redundant_exit_candidate(state, artifact):
            # Retain one waiting native generation per family and one Coach proposal. Newer
            # immutable cutoff and supersedes an untested older one; the active tournament is never
            # replaced. This bounds backlog without letting job completion order crown a winner.
            state.pending_versions = [
                version
                for version in state.pending_versions
                if version in self.skill_artifacts
                and version not in {state.testing_version, state.champion_version}
                and (
                    (self.skill_artifacts[version].schema_version == "challenger-skill-coach-v1")
                    != (artifact.schema_version == "challenger-skill-coach-v1")
                    or (
                        artifact.schema_version != "challenger-skill-coach-v1"
                        and self.skill_artifacts[version].model_family != artifact.model_family
                    )
                )
            ]
            if artifact.version not in {
                state.testing_version,
                state.champion_version,
                *state.rejected_versions,
            }:
                state.pending_versions.append(artifact.version)
            state.pending_versions = state.pending_versions[-MAX_PENDING_CHALLENGERS:]
            if not defer_tournament:
                self._start_next_skill_tournament(state)
        state.updated_at = datetime.now(UTC)
        self.skill_states[key] = state
        self.database.save_challenger_skill_state(state)

    def _redundant_exit_candidate(
        self, state: ChallengerSkillState, candidate: ChallengerSkillArtifact
    ) -> bool:
        champion = self.skill_artifacts.get(state.champion_version or "")
        if (
            champion is None
            or not champion.qualified
            or not candidate.qualified
            or candidate.skill != ChallengerSkill.EXIT
            or candidate.model_family != StatisticalModelFamily.DETERMINISTIC
            or candidate.schema_version != CHALLENGER_SKILL_SCHEMA_VERSION
            or candidate.implementation_version != "bounded-horizon-selector-v1"
            or candidate.recipe_version != "exit-horizon-v1"
            or candidate.payload_format != "inline"
            or candidate.dependency_versions
            or _bounded_exit_horizon(candidate) is None
            or candidate.payload_digest != _stable_digest(candidate.parameters)
            or (
                state.suspended_version == champion.version
                and state.suspension_reason not in {"degraded", "unverifiable"}
            )
        ):
            return False

        def same_recipe(item: ChallengerSkillArtifact) -> dict[str, Any]:
            return {
                key: value
                for key, value in item.hyperparameters.items()
                if key not in coverage_policy.POLICY_KEYS | {"coverage_fresh_validation"}
            }

        return same_recipe(candidate) == same_recipe(champion) and all(
            getattr(candidate, field) == getattr(champion, field)
            for field in (
                "skill",
                "schema_version",
                "model_family",
                "implementation_version",
                "recipe_version",
                "payload_format",
                "payload_digest",
                "risk_mode",
                "configuration_fingerprint",
                "baseline_version",
                "feature_schema_version",
                "feature_names",
                "parameters",
                "dependency_versions",
            )
        )

    def _preferred_pending_version(self, state: ChallengerSkillState) -> str | None:
        def metric(
            artifact: ChallengerSkillArtifact,
            name: str,
            default: float,
        ) -> float:
            raw = artifact.metrics.get(name)
            if isinstance(raw, bool) or not isinstance(raw, int | float):
                return default
            value = float(raw)
            return value if math.isfinite(value) else default

        candidates = [
            self.skill_artifacts[version]
            for version in state.pending_versions
            if version in self.skill_artifacts
            and self._skill_eligible(self.skill_artifacts[version])
            and (
                state.skill != ChallengerSkill.EXIT
                or _exit_artifact_available(self.skill_artifacts[version])
            )
            and (
                self.skill_artifacts[version].model_family != StatisticalModelFamily.XGBOOST
                or self._load_nonlinear_artifact(self.skill_artifacts[version]) is not None
            )
            and version not in state.rejected_versions
            and version != state.champion_version
        ]
        if not candidates:
            return None

        # Scores from different populations are not comparable. Serve the oldest waiting
        # cohort; its eventual replacement still needs the existing common-forward battle.
        oldest = min(candidates, key=lambda item: (item.created_at, item.version))
        if not oldest.evidence_cohort_digest or oldest.training_cutoff_at is None:
            return oldest.version
        candidates = [
            item
            for item in candidates
            if coverage_policy.artifact_minimum(item) == coverage_policy.artifact_minimum(oldest)
            and item.hyperparameters.get("coverage_revision", 0)
            == oldest.hyperparameters.get("coverage_revision", 0)
            and item.evidence_cohort_digest == oldest.evidence_cohort_digest
            and item.training_cutoff_at == oldest.training_cutoff_at
            and item.training_count == oldest.training_count
            and item.validation_count == oldest.validation_count
            and item.feature_names == oldest.feature_names
        ]

        best_linear = max(
            (item for item in candidates if item.model_family == StatisticalModelFamily.LINEAR),
            key=lambda item: (item.created_at, item.version),
            default=None,
        )
        best_nonlinear = max(
            (item for item in candidates if item.model_family == StatisticalModelFamily.XGBOOST),
            key=lambda item: (item.created_at, item.version),
            default=None,
        )
        if best_linear is not None and best_nonlinear is not None:
            linear_policy_cohort = best_linear.parameters.get("policy_evidence_cohort")
            if (
                not isinstance(linear_policy_cohort, str)
                or not linear_policy_cohort.startswith("v1:")
                or linear_policy_cohort != best_nonlinear.parameters.get("policy_evidence_cohort")
            ):
                # Legacy artifacts cannot reconstruct a historical Policy population from today's
                # journal. Preserve them and use waiting order, never manufacture provenance.
                return oldest.version
            linear_rmse = metric(best_linear, "validation_rmse", math.inf)
            nonlinear_rmse = metric(best_nonlinear, "validation_rmse", math.inf)
            linear_lower = metric(best_linear, "policy_uplift_lower", -math.inf)
            nonlinear_lower = metric(best_nonlinear, "policy_uplift_lower", -math.inf)
            if (
                0 < linear_rmse < math.inf
                and nonlinear_rmse <= linear_rmse * (1 - NONLINEAR_COMPLEXITY_MARGIN)
                and nonlinear_lower >= linear_lower
            ):
                return best_nonlinear.version
            return best_linear.version
        return oldest.version

    def _start_next_skill_tournament(self, state: ChallengerSkillState) -> None:
        if state.testing_version is not None:
            return
        if state.champion_version is not None:
            champion = self.skill_artifacts.get(state.champion_version)
            if (
                champion is None
                or (
                    champion.skill == ChallengerSkill.EXIT
                    and not _exit_artifact_available(champion)
                )
                or (
                    champion.model_family == StatisticalModelFamily.XGBOOST
                    and self._load_nonlinear_artifact(champion) is None
                )
            ):
                state.suspended_version = state.champion_version
                state.suspension_reason = "tournament_artifact_unavailable"
                state.suspended_at = datetime.now(UTC)
                return
        state.pending_versions = [
            version
            for version in state.pending_versions
            if version not in self.skill_artifacts
            or not self._redundant_exit_candidate(state, self.skill_artifacts[version])
        ]
        selected = self._preferred_pending_version(state)
        if selected is None:
            return
        state.pending_versions = [
            version for version in state.pending_versions if version != selected
        ]
        if state.champion_version is None:
            artifact = self.skill_artifacts[selected]
            state.champion_version = selected
            state.last_tournament = {
                "result": "first_champion",
                "candidate_version": selected,
                "common_usable_count": 0,
                "selection": "held_out_proof_with_same_cohort_complexity_preference",
            }
            self._append_champion_event(
                state,
                kind="first_champion",
                candidate_version=selected,
                previous_champion_version=None,
                champion_version=selected,
                occurred_at=artifact.created_at,
            )
            # A second family from the same cutoff must still earn a promotion on new common-forward
            # outcomes; selecting a founder never spends those future receipts in advance.
            selected = self._preferred_pending_version(state)
            if selected is None:
                return
            state.pending_versions = [
                version for version in state.pending_versions if version != selected
            ]
        candidate = self.skill_artifacts[selected]
        champion = self.skill_artifacts[state.champion_version]
        tournament_policy = self._coverage_receipt(
            candidate,
            floor=0.70 if coverage_policy.is_coach(champion) else 0.0,
            prospective=True,
        )
        state.testing_version = selected
        state.common_forward_count = 0
        state.last_tournament = {
            **tournament_policy,
            "result": "collecting",
            "candidate_version": selected,
            "champion_version": state.champion_version,
            "common_usable_count": 0,
            **(
                {"action_scoring": VETO_SCORING_VERSION}
                if state.skill in {ChallengerSkill.ENTRY, ChallengerSkill.MANIPULATION}
                else {}
            ),
        }
        start_replay(
            state,
            TOURNAMENT_MINIMUM_COMMON_OUTCOMES,
            coverage_policy.saved_minimum(state.last_tournament),
        )
        record_replay(
            state,
            TOURNAMENT_MINIMUM_COMMON_OUTCOMES,
            coverage_policy.saved_minimum(state.last_tournament),
        )

    def seed_coach_candidate(
        self,
        hypothesis: CoachHypothesis,
    ) -> tuple[str | None, str]:
        """Hand one supported Coach policy to the normal Challenger tournament path."""

        if (
            hypothesis.state != CoachExperimentState.PROMISING
            or hypothesis.contribution_state not in {"ready", "waiting_for_champion"}
            or hypothesis.baseline_version not in LEARNABLE_BASELINE_VERSIONS
            or hypothesis.feature_schema_version != FEATURE_SCHEMA_VERSION
            or hypothesis.risk_mode != self.current_risk_mode
            or hypothesis.configuration_fingerprint != self.configuration_fingerprint()
            or hypothesis.dependency_versions != self.active_skill_versions
            or not _coach_policy_is_allowlisted(hypothesis)
        ):
            return None, "coach_context_stale"
        cohort_key = _challenger_cohort_key(
            hypothesis.risk_mode,
            hypothesis.configuration_fingerprint,
            hypothesis.baseline_version,
            hypothesis.feature_schema_version,
        )
        if cohort_key is None:
            return None, "coach_context_unavailable"
        state = self.skill_states.get((cohort_key, hypothesis.skill))
        if state is None or state.champion_version is None:
            return None, "waiting_for_champion"
        version = (
            f"{SKILL_ARTIFACT_VERSION_PREFIX}coach-{hypothesis.skill.value}-"
            f"{hashlib.sha256(hypothesis.hypothesis_id.encode()).hexdigest()[:20]}"
        )
        if version in self.skill_artifacts:
            return version, "handed_off"
        parameters: dict[str, Any] = {
            "coach_policy": {
                "hypothesis_id": hypothesis.hypothesis_id,
                "kind": hypothesis.kind.value,
                "conditions": [
                    condition.model_dump(mode="json") for condition in hypothesis.conditions
                ],
                "size_multiplier": hypothesis.size_multiplier,
                "hold_seconds": hypothesis.hold_seconds,
            },
        }
        if hypothesis.hold_seconds is not None:
            parameters.update(
                {
                    "selected_horizon_seconds": hypothesis.hold_seconds,
                    "baseline_horizon_seconds": (
                        hypothesis.baseline_hold_seconds
                        or RISK_LIMITS[hypothesis.risk_mode].max_hold_seconds
                    ),
                    "hard_max_hold_seconds": RISK_LIMITS[
                        hypothesis.risk_mode
                    ].hard_max_hold_seconds,
                }
            )
        artifact = ChallengerSkillArtifact(
            version=version,
            schema_version="challenger-skill-coach-v1",
            skill=hypothesis.skill,
            created_at=datetime.now(UTC),
            model_family=StatisticalModelFamily.DETERMINISTIC,
            implementation_version="coach-allowlist-v1",
            recipe_version="coach-policy-v1",
            training_seed=0,
            training_cutoff_at=hypothesis.cutoff_at,
            evidence_cohort_digest=_stable_digest(
                {
                    "hypothesis_id": hypothesis.hypothesis_id,
                    "cutoff_at": hypothesis.cutoff_at.isoformat(),
                    "resolved_at": (
                        hypothesis.resolved_at.isoformat() if hypothesis.resolved_at else None
                    ),
                }
            ),
            payload_format="inline",
            payload_digest=_stable_digest(parameters),
            risk_mode=hypothesis.risk_mode,
            configuration_fingerprint=hypothesis.configuration_fingerprint,
            baseline_version=hypothesis.baseline_version,
            feature_schema_version=hypothesis.feature_schema_version,
            evidence_started_at=hypothesis.cutoff_at,
            evidence_ended_at=hypothesis.resolved_at,
            outcomes_seen=self.outcomes_seen,
            sample_count=hypothesis.forward_usable_count,
            training_count=hypothesis.discovery_usable_count,
            validation_count=hypothesis.forward_usable_count,
            feature_names=[condition.feature_name for condition in hypothesis.conditions],
            parameters=parameters,
            metrics={
                "validation_rmse": 0.0,
                "forward_availability_fraction": hypothesis.forward_availability_fraction,
                "forward_season_count": hypothesis.forward_season_count,
                "forward_mean_uplift": hypothesis.forward_mean_uplift,
                "forward_uplift_lower_bound": hypothesis.forward_uplift_lower_bound,
                "coach_seeded": True,
            },
            dependency_versions=dict(hypothesis.dependency_versions),
            qualified=True,
        )
        self._register_skill_artifact(artifact, cohort_key)
        return version, "handed_off"

    def _append_champion_event(
        self,
        state: ChallengerSkillState,
        *,
        kind: Literal["first_champion", "promoted", "defended", "inconclusive"],
        candidate_version: str,
        previous_champion_version: str | None,
        champion_version: str,
        common_observed_count: int = 0,
        common_usable_count: int = 0,
        availability_fraction: float = 0.0,
        mean_uplift: float | None = None,
        uplift_lower_bound: float | None = None,
        occurred_at: datetime | None = None,
    ) -> None:
        """Append one restart-safe milestone without inventing or discarding history."""

        identity = "\n".join(
            (
                state.cohort_key,
                state.skill.value,
                kind,
                candidate_version,
                previous_champion_version or "",
                champion_version,
            )
        )
        event_id = f"champion-event-{hashlib.sha256(identity.encode()).hexdigest()[:20]}"
        if any(event.event_id == event_id for event in state.champion_journey):
            return
        if kind != "first_champion":
            freeze_replay(state, event_id)
        state.champion_journey = [
            *state.champion_journey,
            ChallengerChampionEvent(
                event_id=event_id,
                occurred_at=occurred_at or datetime.now(UTC),
                skill=state.skill,
                kind=kind,
                candidate_version=candidate_version,
                previous_champion_version=previous_champion_version,
                champion_version=champion_version,
                common_observed_count=common_observed_count,
                common_usable_count=common_usable_count,
                availability_fraction=availability_fraction,
                mean_uplift=mean_uplift,
                uplift_lower_bound=uplift_lower_bound,
            ),
        ]

    @timed_work("govern_tournament")
    def _advance_entry_tournaments(self) -> None:
        """Compare contender and champion only on predictions both froze in advance."""

        primary_key = str(PRIMARY_HORIZON_SECONDS)
        policy_rows: dict[tuple[RiskMode, str | None, str], list[LearningEvidenceEpisode]] = {}
        current_cohort_key = _challenger_cohort_key(
            self.current_risk_mode,
            self.configuration_fingerprint(),
            self.baseline_version(),
            FEATURE_SCHEMA_VERSION,
        )
        for key, state in list(self.skill_states.items()):
            if (
                key[0] != current_cohort_key
                or state.skill
                not in {
                    ChallengerSkill.ENTRY,
                    ChallengerSkill.MANIPULATION,
                    ChallengerSkill.SIZING,
                    ChallengerSkill.EXIT,
                }
                or not state.testing_version
            ):
                continue
            candidate_version = state.testing_version
            champion_version = state.champion_version
            candidate = self.skill_artifacts.get(candidate_version)
            champion = self.skill_artifacts.get(champion_version or "")
            candidate_available = bool(
                candidate is not None
                and _entry_validation_current(candidate)
                and (candidate.skill != ChallengerSkill.EXIT or _exit_artifact_available(candidate))
                and (
                    candidate.model_family != StatisticalModelFamily.XGBOOST
                    or self._load_nonlinear_artifact(candidate) is not None
                )
            )
            champion_available = bool(
                champion is not None
                and (champion.skill != ChallengerSkill.EXIT or _exit_artifact_available(champion))
                and (
                    champion.model_family != StatisticalModelFamily.XGBOOST
                    or self._load_nonlinear_artifact(champion) is not None
                )
            )
            if not candidate_available or not champion_available:
                state.suspended_version = (
                    champion_version if not champion_available else candidate_version
                )
                state.suspension_reason = "tournament_artifact_unavailable"
                state.suspended_at = datetime.now(UTC)
                state.testing_version = None
                if not candidate_available:
                    if candidate_version not in state.rejected_versions:
                        state.rejected_versions.append(candidate_version)
                    state.rejected_versions = state.rejected_versions[-MAX_MODEL_VERSIONS:]
                    self._start_next_skill_tournament(state)
                elif candidate_version not in state.pending_versions:
                    # The available contender cannot be judged while its Champion dependency is
                    # unavailable. Preserve it for audit/recovery instead of silently losing it.
                    state.pending_versions.append(candidate_version)
                    state.pending_versions = state.pending_versions[-MAX_PENDING_CHALLENGERS:]
                state.updated_at = datetime.now(UTC)
                self.database.save_challenger_skill_state(state)
                continue
            assert candidate is not None and champion is not None
            if (
                candidate.schema_version == "challenger-skill-coach-v1"
                and candidate.dependency_versions != self.active_skill_versions
            ):
                if candidate_version not in state.rejected_versions:
                    state.rejected_versions.append(candidate_version)
                    state.rejected_versions = state.rejected_versions[-MAX_MODEL_VERSIONS:]
                state.testing_version = None
                state.last_tournament = {
                    "result": "context_stale",
                    "candidate_version": candidate_version,
                    "champion_version": champion.version,
                    "common_observed_count": 0,
                    "common_usable_count": 0,
                }
                self._start_next_skill_tournament(state)
                state.updated_at = datetime.now(UTC)
                self.database.save_challenger_skill_state(state)
                continue
            try:
                trial_policy = coverage_policy.read_policy(state.last_tournament)
            except (ValueError, TypeError, OverflowError):
                # Invalid trial metadata cannot be repaired by silently assuming a looser rule.
                continue
            resolved: list[LearningEvidenceEpisode] = []
            contract = (state.risk_mode, state.configuration_fingerprint, state.baseline_version)
            if contract not in policy_rows:
                policy_rows[contract] = self._policy_evidence(
                    mode=state.risk_mode,
                    configuration_fingerprint=state.configuration_fingerprint,
                    baseline_version=state.baseline_version,
                )
            for observation in policy_rows[contract]:
                if (
                    (
                        trial_policy.effective_at is not None
                        and not trial_policy.fresh(observation.created_at)
                    )
                    or observation.risk_mode != state.risk_mode
                    or observation.configuration_fingerprint != state.configuration_fingerprint
                    or observation.baseline_version != state.baseline_version
                    or observation.feature_schema_version != state.feature_schema_version
                    or observation.baseline_action != DecisionAction.ENTER
                    or not observation.baseline_actionable
                    or candidate_version not in observation.challenger_evaluations
                    or champion.version not in observation.challenger_evaluations
                ):
                    continue
                if not (
                    _skill_receipt_outcome_resolved(
                        observation,
                        observation.challenger_evaluations[candidate_version],
                    )
                    and _skill_receipt_outcome_resolved(
                        observation,
                        observation.challenger_evaluations[champion.version],
                    )
                ):
                    continue
                resolved.append(observation)
            usable = []
            for observation in resolved:
                candidate_receipt = observation.challenger_evaluations[candidate_version]
                champion_receipt = observation.challenger_evaluations[champion.version]
                if (
                    _tournament_policy_value(observation, candidate_receipt) is not None
                    and _tournament_policy_value(observation, champion_receipt) is not None
                ):
                    usable.append(observation)
            proof_contract = {
                key: state.last_tournament[key]
                for key in coverage_policy.POLICY_KEYS
                if key in state.last_tournament
            }
            minimum_coverage = coverage_policy.saved_minimum(proof_contract)
            observed_count = len(resolved)
            usable_count = len(usable)
            availability = usable_count / observed_count if observed_count else 0.0
            state.common_forward_count = usable_count
            deltas: list[float] = []
            candidate_winner_vetoes = 0
            champion_winner_vetoes = 0
            candidate_harm_count = 0
            for observation in usable:
                primary = observation.checkpoints.get(primary_key)
                outcome = primary.net_return if primary is not None else None
                candidate_receipt = observation.challenger_evaluations[candidate_version]
                champion_receipt = observation.challenger_evaluations[champion.version]
                candidate_value = _tournament_policy_value(observation, candidate_receipt)
                champion_value = _tournament_policy_value(observation, champion_receipt)
                if candidate_value is None or champion_value is None:
                    continue
                deltas.append(candidate_value - champion_value)
                candidate_winner_vetoes += int(
                    _veto_applies(candidate_receipt) and outcome is not None and outcome > 0
                )
                champion_winner_vetoes += int(
                    _veto_applies(champion_receipt) and outcome is not None and outcome > 0
                )
                candidate_harm_count += int(candidate_value < champion_value)
            mean_delta = fmean(deltas) if deltas else None
            lower = _mean_lower_bound(deltas, z_score=TOURNAMENT_Z_SCORE)
            upper = _mean_upper_bound(deltas, z_score=TOURNAMENT_Z_SCORE)
            enough = bool(
                usable_count >= TOURNAMENT_MINIMUM_COMMON_OUTCOMES
                and availability >= minimum_coverage
            )
            max_vetoes, max_harm = _promotion_limits(usable_count, champion_winner_vetoes)
            winner_veto_guard = candidate_winner_vetoes <= max_vetoes
            harm_guard = candidate_harm_count <= max_harm
            promoted = bool(
                enough and lower is not None and lower > 0 and winner_veto_guard and harm_guard
            )
            maximum_reached = bool(
                usable_count >= TOURNAMENT_MAXIMUM_COMMON_OUTCOMES
                or observed_count >= TOURNAMENT_MAXIMUM_COMMON_OBSERVED
            )
            inconclusive = bool(
                maximum_reached
                and not promoted
                and (
                    not enough
                    or lower is None
                    or upper is None
                    or (lower <= 0 < upper and winner_veto_guard and harm_guard)
                )
            )
            defended = bool(
                not promoted
                and not inconclusive
                and ((enough and upper is not None and upper <= 0) or maximum_reached)
            )
            settled = inconclusive or defended
            result = (
                "promoted"
                if promoted
                else "inconclusive"
                if inconclusive
                else "rejected"
                if defended
                else "collecting"
            )
            state.last_tournament = {
                **proof_contract,
                "minimum_availability_fraction": minimum_coverage,
                "result": result,
                "proof_version": TOURNAMENT_PROOF_VERSION,
                **(
                    {"action_scoring": VETO_SCORING_VERSION}
                    if state.skill in {ChallengerSkill.ENTRY, ChallengerSkill.MANIPULATION}
                    else {}
                ),
                "candidate_version": candidate_version,
                "champion_version": champion.version,
                "common_observed_count": observed_count,
                "common_usable_count": usable_count,
                "availability_fraction": availability,
                "mean_uplift": mean_delta,
                "uplift_lower_bound": lower,
                "uplift_upper_bound": upper,
                "candidate_winner_vetoes": candidate_winner_vetoes,
                "champion_winner_vetoes": champion_winner_vetoes,
                "candidate_harm_count": candidate_harm_count,
                "maximum_common_observed": TOURNAMENT_MAXIMUM_COMMON_OBSERVED,
            }
            record_replay(state, TOURNAMENT_MINIMUM_COMMON_OUTCOMES, minimum_coverage)
            if promoted:
                state.champion_version = candidate_version
                state.testing_version = None
                self._append_champion_event(
                    state,
                    kind="promoted",
                    candidate_version=candidate_version,
                    previous_champion_version=champion.version,
                    champion_version=candidate_version,
                    common_observed_count=observed_count,
                    common_usable_count=usable_count,
                    availability_fraction=availability,
                    mean_uplift=mean_delta,
                    uplift_lower_bound=lower,
                )
            elif settled:
                self._append_champion_event(
                    state,
                    kind="inconclusive" if inconclusive else "defended",
                    candidate_version=candidate_version,
                    previous_champion_version=champion.version,
                    champion_version=champion.version,
                    common_observed_count=observed_count,
                    common_usable_count=usable_count,
                    availability_fraction=availability,
                    mean_uplift=mean_delta,
                    uplift_lower_bound=lower,
                )
                if candidate_version not in state.rejected_versions:
                    state.rejected_versions.append(candidate_version)
                    state.rejected_versions = state.rejected_versions[-MAX_MODEL_VERSIONS:]
                state.testing_version = None
            if state.testing_version is None:
                self._start_next_skill_tournament(state)
            state.updated_at = datetime.now(UTC)
            self.skill_states[key] = state
            self.database.save_challenger_skill_state(state)
            if promoted:
                self._promote_active_skill(candidate, previous_version=champion.version)
                policy_rows.clear()

    def _current_skill_state(self, skill: ChallengerSkill) -> ChallengerSkillState | None:
        cohort_key = _challenger_cohort_key(
            self.current_risk_mode,
            self.configuration_fingerprint(),
            self.baseline_version(),
            FEATURE_SCHEMA_VERSION,
        )
        return None if cohort_key is None else self.skill_states.get((cohort_key, skill))

    def _skill_activation_candidate(
        self, *, recovering: bool = False
    ) -> ChallengerSkillArtifact | None:
        state = self._current_skill_state(ChallengerSkill.ENTRY)
        artifact = (
            self.skill_artifacts.get(state.champion_version or "") if state is not None else None
        )
        return (
            artifact
            if artifact is not None
            and self._skill_eligible(artifact)
            and artifact.skill == ChallengerSkill.ENTRY
            and self._matches_skill_context(artifact)
            and (
                artifact.model_family != StatisticalModelFamily.XGBOOST
                or self._load_nonlinear_artifact(artifact) is not None
            )
            and state is not None
            and (state.suspended_version != artifact.version or recovering)
            and self._entry_coverage_ready(artifact)
            and (
                artifact.schema_version != "challenger-skill-coach-v1"
                or recovering
                or self._skill_join_evidence(artifact, independent=True)["ready"]
            )
            else None
        )

    def _activate_skill(
        self,
        artifact: ChallengerSkillArtifact,
        *,
        recovering: bool = False,
        grant_consent: bool = False,
        dependency_reason: str = "dependency_activated",
    ) -> None:
        self._persist_revoked_authority()
        state = self._current_skill_state(artifact.skill)
        recovery_proof = self._skill_recovery_proof(state) if recovering and state else {}
        if (
            state is None
            or state.champion_version != artifact.version
            or not self._skill_eligible(artifact)
            or not self._matches_skill_context(artifact)
            or (artifact.skill == ChallengerSkill.EXIT and not _exit_artifact_available(artifact))
            or (
                artifact.model_family == StatisticalModelFamily.XGBOOST
                and self._load_nonlinear_artifact(artifact) is None
            )
            or (state.suspended_version == artifact.version and not recovery_proof.get("ready"))
            or (recovering and not recovery_proof.get("ready"))
        ):
            raise ValueError("challenger skill champion is not eligible for activation")
        activation_proof: dict[str, Any] = recovery_proof
        is_coach = artifact.schema_version == "challenger-skill-coach-v1"
        independent = self.auto_participation or is_coach or exit_context.is_contextual(artifact)
        if independent:
            if (
                artifact.skill == ChallengerSkill.ENTRY
                and self._skill_activation_candidate(recovering=recovering) != artifact
            ):
                raise ValueError("Entry must still pass its current activation gates")
            if not recovering and (artifact.skill != ChallengerSkill.ENTRY or is_coach):
                activation_proof = self._skill_join_evidence(artifact, independent=True)
                if not activation_proof["ready"]:
                    raise ValueError("fresh proof for this exact skill composition is required")
        order = (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        )
        # Prepare detached authority; publish only after the complete transaction commits.
        # Callers own the event boundary, with no await between commit and publication.
        state = state.model_copy(deep=True)
        versions = dict(self.active_skill_versions)
        now = datetime.now(UTC)
        changed_states = []
        if recovering:
            recovery = dict(state.activation_proof["recovery"])
            recovery.update(status="restored", restored_at=now.isoformat())
            activation_proof = {**activation_proof, "recovery": recovery}
            state.suspended_version = None
        # Adding an upstream skill changes the ensemble that every downstream skill observes.
        # Preserve those Champions, but remove their authority until they prove themselves again
        # beside the newly active upstream version.
        for downstream in order[order.index(artifact.skill) + 1 :]:
            old_version = versions.pop(downstream.value, None)
            downstream_state = self._current_skill_state(downstream)
            if downstream_state is None or old_version is None:
                continue
            downstream_state = downstream_state.model_copy(deep=True)
            downstream_state.active_version = None
            downstream_state.active_dependencies = {}
            downstream_state.last_tournament = {
                **downstream_state.last_tournament,
                "result": dependency_reason,
                "dependency": artifact.skill.value,
            }
            downstream_state.updated_at = now
            changed_states.append(downstream_state)
        versions[artifact.skill.value] = artifact.version
        state.active_version = artifact.version
        state.active_dependencies = {
            skill: version for skill, version in versions.items() if skill != artifact.skill.value
        }
        state.activation_proof = (
            {
                **self._coverage_receipt(artifact),
                **activation_proof,
                "policy": "coach-independent-v2"
                if is_coach
                else exit_context.ACTIVATION_POLICY
                if exit_context.is_contextual(artifact)
                else "independent-v1",
                "artifact_version": artifact.version,
                "dependencies": dict(state.active_dependencies),
            }
            if independent
            else {**self._coverage_receipt(artifact), "artifact_version": artifact.version}
            if self.coverage_policy.revision
            else {}
        )
        state.joined_at = now
        state.updated_at = now
        if artifact.skill != ChallengerSkill.ENTRY:
            # Dependencies are recorded in durable state via the join receipt; the immutable
            # artifact remains the exact independently tested object.
            state.last_tournament = {
                **state.last_tournament,
                "joined_with": ",".join(
                    f"{skill}:{version}"
                    for skill, version in sorted(state.active_dependencies.items())
                ),
            }
        self.database.save_challenger_authority(
            [*changed_states, state],
            versions,
            mode=LearningMode.ACTIVE.value,
            grant_consent=grant_consent,
            clear_legacy_model=True,
        )
        for item in [*changed_states, state]:
            key = (item.cohort_key, item.skill)
            previous = self.skill_states.get(key)
            if previous is None:
                self.skill_states[key] = item
            else:
                # Tournament callers retain this object. Publish committed fields into it
                # rather than leaving the caller holding an obsolete authority snapshot.
                for field in type(item).model_fields:
                    setattr(previous, field, getattr(item, field))
                previous.__pydantic_private__ = item.__pydantic_private__
        self.active_skill_versions = versions
        self.mode = LearningMode.ACTIVE
        self.active_model = None
        if grant_consent:
            self.consent_granted = True

    def _recovery_dependencies(self, skill: ChallengerSkill) -> dict[str, str]:
        order = (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        )
        return {
            item.value: self.active_skill_versions[item.value]
            for item in order[: order.index(skill)]
            if item.value in self.active_skill_versions
        }

    def _recovery_dependency_epochs(self, skill: ChallengerSkill) -> dict[str, str | None]:
        return {
            name: state.joined_at.isoformat() if state and state.joined_at else None
            for name in self._recovery_dependencies(skill)
            for state in [self._current_skill_state(ChallengerSkill(name))]
        }

    def _recovery_allowed(self, state: ChallengerSkillState) -> bool:
        artifact = self.skill_artifacts.get(state.champion_version or "")
        return bool(
            state.suspended_version is not None
            and state.suspended_version == state.champion_version
            and state.suspended_at
            and state.suspension_reason in {"degraded", "unverifiable"}
            and self.auto_participation
            and self.consent_granted
            and self.mode != LearningMode.OFF
            and not self.database.get_setting("demo_mode", self.settings.demo_mode)
            and artifact
            and self._skill_eligible(artifact)
            and math.isfinite(self._support_coverage_minimum(artifact, state))
            and artifact.skill == state.skill
            and artifact.risk_mode == self.current_risk_mode
            and artifact.configuration_fingerprint == self.configuration_fingerprint()
            and artifact.baseline_version == self.baseline_version()
            and artifact.feature_schema_version == FEATURE_SCHEMA_VERSION
            and (artifact.skill != ChallengerSkill.EXIT or _exit_artifact_available(artifact))
            and (
                artifact.model_family != StatisticalModelFamily.XGBOOST
                or self._load_nonlinear_artifact(artifact) is not None
            )
            and artifact.version not in self.disabled_model_versions
        )

    def _enroll_skill_recovery(self, episode: LearningEvidenceEpisode) -> None:
        """Select at most 60 original Policy entries before their outcomes exist.

        One fixed trial per suspension: never replace missing/failed rows, slide a window,
        or reset it on restart/permission toggles. A changed composition requires a new crown.
        The nested receipt keeps old strict state readers compatible.
        """
        if not any(
            state and state.suspended_version
            for state in (self._current_skill_state(skill) for skill in ChallengerSkill)
        ):
            return
        identity = self._policy_identities.get(_policy_identity_key(episode))
        if (
            not episode.qualification_eligible
            or episode.synthetic
            or episode.checkpoints
            or episode.source_mode != "solana_mainnet"
            or episode.season_id is None
            or episode.feature_schema_version != FEATURE_SCHEMA_VERSION
            or not _evidence_features_complete(episode)
            or identity is None
            or not _matches_policy_identity(episode, identity)
        ):
            return
        for skill in ChallengerSkill:
            state = self._current_skill_state(skill)
            if state is None or not self._recovery_allowed(state):
                continue
            artifact = self.skill_artifacts[state.champion_version or ""]
            dependencies = self._recovery_dependencies(skill)
            order = (
                ChallengerSkill.ENTRY,
                ChallengerSkill.MANIPULATION,
                ChallengerSkill.SIZING,
                ChallengerSkill.EXIT,
            )
            downstream = {item.value for item in order[order.index(skill) + 1 :]}
            since = max(artifact.created_at, state.suspended_at or artifact.created_at)
            for name in dependencies:
                upstream = self._current_skill_state(ChallengerSkill(name))
                if upstream and upstream.joined_at:
                    since = max(since, upstream.joined_at)
            if (
                episode.created_at <= since
                or episode.risk_mode != artifact.risk_mode
                or episode.configuration_fingerprint != artifact.configuration_fingerprint
                or episode.baseline_version != artifact.baseline_version
                or {k: v for k, v in episode.active_skill_versions.items() if k not in downstream}
                != dependencies
                or not self._upstream_skills_supported(episode, skill)
            ):
                continue
            recovery = state.activation_proof.get("recovery")
            if recovery is None:
                recovery = {
                    **self._coverage_receipt(
                        artifact, floor=self._support_coverage_minimum(artifact, state)
                    ),
                    "policy": "fixed-shadow-60-v1",
                    "artifact_version": artifact.version,
                    "suspended_at": state.suspended_at.isoformat() if state.suspended_at else None,
                    "reason": state.suspension_reason,
                    "dependencies": dependencies,
                    "dependency_epochs": self._recovery_dependency_epochs(skill),
                    "started_at": episode.created_at.isoformat(),
                    "status": "collecting",
                    "rows": [],
                }
            if (
                not isinstance(recovery, dict)
                or recovery.get("status") != "collecting"
                or recovery.get("dependencies") != dependencies
            ):
                continue
            rows = recovery.get("rows")
            if (
                not isinstance(rows, list)
                or len(rows) >= ACTIVE_HEALTH_WINDOW
                or any(
                    not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in rows
                )
            ):
                continue
            if any(row.get("id") == episode.episode_id for row in rows):
                continue
            # Even a missing prediction is enrolled; its result will count as unavailable.
            horizon = (
                RISK_LIMITS[episode.risk_mode].max_hold_seconds
                if skill == ChallengerSkill.EXIT
                else PRIMARY_HORIZON_SECONDS
            )
            rows.append(
                {
                    "id": episode.episode_id,
                    "created_at": episode.created_at.isoformat(),
                    "deadline": (
                        episode.created_at + timedelta(seconds=horizon + CHECKPOINT_GRACE_SECONDS)
                    ).isoformat(),
                }
            )
            recovery["rows"] = rows
            state.activation_proof = {**state.activation_proof, "recovery": recovery}
            self.database.save_challenger_skill_state(state)

    def _skill_recovery_proof(self, state: ChallengerSkillState) -> dict[str, Any]:
        """Resolve the bounded, durable selection without changing evidence or coverage."""
        empty: dict[str, Any] = {"ready": False}
        recovery = state.activation_proof.get("recovery")
        if not self._recovery_allowed(state) or not isinstance(recovery, dict):
            return empty
        if (
            recovery.get("policy") != "fixed-shadow-60-v1"
            or not math.isfinite(coverage_policy.saved_minimum(recovery))
            or recovery.get("artifact_version") != state.champion_version
            or recovery.get("suspended_at") != state.suspended_at.isoformat()  # type: ignore[union-attr]
            or recovery.get("status") not in ("collecting", "passed")
        ):
            return empty
        if recovery.get("dependencies") != self._recovery_dependencies(state.skill) or recovery.get(
            "dependency_epochs"
        ) != self._recovery_dependency_epochs(state.skill):
            recovery["status"] = "context_changed"
            self.database.save_challenger_skill_state(state)
            return empty
        rows = recovery.get("rows")
        if (
            not isinstance(rows, list)
            or not rows
            or len(rows) > ACTIVE_HEALTH_WINDOW
            or any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in rows)
            or len({row["id"] for row in rows}) != len(rows)
        ):
            return empty
        artifact = self.skill_artifacts[state.champion_version or ""]
        try:
            since = max(artifact.created_at, state.suspended_at or artifact.created_at)
            for row in rows:
                created = datetime.fromisoformat(row["created_at"])
                deadline = datetime.fromisoformat(row["deadline"])
                if (
                    created.tzinfo is None
                    or deadline.tzinfo is None
                    or created <= since
                    or deadline <= created
                ):
                    return empty
                delta = row.get("delta")
                if delta is not None and (
                    isinstance(delta, bool)
                    or not isinstance(delta, int | float)
                    or not math.isfinite(delta)
                    or not -11 <= delta <= 11
                ):
                    return empty
        except (KeyError, TypeError, ValueError):
            return empty
        before = copy.deepcopy(recovery)
        now = datetime.now(UTC)
        for row in rows:
            if "delta" in row:
                continue
            episode = self.evidence_episodes.get(row["id"])
            if episode and (
                episode.created_at.isoformat() != row["created_at"]
                or episode.risk_mode != artifact.risk_mode
                or episode.configuration_fingerprint != artifact.configuration_fingerprint
                or episode.baseline_version != artifact.baseline_version
                or episode.feature_schema_version != artifact.feature_schema_version
                or not episode.qualification_eligible
                or episode.synthetic
                or episode.lane != LearningEvidenceLane.POLICY
                or not _matches_policy_identity(
                    episode, self._policy_identities.get(_policy_identity_key(episode), ("", ""))
                )
            ):
                return empty
            receipt = episode.challenger_evaluations.get(artifact.version) if episode else None
            if receipt and (
                receipt.artifact_version != artifact.version or receipt.skill != state.skill
            ):
                receipt = None
            horizons: set[int | None] = (
                {PRIMARY_HORIZON_SECONDS}
                if state.skill != ChallengerSkill.EXIT
                else _exit_resolution_horizons(artifact)
            )
            resolved = bool(
                episode
                and (
                    _skill_receipt_outcome_resolved(episode, receipt)
                    if receipt
                    else all(str(horizon) in episode.checkpoints for horizon in horizons)
                )
            )
            if not resolved:
                try:
                    deadline = datetime.fromisoformat(row["deadline"])
                    if deadline.tzinfo is None or now <= deadline:
                        continue
                except (KeyError, TypeError, ValueError):
                    return empty
            actual, baseline = (
                _participation_values(episode, receipt)
                if episode and receipt and resolved
                else (None, None)
            )
            row["delta"] = (
                actual - baseline if actual is not None and baseline is not None else None
            )
        deltas = [
            row["delta"]
            for row in rows
            if isinstance(row.get("delta"), int | float) and math.isfinite(row["delta"])
        ]
        observed = sum("delta" in row for row in rows)
        availability = len(deltas) / observed if observed else 0.0
        lower = _mean_lower_bound(deltas, z_score=TOURNAMENT_Z_SCORE)
        harm = sum(value < 0 for value in deltas)
        complete = observed == ACTIVE_HEALTH_WINDOW
        minimum_coverage = max(
            self._support_coverage_minimum(artifact, state),
            coverage_policy.saved_minimum(recovery),
        )
        ready = bool(
            complete
            and len(deltas) >= TOURNAMENT_MINIMUM_COMMON_OUTCOMES
            and availability >= minimum_coverage
            and lower is not None
            and lower > 0
            and harm / len(deltas) <= SIZING_MAXIMUM_HARM_FRACTION
        )
        proof = {
            **{key: recovery[key] for key in coverage_policy.POLICY_KEYS if key in recovery},
            "minimum_availability_fraction": minimum_coverage,
            "ready": ready,
            "observed_count": observed,
            "usable_count": len(deltas),
            "availability_fraction": availability,
            "uplift_lower_bound": lower,
            "mean_uplift": fmean(deltas) if deltas else None,
            "harm_count": harm,
            "harm_fraction": harm / len(deltas) if deltas else 0.0,
            "failed_checks": (
                [
                    name
                    for name, passed in (
                        ("usable_outcomes", len(deltas) >= TOURNAMENT_MINIMUM_COMMON_OUTCOMES),
                        (
                            "coverage",
                            availability >= minimum_coverage,
                        ),
                        ("advantage", lower is not None and lower > 0),
                        (
                            "harm",
                            bool(deltas) and harm / len(deltas) <= SIZING_MAXIMUM_HARM_FRACTION,
                        ),
                    )
                    if not passed
                ]
                if complete
                else None
            ),
        }
        recovery.update(proof)
        if complete:
            recovery["status"] = "passed" if ready else "failed"
        if recovery != before:
            self.database.save_challenger_skill_state(state)
        return proof

    def _promote_active_skill(
        self,
        artifact: ChallengerSkillArtifact,
        *,
        previous_version: str,
    ) -> None:
        """Promote a proved champion and make downstream skills re-prove composition."""

        if (
            self.mode != LearningMode.ACTIVE
            or self.active_skill_versions.get(artifact.skill.value) != previous_version
        ):
            return
        if (
            self.auto_participation
            or artifact.schema_version == "challenger-skill-coach-v1"
            or exit_context.is_contextual(artifact)
        ):
            # A tournament crown is not a join receipt. Stop the old authority; the new
            # champion must pass its own Baseline/composition proof on the next boundary.
            self._suspend_skill(artifact.skill, "champion_replaced")
            return
        self._activate_skill(artifact, dependency_reason="dependency_promoted")

    def _persist_revoked_authority(self) -> None:
        """Retry failed revocation persistence before any subsequent grant of authority."""
        if not self._pending_authority_states:
            return
        self.database.save_challenger_authority(
            list(self._pending_authority_states.values()),
            self.active_skill_versions,
            mode=self.mode.value,
            clear_legacy_model=True,
        )
        self._pending_authority_states.clear()

    def _deactivate_all_skills(self) -> None:
        for state in self.skill_states.values():
            if state.active_version is None:
                continue
            state.active_version = None
            state.active_dependencies = {}
            state.updated_at = datetime.now(UTC)
            self._pending_authority_states[(state.cohort_key, state.skill)] = state
        self.active_skill_versions = {}
        self.active_model = None
        if self.mode != LearningMode.OFF:
            self.mode = LearningMode.SHADOW
        if self._pending_authority_states:
            self._persist_revoked_authority()
        else:
            self.database.save_challenger_authority([], {}, mode=self.mode.value)

    def _restore_active_skill_versions(self) -> None:
        if self.mode != LearningMode.ACTIVE:
            self.active_skill_versions = {}
            return
        requested = dict(self.active_skill_versions)
        restored: dict[str, str] = {}
        dependency_broken = False
        for skill in (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        ):
            version = requested.get(skill.value)
            if version is None:
                continue
            if dependency_broken:
                continue
            artifact = self.skill_artifacts.get(version)
            state = self._current_skill_state(skill)
            if (
                artifact is None
                or state is None
                or not self.consent_granted
                or not self._matches_skill_context(artifact)
                or not self._skill_eligible(artifact)
                or not math.isfinite(self._support_coverage_minimum(artifact, state))
                or (
                    artifact.skill == ChallengerSkill.EXIT
                    and not _exit_artifact_available(artifact)
                )
                or artifact.skill != skill
                or artifact.version != state.champion_version
                or (
                    artifact.model_family == StatisticalModelFamily.XGBOOST
                    and self._load_nonlinear_artifact(artifact) is None
                )
                or artifact.version != state.active_version
                or state.suspended_version == artifact.version
                or any(
                    restored.get(dependency) != dependency_version
                    for dependency, dependency_version in state.active_dependencies.items()
                )
                or (
                    (
                        self.auto_participation
                        or artifact.schema_version == "challenger-skill-coach-v1"
                        or exit_context.is_contextual(artifact)
                    )
                    and not self._valid_activation_proof(state, artifact, restored)
                )
            ):
                dependency_broken = True
                continue
            restored[skill.value] = version
        # Entry is the root permission. A partially written or corrupted active map must
        # never restore a downstream skill on its own after restart.
        if not self.auto_participation and ChallengerSkill.ENTRY.value not in restored:
            restored = {}
        for state in self.skill_states.values():
            if state.active_version is None:
                continue
            if restored.get(state.skill.value) == state.active_version:
                continue
            state.active_version = None
            state.active_dependencies = {}
            state.updated_at = datetime.now(UTC)
            self.database.save_challenger_skill_state(state)
        self.active_skill_versions = restored
        self.database.set_setting("active_challenger_skills", restored)

    @timed_work("govern_health")
    def _skill_health(
        self,
        skill: ChallengerSkill,
        version: str,
        *,
        policy_rows: dict[tuple[RiskMode, str | None, str], list[LearningEvidenceEpisode]]
        | None = None,
    ) -> dict[str, Any]:
        artifact = self.skill_artifacts.get(version)
        order = (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        )
        dependencies = {
            upstream.value: self.active_skill_versions[upstream.value]
            for upstream in order[: order.index(skill)]
            if upstream.value in self.active_skill_versions
        }
        independent = self.auto_participation or bool(
            artifact
            and (
                artifact.schema_version == "challenger-skill-coach-v1"
                or exit_context.is_contextual(artifact)
            )
        )
        state = self._current_skill_state(skill)
        minimum_coverage = (
            self._support_coverage_minimum(artifact, state) if artifact is not None else math.inf
        )

        def suspended(reason: str) -> dict[str, Any]:
            return {
                "state": "suspended",
                "model_version": version,
                "observed_count": 0,
                "usable_count": 0,
                "availability_fraction": 0.0,
                "estimated_uplift": None,
                "uplift_upper_bound": None,
                "suspension_reason": reason,
            }

        if (
            artifact is None
            or not self._skill_eligible(artifact)
            or not math.isfinite(minimum_coverage)
            or (skill == ChallengerSkill.EXIT and not _exit_artifact_available(artifact))
            or (
                independent
                and (
                    state is None or not self._valid_activation_proof(state, artifact, dependencies)
                )
            )
        ):
            return suspended(
                "artifact_unavailable" if artifact is None else "activation_proof_unavailable"
            )
        downstream = {item.value for item in order[order.index(skill) + 1 :]}
        active_context = {**dependencies, skill.value: version}
        observed: list[LearningEvidenceEpisode] = []
        cohort = (artifact.risk_mode, artifact.configuration_fingerprint, artifact.baseline_version)
        # A governance pass may share its exact Policy population across skills. This is a
        # local scratch map, discarded before another checkpoint or authority change; receipts,
        # dependencies and health are always evaluated below, never cached.
        if policy_rows is None or cohort not in policy_rows:
            evidence = self._policy_evidence(
                mode=artifact.risk_mode,
                configuration_fingerprint=artifact.configuration_fingerprint,
                baseline_version=artifact.baseline_version,
            )
            if policy_rows is not None:
                policy_rows[cohort] = evidence
        else:
            evidence = policy_rows[cohort]
        # Isolate the artifact's population even when the current contract differs.
        # No historical population can establish health for a different context.
        if not self._matches_skill_context(artifact):
            return suspended("evidence_contract_changed")
        for observation in evidence:
            if (
                observation.risk_mode != artifact.risk_mode
                or observation.configuration_fingerprint != artifact.configuration_fingerprint
                or observation.baseline_version != artifact.baseline_version
                or observation.active_skill_versions.get(skill.value) != version
                or observation.baseline_action != DecisionAction.ENTER
                or not observation.baseline_actionable
                or not self._upstream_skills_supported(observation, skill)
                or (
                    independent
                    and (
                        state is None
                        or state.joined_at is None
                        or observation.created_at <= state.joined_at
                        or {
                            name: active_version
                            for name, active_version in observation.active_skill_versions.items()
                            if name not in downstream
                        }
                        != active_context
                    )
                )
            ):
                continue
            receipt = observation.challenger_evaluations.get(version)
            if receipt is not None:
                resolved = _skill_receipt_outcome_resolved(observation, receipt)
            else:
                horizons = (
                    _exit_resolution_horizons(artifact)
                    if skill == ChallengerSkill.EXIT
                    else {PRIMARY_HORIZON_SECONDS}
                )
                resolved = all(str(horizon) in observation.checkpoints for horizon in horizons)
            if not resolved:
                continue
            observed.append(observation)
        observed = observed[-ACTIVE_HEALTH_WINDOW:]
        deltas: list[float] = []
        for observation in observed:
            receipt = observation.challenger_evaluations.get(version)
            if receipt is None:
                # Missing expected receipts are unavailable evidence, not invisible samples.
                continue
            actual, baseline = (
                _participation_values(observation, receipt)
                if independent
                else (
                    _tournament_policy_value(observation, receipt),
                    _skill_baseline_value(observation, skill),
                )
            )
            if actual is not None and baseline is not None:
                deltas.append(actual - baseline)
        observed_count = len(observed)
        usable_count = len(deltas)
        availability = usable_count / observed_count if observed_count else 0.0
        uplift = fmean(deltas) if deltas else None
        upper = _mean_upper_bound(deltas, z_score=ACTIVE_HEALTH_Z_SCORE)
        enough = bool(
            usable_count >= ACTIVE_HEALTH_MINIMUM_SAMPLES and availability >= minimum_coverage
        )
        unverifiable = bool(
            observed_count >= ACTIVE_HEALTH_MINIMUM_SAMPLES and availability < minimum_coverage
        )
        degraded = bool(enough and upper is not None and upper < -ACTIVE_HEALTH_HARM_MARGIN)
        return {
            "state": (
                "unverifiable"
                if unverifiable
                else "degraded"
                if degraded
                else "healthy"
                if enough
                else "collecting"
            ),
            "model_version": version,
            "observed_count": observed_count,
            "usable_count": usable_count,
            "minimum_samples": ACTIVE_HEALTH_MINIMUM_SAMPLES,
            "minimum_availability_fraction": minimum_coverage,
            "availability_fraction": availability,
            "estimated_uplift": uplift,
            "uplift_upper_bound": upper,
        }

    def _upstream_skills_supported(
        self,
        observation: LearningObservation | LearningEvidenceEpisode,
        skill: ChallengerSkill,
    ) -> bool:
        order = (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        )
        for upstream in order[: order.index(skill)]:
            version = observation.active_skill_versions.get(upstream.value)
            if version is None:
                continue
            receipt = observation.challenger_evaluations.get(version)
            if receipt is None:
                return False
            if upstream in {ChallengerSkill.ENTRY, ChallengerSkill.MANIPULATION} and (
                receipt.in_distribution and receipt.proposed_action == "veto"
            ):
                return False
        return True

    @timed_work("govern_join")
    def _skill_join_evidence(
        self,
        artifact: ChallengerSkillArtifact,
        *,
        independent: bool = False,
    ) -> dict[str, Any]:
        is_coach = artifact.schema_version == "challenger-skill-coach-v1"
        independent = independent or is_coach or exit_context.is_contextual(artifact)
        order = (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        )
        dependencies = (
            {
                skill.value: self.active_skill_versions[skill.value]
                for skill in order[: order.index(artifact.skill)]
                if skill.value in self.active_skill_versions
            }
            if independent
            else dict(self.active_skill_versions)
        )
        # Native proposals and paired shadow outcomes are frozen before downstream actions.
        # A downstream Champion cannot alter an upstream veto or bounded size trial. It loses
        # authority on the upstream join and must then prove the new composition. Keep the
        # candidate's own role (and unknown roles) in the comparison: neither is a dependency.
        # Coach crowns additionally need a durable fresh join context after their battle.
        downstream = (
            {skill.value for skill in order[order.index(artifact.skill) + 1 :]}
            if independent
            else set()
        )
        since = artifact.created_at
        coach_context_valid = True
        if is_coach:
            state = self._current_skill_state(artifact.skill)
            proof = state.activation_proof if state is not None else {}
            coach_context_valid = bool(
                proof.get("policy") == "coach-join-v2"
                and proof.get("artifact_version") == artifact.version
                and proof.get("dependencies") == dependencies
            )
            try:
                started_at = datetime.fromisoformat(str(proof.get("started_at", "")))
                if started_at.tzinfo is None:
                    raise ValueError("join context must have a timezone")
                since = max(since, started_at)
            except (ValueError, TypeError):
                coach_context_valid = False
        if independent:
            for skill_name in dependencies:
                dependency_state = self._current_skill_state(ChallengerSkill(skill_name))
                if dependency_state is not None and dependency_state.joined_at is not None:
                    since = max(since, dependency_state.joined_at)
        observed: list[LearningEvidenceEpisode] = []
        for observation in self._policy_evidence(
            mode=artifact.risk_mode,
            configuration_fingerprint=artifact.configuration_fingerprint,
            baseline_version=artifact.baseline_version,
        ):
            if (
                observation.created_at <= since
                or observation.risk_mode != artifact.risk_mode
                or observation.configuration_fingerprint != artifact.configuration_fingerprint
                or observation.baseline_version != artifact.baseline_version
                or observation.baseline_action != DecisionAction.ENTER
                or not observation.baseline_actionable
                or artifact.version not in observation.challenger_evaluations
                or (
                    exit_context.is_contextual(artifact)
                    and observation.challenger_evaluations[artifact.version].parameters.get(
                        "champion_version_at_evaluation"
                    )
                    != artifact.version
                )
                or any(
                    observation.active_skill_versions.get(skill) != version
                    for skill, version in dependencies.items()
                )
                or (
                    independent
                    and {
                        name: version
                        for name, version in observation.active_skill_versions.items()
                        if name not in downstream
                    }
                    != dependencies
                )
                or not self._upstream_skills_supported(observation, artifact.skill)
            ):
                continue
            if not _skill_receipt_outcome_resolved(
                observation,
                observation.challenger_evaluations[artifact.version],
            ):
                continue
            observed.append(observation)
        if independent:
            observed = observed[-ACTIVE_HEALTH_WINDOW:]
        deltas: list[float] = []
        harm_count = 0
        for observation in observed:
            receipt = observation.challenger_evaluations[artifact.version]
            candidate_value, baseline_value = (
                _participation_values(observation, receipt)
                if independent
                else (
                    _tournament_policy_value(observation, receipt),
                    _skill_baseline_value(observation, artifact.skill),
                )
            )
            if candidate_value is None or baseline_value is None:
                continue
            delta = candidate_value - baseline_value
            deltas.append(delta)
            harm_count += int(delta < 0)
        availability = len(deltas) / len(observed) if observed else 0.0
        lower = _mean_lower_bound(deltas, z_score=TOURNAMENT_Z_SCORE)
        harm_fraction = harm_count / len(deltas) if deltas else 0.0
        ready = bool(
            coach_context_valid
            and len(deltas) >= TOURNAMENT_MINIMUM_COMMON_OUTCOMES
            and availability >= self._coverage_minimum(artifact)
            and lower is not None
            and lower > 0
            and harm_fraction <= SIZING_MAXIMUM_HARM_FRACTION
        )
        return {
            **self._coverage_receipt(artifact),
            "minimum_availability_fraction": self._coverage_minimum(artifact),
            "ready": ready,
            "observed_count": len(observed),
            "usable_count": len(deltas),
            "availability_fraction": availability,
            "mean_uplift": fmean(deltas) if deltas else None,
            "uplift_lower_bound": lower,
            "harm_count": harm_count,
            "harm_fraction": harm_fraction,
        }

    def _suspend_skill(self, skill: ChallengerSkill, reason: str) -> None:
        order = (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        )
        now = datetime.now(UTC)
        for affected in order[order.index(skill) :]:
            version = self.active_skill_versions.pop(affected.value, None)
            state = self._current_skill_state(affected)
            if state is None or version is None:
                continue
            state.active_version = None
            state.active_dependencies = {}
            if affected == skill:
                state.suspended_version = version
                state.suspension_reason = reason
                state.suspended_at = now
                state.activation_proof.pop("recovery", None)
            else:
                state.last_tournament = {
                    **state.last_tournament,
                    "result": "dependency_deactivated",
                    "dependency": skill.value,
                }
            state.updated_at = now
            self._pending_authority_states[(state.cohort_key, state.skill)] = state
        if self.auto_participation:
            self.mode = LearningMode.ACTIVE if self.active_skill_versions else LearningMode.SHADOW
        elif ChallengerSkill.ENTRY.value not in self.active_skill_versions:
            self.mode = LearningMode.SHADOW

        self.active_model = None
        self._persist_revoked_authority()

    @timed_work("govern_skills")
    def _govern_skill_ensemble(self) -> None:
        self._persist_revoked_authority()
        if self.auto_participation:
            self._govern_independent_participation()
            return
        if not self.consent_granted or self.mode != LearningMode.ACTIVE:
            return
        policy_rows: dict[tuple[RiskMode, str | None, str], list[LearningEvidenceEpisode]] = {}
        for skill_name, version in list(self.active_skill_versions.items()):
            try:
                skill = ChallengerSkill(skill_name)
            except ValueError:
                self.active_skill_versions.pop(skill_name, None)
                continue
            health = self._skill_health(skill, version, policy_rows=policy_rows)
            if health["state"] in {"degraded", "unverifiable", "suspended"}:
                self._suspend_skill(skill, str(health["state"]))
                return
        if ChallengerSkill.ENTRY.value not in self.active_skill_versions:
            entry = self._skill_activation_candidate()
            if entry is not None:
                self._activate_skill(entry)
            return
        for skill in (
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        ):
            if skill.value in self.active_skill_versions:
                continue
            state = self._current_skill_state(skill)
            artifact = (
                self.skill_artifacts.get(state.champion_version or "")
                if state is not None
                else None
            )
            if (
                state is None
                or artifact is None
                or artifact.skill != skill
                or not self._matches_skill_context(artifact)
                or not self._skill_eligible(artifact)
                or (
                    artifact.skill == ChallengerSkill.EXIT
                    and not _exit_artifact_available(artifact)
                )
                or state.suspended_version == artifact.version
            ):
                continue
            join = self._skill_join_evidence(artifact)
            state.last_tournament = {**state.last_tournament, **join, "result": "join_proof"}
            state.updated_at = datetime.now(UTC)
            self.database.save_challenger_skill_state(state)
            if join["ready"]:
                self._activate_skill(artifact)
                return

    def _valid_activation_proof(
        self,
        state: ChallengerSkillState,
        artifact: ChallengerSkillArtifact,
        dependencies: dict[str, str],
    ) -> bool:
        proof = state.activation_proof
        is_coach = artifact.schema_version == "challenger-skill-coach-v1"
        if (
            proof.get("policy")
            != (
                "coach-independent-v2"
                if is_coach
                else exit_context.ACTIVATION_POLICY
                if exit_context.is_contextual(artifact)
                else "independent-v1"
            )
            or state.active_version != artifact.version
            or proof.get("artifact_version") != artifact.version
            or proof.get("dependencies") != dependencies
            or state.active_dependencies != dependencies
            or state.joined_at is None
            or not math.isfinite(coverage_policy.saved_minimum(proof))
        ):
            return False
        if artifact.skill == ChallengerSkill.ENTRY and not is_coach:
            return not dependencies and self._skill_eligible(artifact)

        def finite(name: str) -> bool:
            value = proof.get(name)
            return (
                isinstance(value, int | float)
                and not isinstance(value, bool)
                and math.isfinite(value)
            )

        if not all(
            finite(key)
            for key in (
                "usable_count",
                "observed_count",
                "availability_fraction",
                "uplift_lower_bound",
                "harm_fraction",
            )
        ):
            return False
        return bool(
            proof.get("ready") is True
            and TOURNAMENT_MINIMUM_COMMON_OUTCOMES
            <= proof["usable_count"]
            <= proof["observed_count"]
            and max(self._coverage_minimum(artifact), coverage_policy.saved_minimum(proof))
            <= proof["availability_fraction"]
            <= 1
            and math.isclose(
                proof["availability_fraction"], proof["usable_count"] / proof["observed_count"]
            )
            and proof["uplift_lower_bound"] > 0
            and 0 <= proof["harm_fraction"] <= SIZING_MAXIMUM_HARM_FRACTION
        )

    def _govern_independent_participation(self) -> None:
        self._participation_checks = {}
        if self.mode == LearningMode.OFF or not self.consent_granted:
            return
        if self.database.get_setting("demo_mode", self.settings.demo_mode):
            if self.mode == LearningMode.ACTIVE:
                self.set_mode(LearningMode.SHADOW, preserve_participation=True)
            return
        order = (
            ChallengerSkill.ENTRY,
            ChallengerSkill.MANIPULATION,
            ChallengerSkill.SIZING,
            ChallengerSkill.EXIT,
        )
        policy_rows: dict[tuple[RiskMode, str | None, str], list[LearningEvidenceEpisode]] = {}
        for skill_name, version in list(self.active_skill_versions.items()):
            skill = ChallengerSkill(skill_name)
            artifact = self.skill_artifacts.get(version)
            state = self._current_skill_state(skill)
            dependencies = {
                upstream.value: self.active_skill_versions[upstream.value]
                for upstream in order[: order.index(skill)]
                if upstream.value in self.active_skill_versions
            }
            if (
                artifact is None
                or state is None
                or state.champion_version != version
                or not self._skill_eligible(artifact)
                or (
                    artifact.skill == ChallengerSkill.EXIT
                    and not _exit_artifact_available(artifact)
                )
                or state.suspended_version == version
                or not self._valid_activation_proof(state, artifact, dependencies)
                or (
                    artifact.model_family == StatisticalModelFamily.XGBOOST
                    and self._load_nonlinear_artifact(artifact) is None
                )
            ):
                self._suspend_skill(skill, "activation_proof_unavailable")
                return
            health = self._skill_health(skill, version, policy_rows=policy_rows)
            if health["state"] in {"degraded", "unverifiable", "suspended"}:
                self._suspend_skill(skill, str(health["state"]))
                return
        for skill in order:
            if skill.value in self.active_skill_versions:
                continue
            state = self._current_skill_state(skill)
            artifact = self.skill_artifacts.get(state.champion_version or "") if state else None
            if state and artifact and state.suspended_version == artifact.version:
                recovery = self._skill_recovery_proof(state)
                if recovery.get("ready") and (
                    skill != ChallengerSkill.ENTRY
                    or self._skill_activation_candidate(recovering=True) == artifact
                ):
                    self._activate_skill(artifact, recovering=True)
                    return
                continue
            if (
                state is None
                or artifact is None
                or not self._skill_eligible(artifact)
                or (
                    artifact.skill == ChallengerSkill.EXIT
                    and not _exit_artifact_available(artifact)
                )
                or state.suspended_version == artifact.version
                or artifact.skill != skill
                or artifact.risk_mode != self.current_risk_mode
                or artifact.configuration_fingerprint != self.configuration_fingerprint()
                or artifact.baseline_version != self.baseline_version()
                or artifact.feature_schema_version != FEATURE_SCHEMA_VERSION
                or (
                    artifact.model_family == StatisticalModelFamily.XGBOOST
                    and self._load_nonlinear_artifact(artifact) is None
                )
            ):
                continue
            if skill == ChallengerSkill.ENTRY and self._skill_activation_candidate() != artifact:
                continue
            if (
                skill != ChallengerSkill.ENTRY
                or artifact.schema_version == "challenger-skill-coach-v1"
            ):
                join = self._skill_join_evidence(artifact, independent=True)
                self._participation_checks[skill.value] = {
                    **join,
                    "artifact_version": artifact.version,
                }
                if not join["ready"]:
                    continue
            self._activate_skill(artifact)
            return
        if not self.active_skill_versions and self.mode != LearningMode.SHADOW:
            self.mode = LearningMode.SHADOW
            self.database.set_setting("learning_mode", self.mode.value)

    def _model_is_eligible(
        self,
        model: LearningModel,
        *,
        require_newer_than_suspension: bool = True,
    ) -> bool:
        return bool(
            model.qualified
            and self.coverage_policy_error is None
            and coverage_policy.validation_current(model)
            and coverage_policy.meets_current(model, self.coverage_policy.fraction)
            and _entry_validation_current(model)
            and model.version.startswith(LEARNER_VERSION_PREFIX)
            and _model_shape_valid(model)
            and model.risk_mode == self.current_risk_mode
            and model.configuration_fingerprint == self.configuration_fingerprint()
            and model.validation_in_distribution_fraction >= ENTRY_MINIMUM_IN_DISTRIBUTION_FRACTION
            and model.qualification_evidence_schema_version == LEARNING_EVIDENCE_SCHEMA_VERSION
            and model.policy_validation_count >= ENTRY_MINIMUM_POLICY_SAMPLES
            and model.policy_observed_count >= ENTRY_MINIMUM_POLICY_SAMPLES
            and model.policy_outcome_availability_fraction >= self._coverage_minimum(model)
            and model.policy_supported_count >= ENTRY_MINIMUM_POLICY_SUPPORTED
            and model.policy_veto_count >= ENTRY_MINIMUM_POLICY_VETOES
            and model.policy_winner_veto_fraction <= ENTRY_MAXIMUM_WINNER_VETO_FRACTION
            and model.policy_uplift_lower_bound is not None
            and model.policy_uplift_lower_bound > ENTRY_MINIMUM_POLICY_UPLIFT
            and model.version not in self.disabled_model_versions
            and (
                not require_newer_than_suspension
                or model.outcomes_seen > self.reactivation_after_outcomes
            )
        )

    def _activation_candidate(self) -> LearningModel | None:
        latest = self.latest_model
        return (
            latest
            if latest is not None
            and self._model_is_eligible(latest)
            and self._entry_coverage_ready(latest)
            else None
        )

    def _latest_model_for_context(
        self,
        mode: RiskMode,
        configuration_fingerprint: str | None,
    ) -> LearningModel | None:
        return next(
            (
                model
                for model in reversed(self.models)
                if model.version.startswith(LEARNER_VERSION_PREFIX)
                and model.risk_mode == mode
                and model.configuration_fingerprint == configuration_fingerprint
            ),
            None,
        )

    def _activate_model(self, model: LearningModel) -> None:
        self.active_model = model
        self.reactivation_after_outcomes = 0
        self.last_suspension = None
        self.database.set_setting("active_learning_model", model.version)
        self.database.set_setting("learning_reactivation_after_outcomes", 0)
        self.database.set_setting("learning_last_suspension", None)

    @timed_work("govern_model")
    def _govern_active_model(self) -> None:
        if self.mode != LearningMode.ACTIVE or self.active_model is None:
            return
        health = self.active_model_health()
        if health["state"] in {"degraded", "unverifiable"}:
            version = self.active_model.version
            self.disabled_model_versions.add(version)
            self.reactivation_after_outcomes = self.outcomes_seen
            self.last_suspension = {
                **health,
                "state": "suspended",
                "suspension_reason": health["state"],
                "suspended_at": datetime.now(UTC).isoformat(),
            }
            self.active_model = None
            self.mode = LearningMode.SHADOW
            self.database.set_setting(
                "disabled_learning_models", sorted(self.disabled_model_versions)
            )
            self.database.set_setting(
                "learning_reactivation_after_outcomes", self.reactivation_after_outcomes
            )
            self.database.set_setting("learning_last_suspension", self.last_suspension)
            self.database.set_setting("active_learning_model", "")
            self.database.set_setting("learning_mode", self.mode.value)
            return
        candidate = self._activation_candidate()
        if (
            health["usable_count"] >= ACTIVE_HEALTH_MINIMUM_SAMPLES
            and candidate is not None
            and candidate.outcomes_seen > self.active_model.outcomes_seen
        ):
            self._activate_model(candidate)

    @timed_work("govern_training_rows")
    def _training_rows(
        self,
        *,
        mode: RiskMode | None = None,
        configuration_fingerprint: str | None = None,
        match_configuration: bool = False,
    ) -> list[tuple[LearningObservation, float]]:
        """Return usable Discovery rows that are disjoint from authoritative Policy proof.

        An actionable Baseline entry is intentionally journalled in both the backward-compatible
        Discovery view and the Policy journal.  The duplicated row is useful operationally, but it
        must never be allowed to train a contender and then qualify that same contender.  Exclude
        the Discovery copy whenever an exact-cohort Policy trajectory exists for the mint.
        """

        feature_check = (
            self._complete_discovery_features
            if getattr(self._status_policy_cache, "features", None) is not None
            else _observation_features_complete
        )
        rows: list[tuple[LearningObservation, float]] = []
        key = str(PRIMARY_HORIZON_SECONDS)
        for observation in sorted(self.observations.values(), key=lambda item: item.created_at):
            if (
                observation.source_mode != "solana_mainnet"
                or observation.feature_schema_version != FEATURE_SCHEMA_VERSION
                or observation.baseline_version not in LEARNABLE_BASELINE_VERSIONS
            ):
                continue
            if mode is not None and observation.risk_mode != mode:
                continue
            if match_configuration and (
                observation.configuration_fingerprint != configuration_fingerprint
            ):
                continue
            checkpoint = observation.checkpoints.get(key)
            if (
                checkpoint is not None
                and checkpoint.net_return is not None
                and feature_check(observation)
                and not self._observation_has_policy_twin(observation)
            ):
                rows.append((observation, checkpoint.net_return))
        return rows

    def _observation_has_policy_twin(self, observation: LearningObservation) -> bool:
        """Return whether this Discovery mint is reserved for exact-cohort Policy proof."""

        # Only status() enables this response-local reuse under the market boundary.
        # Live fitting, enrollment and governance always read current identity/evidence.
        checks: dict[int, bool] | None = getattr(self._status_policy_cache, "twins", None)
        if checks is None:
            return self._current_observation_has_policy_twin(observation)
        key = id(observation)
        if key not in checks:
            checks[key] = self._current_observation_has_policy_twin(observation)
        return checks[key]

    def _current_observation_has_policy_twin(self, observation: LearningObservation) -> bool:
        """Read the current population; never retain authority or an outcome conclusion."""

        return _policy_identity_key(observation) in self._policy_identities or any(
            episode.lane == LearningEvidenceLane.POLICY
            and episode.evidence_schema_version == LEARNING_EVIDENCE_SCHEMA_VERSION
            and episode.qualification_eligible
            and not episode.synthetic
            and episode.source_mode == "solana_mainnet"
            and episode.risk_mode == observation.risk_mode
            and episode.configuration_fingerprint == observation.configuration_fingerprint
            and episode.baseline_version == observation.baseline_version
            and episode.feature_schema_version == observation.feature_schema_version
            for episode_id in self._evidence_episode_ids_by_mint.get(observation.mint, ())
            if (episode := self.evidence_episodes.get(episode_id)) is not None
        )

    def _policy_evidence(
        self,
        *,
        mode: RiskMode,
        configuration_fingerprint: str | None,
        baseline_version: str,
        not_before: datetime | None = None,
    ) -> list[LearningEvidenceEpisode]:
        """Return at most one independent actionable trajectory per mint and contract.

        The earliest qualifying trajectory wins deterministically.  Later seasons for the same
        mint remain auditable in the journal, but cannot manufacture additional proof or improve
        availability by giving the system repeated attempts at the same market.
        """

        cache = getattr(self._status_policy_cache, "rows", None)
        contract = (mode, configuration_fingerprint, baseline_version)
        if cache is None or contract not in cache:
            selected = self._select_policy_evidence(
                mode=mode,
                configuration_fingerprint=configuration_fingerprint,
                baseline_version=baseline_version,
            )
            if cache is not None:
                cache[contract] = selected
        else:
            selected = cache[contract]
        return [
            episode for episode in selected if not_before is None or episode.entry_at >= not_before
        ][-MODEL_WINDOW_OBSERVATIONS:]

    @timed_work("govern_policy_select")
    def _select_policy_evidence(
        self,
        *,
        mode: RiskMode,
        configuration_fingerprint: str | None,
        baseline_version: str,
    ) -> list[LearningEvidenceEpisode]:
        eligible = [
            episode
            for episode in self.evidence_episodes.values()
            if episode.entry_at.utcoffset() is not None
            and episode.lane == LearningEvidenceLane.POLICY
            and episode.evidence_schema_version == LEARNING_EVIDENCE_SCHEMA_VERSION
            and episode.qualification_eligible
            and not episode.synthetic
            and episode.source_mode == "solana_mainnet"
            and episode.season_id is not None
            and episode.risk_mode == mode
            and episode.configuration_fingerprint == configuration_fingerprint
            and episode.baseline_version == baseline_version
            and episode.feature_schema_version == FEATURE_SCHEMA_VERSION
            and episode.baseline_action == DecisionAction.ENTER
            and episode.baseline_actionable
            and _evidence_features_complete(episode)
        ]
        # Filter before sorting: Execution and other contracts cannot contribute to
        # this proof population. Keep the exact chronological tie-break and every
        # eligible missing/negative outcome; authority is still checked below.
        eligible.sort(key=lambda item: (item.entry_at, item.episode_id))
        independent: dict[str, LearningEvidenceEpisode] = {}
        for episode in eligible:
            identity = self._policy_identities.get(_policy_identity_key(episode))
            if identity is not None and not _matches_policy_identity(episode, identity):
                continue
            independent.setdefault(episode.mint, episode)
        return list(independent.values())[-MODEL_WINDOW_OBSERVATIONS:]

    def _new_outcomes_since_model(self, model: LearningModel) -> int:
        """Count genuinely unseen monitoring outcomes inside the model's exact cohort.

        These rows are not used to fit the already-created model, so actionable Policy twins are
        valid forward health evidence here even though they are excluded from future Discovery
        training.
        """

        key = str(PRIMARY_HORIZON_SECONDS)
        return sum(
            checkpoint.observed_at > model.created_at
            for observation in self.observations.values()
            if observation.source_mode == "solana_mainnet"
            and observation.feature_schema_version == FEATURE_SCHEMA_VERSION
            and observation.baseline_version in LEARNABLE_BASELINE_VERSIONS
            and observation.risk_mode == model.risk_mode
            and observation.configuration_fingerprint == model.configuration_fingerprint
            and (checkpoint := observation.checkpoints.get(key)) is not None
            and checkpoint.net_return is not None
            and _observation_features_complete(observation)
        )

    def _retrain_if_ready(
        self,
        *,
        target_mode: RiskMode | None = None,
        target_configuration: str | None = None,
    ) -> None:
        if self._training_output is None:
            self._govern_active_model()
        with self._policy_selection_scope():
            if self._discovery_due:
                self._fit_discovery(target_mode, target_configuration)
            else:
                self.fit_result = "readiness_interval"
            if target_mode is None:
                target_mode = self.current_risk_mode
                target_configuration = self.configuration_fingerprint()
            if (
                target_mode == self.current_risk_mode
                and target_configuration == self.configuration_fingerprint()
            ):
                if self.fit_result != "fitted":
                    self._skill_skip("discovery", self.fit_result)
                self._publish_sizing_artifact(
                    risk_mode=target_mode,
                    configuration_fingerprint=target_configuration,
                    baseline_version=self.baseline_version(),
                )
                self._publish_exit_artifact(
                    risk_mode=target_mode,
                    configuration_fingerprint=target_configuration,
                    baseline_version=self.baseline_version(),
                )
                if (
                    self._training_output is not None
                    and self._training_output.artifacts
                    and not self._training_output.models
                ):
                    self.fit_result = "policy_only"
                if self._training_output is None:
                    self._advance_entry_tournaments()
        if self._training_output is None:
            self._prune_model_history()
            self._govern_active_model()

    def _fit_discovery(
        self, target_mode: RiskMode | None, target_configuration: str | None
    ) -> None:
        all_rows = self._training_rows()
        self.outcomes_seen = max(self.outcomes_seen, len(all_rows))
        if not all_rows:
            self.fit_result = "no_usable_rows"
            return
        if target_mode is None:
            target_mode = all_rows[-1][0].risk_mode
            target_configuration = all_rows[-1][0].configuration_fingerprint
        key = str(PRIMARY_HORIZON_SECONDS)
        resolved = [
            observation
            for observation in sorted(self.observations.values(), key=lambda item: item.created_at)
            if observation.risk_mode == target_mode
            and observation.configuration_fingerprint == target_configuration
            and observation.source_mode == "solana_mainnet"
            and observation.feature_schema_version == FEATURE_SCHEMA_VERSION
            and observation.baseline_version in LEARNABLE_BASELINE_VERSIONS
            and _observation_features_complete(observation)
            and not self._observation_has_policy_twin(observation)
            and key in observation.checkpoints
        ][-MODEL_WINDOW_OBSERVATIONS:]
        rows: list[tuple[LearningObservation, float]] = []
        for observation in resolved:
            outcome = observation.checkpoints[key].net_return
            if outcome is not None:
                rows.append((observation, outcome))
        if len(rows) < MINIMUM_TRAINING_SAMPLES:
            self.fit_result = "insufficient_samples"
            return
        latest = self._latest_model_for_context(target_mode, target_configuration)
        if latest is not None and self._new_outcomes_since_model(latest) < RETRAIN_SAMPLE_INTERVAL:
            self.fit_result = "readiness_interval"
            return
        validation_count = max(MINIMUM_VALIDATION_SAMPLES, len(rows) // 3)
        raw_training = rows[:-validation_count]
        validation = rows[-validation_count:]
        validation_start = validation[0][0].created_at
        training = [
            row
            for row in raw_training
            if row[0].checkpoints[str(PRIMARY_HORIZON_SECONDS)].observed_at <= validation_start
        ]
        if len(training) < MINIMUM_FIT_SAMPLES:
            self.fit_result = "embargo"
            return
        candidate = _fit(training)
        if candidate is None:
            self.fit_result = "fit_unavailable"
            return
        predictions = [_predict_parts(candidate, item.features) for item, _ in validation]
        outcomes = [outcome for _, outcome in validation]
        baseline_predictions = [item.baseline_edge_index for item, _ in validation]
        training_mean = fmean(outcome for _, outcome in training)
        learner_rmse = _rmse(predictions, outcomes)
        naive_rmse = _rmse([training_mean] * len(outcomes), outcomes)
        learner_correlation = _correlation(predictions, outcomes)
        baseline_correlation = _correlation(baseline_predictions, outcomes)
        learner_top_mean = _top_mean(predictions, outcomes)
        baseline_top_mean = _top_mean(baseline_predictions, outcomes)
        outcome_availability = len(rows) / len(resolved)
        in_distribution = [
            _within_parts_support(candidate, item.features) for item, _ in validation
        ]
        in_distribution_fraction = sum(in_distribution) / len(in_distribution)
        baseline_versions = {observation.baseline_version for observation, _ in rows}
        if len(baseline_versions) != 1:
            self.fit_result = "mixed_baseline"
            # Configuration identity should make this impossible, but mixed provenance must fail
            # closed rather than publishing a model whose Baseline dependency is ambiguous.
            return
        self.fit_result = "fitted"
        baseline_version = next(iter(baseline_versions))
        policy_evidence = self._policy_evidence(
            mode=target_mode,
            configuration_fingerprint=target_configuration,
            baseline_version=baseline_version,
            not_before=validation_start,
        )
        policy_observed = [episode for episode in policy_evidence if key in episode.checkpoints]
        policy_rows = []
        for episode in policy_observed:
            outcome = episode.checkpoints[key].net_return
            if outcome is None:
                continue
            policy_rows.append(
                (
                    episode,
                    outcome,
                    _predict_parts(candidate, episode.features),
                    _within_parts_support(candidate, episode.features),
                )
            )
        policy_keep = [
            not supported or prediction - learner_rmse > 0
            for _, _, prediction, supported in policy_rows
        ]
        policy_deltas = [
            _bounded_policy_delta(float(outcome), keep=keep)
            for (_, outcome, _, _), keep in zip(policy_rows, policy_keep, strict=True)
        ]
        policy_mean_uplift = fmean(policy_deltas) if policy_deltas else None
        policy_uplift_lower = _mean_lower_bound(
            policy_deltas,
            z_score=ENTRY_POLICY_Z_SCORE,
        )
        policy_supported_count = sum(supported for _, _, _, supported in policy_rows)
        policy_veto_count = len(policy_keep) - sum(policy_keep)
        policy_winner_veto_count = sum(
            not keep and float(outcome) > 0
            for (_, outcome, _, _), keep in zip(policy_rows, policy_keep, strict=True)
        )
        policy_winner_veto_fraction = (
            policy_winner_veto_count / policy_veto_count if policy_veto_count else 0.0
        )
        policy_outcome_availability = (
            len(policy_rows) / len(policy_observed) if policy_observed else 0.0
        )
        qualified = bool(
            outcome_availability >= self.coverage_policy.fraction
            and learner_rmse <= naive_rmse * (1 - ENTRY_MINIMUM_RMSE_RELATIVE_IMPROVEMENT)
            and learner_correlation >= max(0.10, baseline_correlation + 0.03)
            and learner_top_mean >= ENTRY_MINIMUM_TOP_RETURN
            and learner_top_mean >= baseline_top_mean + ENTRY_MINIMUM_TOP_UPLIFT
            and in_distribution_fraction >= ENTRY_MINIMUM_IN_DISTRIBUTION_FRACTION
            and len(policy_rows) >= ENTRY_MINIMUM_POLICY_SAMPLES
            and policy_outcome_availability >= self.coverage_policy.fraction
            and policy_supported_count >= ENTRY_MINIMUM_POLICY_SUPPORTED
            and policy_veto_count >= ENTRY_MINIMUM_POLICY_VETOES
            and policy_winner_veto_fraction <= ENTRY_MAXIMUM_WINNER_VETO_FRACTION
            and policy_uplift_lower is not None
            and policy_uplift_lower > ENTRY_MINIMUM_POLICY_UPLIFT
        )
        # Persist the exact coefficients evaluated above. Re-fitting on validation data would
        # deploy a different artifact than the one that actually earned qualification.
        means, scales, coefficients = candidate
        created_at = datetime.now(UTC)
        inline_payload = {
            "feature_names": list(FEATURE_NAMES),
            "means": means,
            "scales": scales,
            "coefficients": coefficients,
        }
        model = LearningModel(
            version=(
                f"{LEARNER_VERSION_PREFIX}{target_mode.value}-"
                f"{target_configuration or 'default'}-{self.outcomes_seen}-"
                f"{int(created_at.timestamp())}"
            ),
            created_at=created_at,
            model_family=StatisticalModelFamily.LINEAR,
            implementation_version=LINEAR_IMPLEMENTATION_VERSION,
            recipe_version=LINEAR_RECIPE_VERSION,
            hyperparameters={
                **self.coverage_policy.metadata(),
                **(
                    {"coverage_fresh_validation": self.coverage_policy.fresh(validation_start)}
                    if self.coverage_policy.revision
                    else {}
                ),
                "entry_validation_version": ENTRY_VALIDATION_VERSION,
                "intercept_ridge": 1e-6,
                "feature_ridge": 2.0,
                "recency_half_life_rows": 500,
                "target_floor": -1.0,
                "target_ceiling": 3.0,
            },
            training_seed=LINEAR_TRAINING_SEED,
            training_cutoff_at=validation_start,
            evidence_cohort_digest=_evidence_cohort_digest([*training, *validation]),
            payload_format="inline",
            payload_digest=_stable_digest(inline_payload),
            outcomes_seen=self.outcomes_seen,
            risk_mode=target_mode,
            configuration_fingerprint=target_configuration,
            sample_count=len(rows),
            resolved_count=len(resolved),
            outcome_availability_fraction=outcome_availability,
            training_count=len(training),
            validation_count=len(validation),
            embargoed_count=len(raw_training) - len(training),
            feature_names=list(FEATURE_NAMES),
            means=means,
            scales=scales,
            coefficients=coefficients,
            validation_rmse=learner_rmse,
            naive_rmse=naive_rmse,
            learner_correlation=learner_correlation,
            baseline_correlation=baseline_correlation,
            learner_top_mean_return=learner_top_mean,
            baseline_top_mean_return=baseline_top_mean,
            overall_mean_return=fmean(outcome for _, outcome in rows),
            validation_in_distribution_fraction=in_distribution_fraction,
            policy_validation_count=len(policy_rows),
            policy_observed_count=len(policy_observed),
            policy_outcome_availability_fraction=policy_outcome_availability,
            policy_supported_count=policy_supported_count,
            policy_veto_count=policy_veto_count,
            policy_winner_veto_count=policy_winner_veto_count,
            policy_winner_veto_fraction=policy_winner_veto_fraction,
            policy_mean_uplift=policy_mean_uplift,
            policy_uplift_lower_bound=policy_uplift_lower,
            qualification_evidence_schema_version=LEARNING_EVIDENCE_SCHEMA_VERSION,
            qualified=qualified
            and self.coverage_policy_error is None
            and self.coverage_policy.fresh(validation_start),
        )
        self.models.append(model)
        if self._training_output is None:
            self.database.save_learning_model(model)
        else:
            self._training_output.models.append(model.model_copy(deep=True))
        feature_schemas = {observation.feature_schema_version for observation, _ in rows}
        current_authority_context = bool(
            target_mode == self.current_risk_mode
            and target_configuration == self.configuration_fingerprint()
            and baseline_version == self.baseline_version()
        )
        if feature_schemas == {FEATURE_SCHEMA_VERSION} and current_authority_context:
            coverage_metrics = fitted_coverage_metrics(resolved, self._coverage_quote_failures)
            self._publish_entry_artifact(
                model,
                baseline_version=baseline_version,
                evidence_started_at=rows[0][0].created_at,
                evidence_ended_at=rows[-1][0].created_at,
                defer_tournament=True,
                policy_evidence_cohort=_policy_evidence_cohort(policy_observed),
                coverage_metrics=coverage_metrics,
            )
            self._publish_nonlinear_entry_artifact(
                linear_model=model,
                coverage_metrics=coverage_metrics,
                baseline_version=baseline_version,
                rows=rows,
                resolved_count=len(resolved),
                training=training,
                validation=validation,
                embargoed_count=len(raw_training) - len(training),
            )
            entry_cohort_key = _challenger_cohort_key(
                target_mode,
                target_configuration,
                baseline_version,
                FEATURE_SCHEMA_VERSION,
            )
            entry_state = (
                self.skill_states.get((entry_cohort_key, ChallengerSkill.ENTRY))
                if entry_cohort_key is not None
                else None
            )
            if entry_state is not None and self._training_output is None:
                self._start_next_skill_tournament(entry_state)
                entry_state.updated_at = datetime.now(UTC)
                self.database.save_challenger_skill_state(entry_state)
            self._publish_manipulation_artifact(
                coverage_metrics=coverage_metrics,
                risk_mode=target_mode,
                configuration_fingerprint=target_configuration,
                baseline_version=baseline_version,
                rows=rows,
                training=training,
                validation=validation,
                resolved_count=len(resolved),
                embargoed_count=len(raw_training) - len(training),
            )

    def context_outcomes_seen(
        self,
        risk_mode: RiskMode,
        configuration_fingerprint: str | None,
        baseline_version: str,
        feature_schema_version: str,
        dependency_versions: dict[str, str],
    ) -> int:
        return self.context_outcome_counts.get(
            _coach_outcome_context_key(
                risk_mode,
                configuration_fingerprint,
                baseline_version,
                feature_schema_version,
                dependency_versions,
            ),
            0,
        )

    def _record_usable_outcome(self, observation: LearningObservation) -> None:
        self.outcomes_seen += 1
        self.database.set_setting("learning_outcomes_seen", self.outcomes_seen)
        context_key = _coach_outcome_context_key(
            observation.risk_mode,
            observation.configuration_fingerprint,
            observation.baseline_version,
            observation.feature_schema_version,
            observation.active_skill_versions,
        )
        self.context_outcome_counts[context_key] = (
            self.context_outcome_counts.get(context_key, 0) + 1
        )
        self.database.set_setting("learning_context_outcomes_seen", self.context_outcome_counts)

    @timed_work("checkpoint_prune")
    def _prune_complete_history(self) -> None:
        # Clear before any write, including failures part-way through maintenance.
        self._invalidate_policy_selection()
        removed = False
        for mint in self.database.prune_learning_observations(MAX_COMPLETED_OBSERVATIONS):
            self.observations.pop(mint, None)
            removed = True
        for episode_id in self.database.prune_learning_evidence(MAX_COMPLETED_OBSERVATIONS):
            episode = self.evidence_episodes.pop(episode_id, None)
            if episode is None:
                continue
            ids = self._evidence_episode_ids_by_mint.get(episode.mint)
            if ids is not None:
                self._evidence_episode_ids_by_mint[episode.mint] = [
                    item for item in ids if item != episode_id
                ]
                if not self._evidence_episode_ids_by_mint[episode.mint]:
                    self._evidence_episode_ids_by_mint.pop(episode.mint, None)
            removed = True
        if removed:
            retained_keys = {_policy_identity_key(item) for item in self.observations.values()} | {
                _policy_identity_key(item) for item in self.evidence_episodes.values()
            }
            self._policy_identities = {
                key: value for key, value in self._policy_identities.items() if key in retained_keys
            }
            self._invalidate_timing_validation()

    def _prune_model_history(self) -> None:
        protected = set(self.disabled_model_versions)
        if self.active_model is not None:
            protected.add(self.active_model.version)
        removed = set(
            self.database.prune_learning_models(
                MAX_MODEL_VERSIONS,
                preserve_versions=protected,
            )
        )
        if removed:
            self.models = [model for model in self.models if model.version not in removed]
        protected_skill_versions = set(self.active_skill_versions.values())
        for state in self.skill_states.values():
            protected_skill_versions.update(state.pending_versions)
            protected_skill_versions.update(
                version
                for version in (
                    state.latest_candidate_version,
                    state.testing_version,
                    state.champion_version,
                    state.active_version,
                    state.suspended_version,
                )
                if version
            )
        skill_removed = set(
            self.database.prune_challenger_artifacts(
                MAX_MODEL_VERSIONS,
                preserve_versions=protected_skill_versions,
            )
        )
        if skill_removed:
            self.skill_artifacts = {
                version: artifact
                for version, artifact in self.skill_artifacts.items()
                if version not in skill_removed
            }
            for version in skill_removed:
                self._nonlinear_model_cache.pop(version, None)

    def _invalidate_timing_validation(self) -> None:
        self._timing_revision += 1
        self._timing_cache.clear()


def _checkpoint_utility(
    observation: LearningObservation | LearningEvidenceEpisode,
    horizon: int,
) -> float:
    """Decision utility only: an unavailable exit is worst-case, never reported as P/L."""

    checkpoint = observation.checkpoints.get(str(horizon))
    return (
        checkpoint.net_return
        if checkpoint is not None and checkpoint.net_return is not None
        else -1.0
    )


def _mean_horizon_utility(
    observations: Sequence[LearningObservation | LearningEvidenceEpisode],
    horizon: int,
) -> float:
    """Mean decision utility for a comparable set of point-in-time observations."""

    if not observations:
        return -1.0
    return fmean(_checkpoint_utility(observation, horizon) for observation in observations)


def _mean_lower_bound(values: list[float], *, z_score: float) -> float | None:
    if not values:
        return None
    mean = fmean(values)
    if len(values) < 2:
        return mean
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return mean - z_score * math.sqrt(variance / len(values))


def _bounded_policy_delta(outcome: float, *, keep: bool) -> float:
    """Conservative policy utility: cap jackpots, retain the full total-loss penalty."""

    return 0.0 if keep else max(-1.0, min(1.0, -outcome))


def _mean_upper_bound(values: list[float], *, z_score: float) -> float | None:
    if not values:
        return None
    mean = fmean(values)
    if len(values) < 2:
        return mean
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return mean + z_score * math.sqrt(variance / len(values))


def _size_trial_key(multiplier: float) -> str:
    return f"{multiplier:g}"


def _nearest_size_multiplier(value: float) -> float:
    finite = value if math.isfinite(value) else 1.0
    return min(SIZING_MULTIPLIERS, key=lambda candidate: (abs(candidate - finite), candidate))


def _coach_policy_is_allowlisted(hypothesis: CoachHypothesis) -> bool:
    """Revalidate Coach output at the Challenger authority boundary.

    Persisted Coach research is untrusted input here. Only deterministic policies
    that the local candidate generator could have produced may enter a tournament.
    """

    conditions = tuple(
        (condition.feature_name, condition.operator, condition.threshold)
        for condition in hypothesis.conditions
    )
    if hypothesis.kind == CoachExperimentKind.ENTRY_VETO:
        return (
            hypothesis.skill == ChallengerSkill.ENTRY
            and len(conditions) == 1
            and conditions[0] in COACH_ENTRY_RULES
            and hypothesis.size_multiplier is None
            and hypothesis.hold_seconds is None
            and hypothesis.baseline_hold_seconds is None
        )
    if hypothesis.kind == CoachExperimentKind.MANIPULATION_VETO:
        return (
            hypothesis.skill == ChallengerSkill.MANIPULATION
            and (
                (len(conditions) == 1 and conditions[0] in COACH_MANIPULATION_RULES)
                or conditions in COACH_MANIPULATION_COMBINATIONS
            )
            and hypothesis.size_multiplier is None
            and hypothesis.hold_seconds is None
            and hypothesis.baseline_hold_seconds is None
        )
    if hypothesis.kind == CoachExperimentKind.SIZING_MULTIPLIER:
        return (
            hypothesis.skill == ChallengerSkill.SIZING
            and not conditions
            and hypothesis.size_multiplier in SIZING_MULTIPLIERS
            and hypothesis.size_multiplier != 1.0
            and hypothesis.hold_seconds is None
            and hypothesis.baseline_hold_seconds is None
        )
    if hypothesis.kind == CoachExperimentKind.EARLIER_REVIEW:
        return (
            hypothesis.skill == ChallengerSkill.EXIT
            and not conditions
            and hypothesis.size_multiplier is None
            and hypothesis.hold_seconds in LEARNING_HORIZONS_SECONDS
            and hypothesis.baseline_hold_seconds in LEARNING_HORIZONS_SECONDS
            and hypothesis.hold_seconds < hypothesis.baseline_hold_seconds
        )
    return False


def _size_trial_value(
    observation: LearningObservation | LearningEvidenceEpisode,
    multiplier: float,
    *,
    horizon: int = PRIMARY_HORIZON_SECONDS,
) -> float | None:
    trial = observation.size_trials.get(_size_trial_key(multiplier))
    baseline = observation.size_trials.get(_size_trial_key(1.0))
    if (
        trial is None
        or baseline is None
        or not trial.eligible_at_entry
        or trial.entry_cost_lamports is None
        or baseline.entry_cost_lamports is None
        or baseline.entry_cost_lamports <= 0
    ):
        return None
    checkpoint = trial.checkpoints.get(str(horizon))
    if checkpoint is None or checkpoint.exit_value_lamports is None:
        return None
    return (checkpoint.exit_value_lamports - trial.entry_cost_lamports) / (
        baseline.entry_cost_lamports
    )


def _best_size_multiplier(
    observation: LearningObservation | LearningEvidenceEpisode,
) -> float | None:
    values = [
        (multiplier, value)
        for multiplier in SIZING_MULTIPLIERS
        if (value := _size_trial_value(observation, multiplier)) is not None
    ]
    if not values:
        return None
    return max(values, key=lambda item: (item[1], -abs(item[0] - 1.0)))[0]


def _veto_applies(receipt: ChallengerEvaluationReceipt) -> bool:
    """A proposal outside learned support cannot override the Baseline."""
    return (
        receipt.skill in {ChallengerSkill.ENTRY, ChallengerSkill.MANIPULATION}
        and receipt.in_distribution
        and receipt.proposed_action == "veto"
    )


def _tournament_policy_value(
    observation: LearningObservation | LearningEvidenceEpisode,
    receipt: ChallengerEvaluationReceipt,
) -> float | None:
    if receipt.skill == ChallengerSkill.SIZING:
        try:
            multiplier = float(receipt.proposed_action)
        except ValueError:
            return None
        return _size_trial_value(observation, multiplier)
    if receipt.skill == ChallengerSkill.EXIT:
        try:
            horizon = int(receipt.proposed_action)
        except ValueError:
            return None
        checkpoint = observation.checkpoints.get(str(horizon))
        return None if checkpoint is None else checkpoint.net_return
    checkpoint = observation.checkpoints.get(str(PRIMARY_HORIZON_SECONDS))
    if checkpoint is None or checkpoint.net_return is None:
        return None
    if receipt.proposed_action not in {"support", "veto"}:
        return None
    return 0.0 if _veto_applies(receipt) else checkpoint.net_return


def _skill_receipt_outcome_resolved(
    observation: LearningObservation | LearningEvidenceEpisode,
    receipt: ChallengerEvaluationReceipt,
) -> bool:
    """Distinguish an outcome still unfolding from a resolved unavailable outcome."""

    if receipt.skill == ChallengerSkill.EXIT:
        try:
            selected_horizon = int(receipt.proposed_action)
        except ValueError:
            return True
        baseline_horizon = RISK_LIMITS[observation.risk_mode].max_hold_seconds
        return all(
            str(horizon) in observation.checkpoints
            for horizon in {selected_horizon, baseline_horizon}
        )
    return str(PRIMARY_HORIZON_SECONDS) in observation.checkpoints


def _skill_baseline_value(
    observation: LearningObservation | LearningEvidenceEpisode,
    skill: ChallengerSkill,
) -> float | None:
    if skill == ChallengerSkill.SIZING:
        return _size_trial_value(observation, 1.0)
    if skill == ChallengerSkill.EXIT:
        checkpoint = observation.checkpoints.get(
            str(RISK_LIMITS[observation.risk_mode].max_hold_seconds)
        )
        return None if checkpoint is None else checkpoint.net_return
    checkpoint = observation.checkpoints.get(str(PRIMARY_HORIZON_SECONDS))
    return None if checkpoint is None else checkpoint.net_return


def _exit_artifact_available(artifact: ChallengerSkillArtifact) -> bool:
    return (
        exit_context.load_policy(artifact) is not None
        if exit_context.is_contextual(artifact)
        else _bounded_exit_horizon(artifact) is not None
    )


def _exit_resolution_horizons(artifact: ChallengerSkillArtifact) -> set[int | None]:
    baseline = RISK_LIMITS[artifact.risk_mode].max_hold_seconds
    # Without a frozen receipt, wait for the entire possible window; then count unavailable.
    return (
        {h for h in LEARNING_HORIZONS_SECONDS if h <= baseline}
        if exit_context.is_contextual(artifact)
        else {_bounded_exit_horizon(artifact), baseline}
    )


def _bounded_exit_horizon(artifact: ChallengerSkillArtifact) -> int | None:
    value = artifact.parameters.get("selected_horizon_seconds")
    return (
        value
        if (
            isinstance(value, int)
            and not isinstance(value, bool)
            and value in LEARNING_HORIZONS_SECONDS
            and value <= RISK_LIMITS[artifact.risk_mode].max_hold_seconds
        )
        else None
    )


def _bounded_sizing_multiplier(receipt: ChallengerEvaluationReceipt) -> float | None:
    if not receipt.in_distribution:
        return 1.0
    value = receipt.parameters.get("bounded_multiplier")
    if (
        receipt.parameters.get("bounds_policy") != "sizing-authority-v1"
        or isinstance(value, bool)
        or not isinstance(value, int | float)
        or value not in SIZING_MULTIPLIERS
    ):
        return None
    return float(value)


def _participation_values(
    observation: LearningObservation | LearningEvidenceEpisode,
    receipt: ChallengerEvaluationReceipt,
) -> tuple[float | None, float | None]:
    """Evaluate actual bounded composition; unsupported cases keep the Baseline."""
    if not receipt.baseline_actionable or receipt.evaluated_at != observation.created_at:
        return None, None
    baseline = _skill_baseline_value(observation, receipt.skill)
    if not receipt.in_distribution and receipt.skill != ChallengerSkill.EXIT:
        return baseline, baseline
    if receipt.skill == ChallengerSkill.SIZING:
        selected = _bounded_sizing_multiplier(receipt)
        if selected is None:
            return None, baseline
        return _size_trial_value(observation, selected), baseline
    sizing_version = observation.active_skill_versions.get(ChallengerSkill.SIZING.value)
    if receipt.skill == ChallengerSkill.EXIT and sizing_version:
        sizing = observation.challenger_evaluations.get(sizing_version)
        if (
            sizing is None
            or sizing.skill != ChallengerSkill.SIZING
            or sizing.evaluated_at != observation.created_at
        ):
            return None, None
        multiplier = _bounded_sizing_multiplier(sizing)
        if multiplier is None:
            return None, None
        try:
            horizon = (
                int(receipt.proposed_action)
                if receipt.in_distribution
                else RISK_LIMITS[observation.risk_mode].max_hold_seconds
            )
        except ValueError:
            return None, None
        if multiplier not in SIZING_MULTIPLIERS:
            return None, None
        return (
            _size_trial_value(observation, multiplier, horizon=horizon),
            _size_trial_value(
                observation, multiplier, horizon=RISK_LIMITS[observation.risk_mode].max_hold_seconds
            ),
        )
    return (
        _tournament_policy_value(observation, receipt) if receipt.in_distribution else baseline,
        baseline,
    )


def _challenger_cohort_key(
    risk_mode: RiskMode,
    configuration_fingerprint: str | None,
    baseline_version: str,
    feature_schema_version: str,
) -> str | None:
    if not configuration_fingerprint:
        return None
    material = "\n".join(
        (
            risk_mode.value,
            configuration_fingerprint,
            baseline_version,
            feature_schema_version,
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _skill_artifact_parts(
    artifact: ChallengerSkillArtifact,
) -> tuple[list[float], list[float], list[float]] | None:
    try:
        means = [float(value) for value in artifact.parameters["means"]]
        scales = [float(value) for value in artifact.parameters["scales"]]
        coefficients = [float(value) for value in artifact.parameters["coefficients"]]
    except (KeyError, TypeError, ValueError):
        return None
    width = len(artifact.feature_names)
    if (
        tuple(artifact.feature_names)
        not in {FEATURE_NAMES, MANIPULATION_FEATURE_NAMES, SIZING_FEATURE_NAMES}
        or len(means) != width
        or len(scales) != width
        or len(coefficients) != width + 1
        or any(not math.isfinite(value) for value in means)
        or any(not math.isfinite(value) or value <= 0 for value in scales)
        or any(not math.isfinite(value) for value in coefficients)
    ):
        return None
    return means, scales, coefficients


def _predict_skill_artifact(
    artifact: ChallengerSkillArtifact,
    features: dict[str, float],
) -> float | None:
    coach_policy = artifact.parameters.get("coach_policy")
    if isinstance(coach_policy, dict):
        kind = str(coach_policy.get("kind") or "")
        if kind == "sizing_multiplier":
            raw_multiplier = coach_policy.get("size_multiplier")
            if raw_multiplier is None:
                return None
            try:
                multiplier = float(raw_multiplier)
            except (TypeError, ValueError):
                return None
            return multiplier if multiplier in SIZING_MULTIPLIERS else None
        conditions = coach_policy.get("conditions", [])
        if not isinstance(conditions, list):
            return None
        matches = True
        for condition in conditions:
            if not isinstance(condition, dict):
                return None
            name = condition.get("feature_name")
            operator = condition.get("operator")
            threshold = condition.get("threshold")
            if not isinstance(name, str) or operator not in {"<=", ">="}:
                return None
            value = features.get(name)
            if threshold is None:
                return None
            try:
                limit = float(threshold)
            except (TypeError, ValueError):
                return None
            if value is None or not math.isfinite(value) or not math.isfinite(limit):
                return None
            matches = matches and (value <= limit if operator == "<=" else value >= limit)
        return -1.0 if matches else 1.0
    parts = _skill_artifact_parts(artifact)
    return (
        None
        if parts is None
        else _predict_named_parts(parts, features, tuple(artifact.feature_names))
    )


def _within_skill_artifact_support(
    artifact: ChallengerSkillArtifact,
    features: dict[str, float],
) -> bool:
    coach_policy = artifact.parameters.get("coach_policy")
    if isinstance(coach_policy, dict):
        kind = str(coach_policy.get("kind") or "")
        if kind == "sizing_multiplier":
            return _predict_skill_artifact(artifact, features) is not None
        conditions = coach_policy.get("conditions", [])
        return bool(
            isinstance(conditions, list)
            and conditions
            and all(
                isinstance(condition, dict)
                and isinstance(condition.get("feature_name"), str)
                and condition["feature_name"] in features
                and math.isfinite(features[condition["feature_name"]])
                for condition in conditions
            )
        )
    if artifact.model_family == StatisticalModelFamily.XGBOOST:
        try:
            means = [float(value) for value in artifact.parameters["means"]]
            scales = [float(value) for value in artifact.parameters["scales"]]
        except (KeyError, TypeError, ValueError):
            return False
        width = len(artifact.feature_names)
        if (
            tuple(artifact.feature_names)
            not in {FEATURE_NAMES, MANIPULATION_FEATURE_NAMES, SIZING_FEATURE_NAMES}
            or len(means) != width
            or len(scales) != width
            or any(not math.isfinite(value) for value in means)
            or any(not math.isfinite(value) or value <= 0 for value in scales)
        ):
            return False
        return _within_named_parts_support(
            (means, scales, [0.0] * (width + 1)),
            features,
            tuple(artifact.feature_names),
        )
    parts = _skill_artifact_parts(artifact)
    return bool(
        parts is not None
        and _within_named_parts_support(parts, features, tuple(artifact.feature_names))
    )


def _feature_vector(decision: Decision) -> dict[str, float] | None:
    values = decision.feature_snapshot
    integrity: dict[str, float] = {}
    for name in INTEGRITY_FEATURE_NAMES:
        item = values.values.get(name)
        if (
            item is None
            or item.value is None
            or isinstance(item.value, bool)
            or item.missing_reason is not None
        ):
            return None
        try:
            number = float(item.value)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(number):
            return None
        integrity[name] = _clamp(number)
    reserve_sol = max(0.0, values.number("virtual_quote_reserve_sol"))
    return {
        "opportunity": decision.score.opportunity,
        "danger": decision.score.danger,
        "execution": decision.score.execution,
        "confidence": decision.score.confidence,
        "buy_ratio": _clamp(values.number("buy_ratio_5m")),
        "wallet_breadth": _clamp(values.number("unique_wallets_5m") / 30),
        "concentration": _clamp(values.number("wallet_volume_hhi", 1.0)),
        "repetition": _clamp(values.number("repeated_amount_ratio")),
        "coordination": _clamp(values.number("same_slot_ratio")),
        "curve_progress": _clamp(values.number("curve_progress")),
        "momentum": max(-1.0, min(1.0, values.number("momentum_1m"))),
        "drawdown": _clamp(values.number("drawdown_5m")),
        "reserve_depth": _clamp(math.log1p(reserve_sol) / math.log(1_001)),
        **integrity,
    }


def _observation_features_complete(observation: LearningObservation) -> bool:
    return _features_complete(observation.features)


def _evidence_features_complete(episode: LearningEvidenceEpisode) -> bool:
    return _features_complete(episode.features)


def _features_complete(features: dict[str, float]) -> bool:
    """Validate each current value once, in the same order, without retaining a result.

    Policy selection visits many rows on every outcome boundary. Bound built-ins avoid
    repeated model-attribute access and generator dispatch for each field. Missing fields
    still short-circuit at their original position; malformed present values still fail.
    """
    try:
        return all(map(math.isfinite, map(features.__getitem__, FEATURE_NAMES)))
    except KeyError:
        return False


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _fit(
    rows: Sequence[tuple[LearningObservation | LearningEvidenceEpisode, float]],
    *,
    feature_names: tuple[str, ...] = FEATURE_NAMES,
) -> tuple[list[float], list[float], list[float]] | None:
    if not rows:
        return None
    raw = [[item.features.get(name, 0.0) for name in feature_names] for item, _ in rows]
    outcomes = [max(-1.0, min(3.0, outcome)) for _, outcome in rows]
    weights = [0.5 ** ((len(rows) - 1 - index) / 500) for index in range(len(rows))]
    weight_sum = sum(weights)
    means = [
        sum(weight * row[index] for weight, row in zip(weights, raw, strict=True)) / weight_sum
        for index in range(len(feature_names))
    ]
    scales = []
    for index, mean in enumerate(means):
        variance = (
            sum(weight * (row[index] - mean) ** 2 for weight, row in zip(weights, raw, strict=True))
            / weight_sum
        )
        # A nearly constant historical feature should not make a harmless one-basis-point
        # variation look infinitely far out of distribution. The features are normalized to
        # roughly [-1, 1], so this still makes a six-percentage-point move the minimum support
        # envelope while genuinely unfamiliar combinations fall back to the baseline.
        scales.append(max(MINIMUM_FEATURE_SCALE, math.sqrt(variance)))
    design = [
        [
            1.0,
            *[
                (value - mean) / scale
                for value, mean, scale in zip(row, means, scales, strict=True)
            ],
        ]
        for row in raw
    ]
    width = len(feature_names) + 1
    matrix = [[0.0] * width for _ in range(width)]
    target = [0.0] * width
    for weight, row, outcome in zip(weights, design, outcomes, strict=True):
        for left in range(width):
            target[left] += weight * row[left] * outcome
            for right in range(width):
                matrix[left][right] += weight * row[left] * row[right]
    matrix[0][0] += 1e-6
    for index in range(1, width):
        matrix[index][index] += 2.0
    coefficients = _solve(matrix, target)
    return (means, scales, coefficients) if coefficients is not None else None


def _solve(matrix: list[list[float]], target: list[float]) -> list[float] | None:
    size = len(target)
    augmented = [row[:] + [target[index]] for index, row in enumerate(matrix)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) < 1e-12:
            return None
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column]
            if factor == 0:
                continue
            augmented[row] = [
                value - factor * pivot_value
                for value, pivot_value in zip(augmented[row], augmented[column], strict=True)
            ]
    return [augmented[index][-1] for index in range(size)]


def _predict(model: LearningModel, features: dict[str, float]) -> float:
    return _predict_parts((model.means, model.scales, model.coefficients), features)


def _within_model_support(model: LearningModel, features: dict[str, float]) -> bool:
    if not _model_shape_valid(model):
        return False
    return _within_parts_support((model.means, model.scales, model.coefficients), features)


def _model_shape_valid(model: LearningModel) -> bool:
    width = len(FEATURE_NAMES)
    return bool(
        model.feature_names == list(FEATURE_NAMES)
        and len(model.means) == width
        and len(model.scales) == width
        and len(model.coefficients) == width + 1
        and all(math.isfinite(value) for value in model.means)
        and all(math.isfinite(value) and value > 0 for value in model.scales)
        and all(math.isfinite(value) for value in model.coefficients)
    )


def _within_parts_support(
    model: tuple[list[float], list[float], list[float]],
    features: dict[str, float],
) -> bool:
    return _within_named_parts_support(model, features, FEATURE_NAMES)


def _within_named_parts_support(
    model: tuple[list[float], list[float], list[float]],
    features: dict[str, float],
    feature_names: tuple[str, ...],
) -> bool:
    means, scales, _ = model
    if (
        len(means) != len(feature_names)
        or len(scales) != len(feature_names)
        or any(not math.isfinite(value) for value in means)
        or any(not math.isfinite(value) or value <= 0 for value in scales)
    ):
        return False
    return all(
        abs((features.get(name, 0.0) - mean) / max(scale, 1e-6)) <= MODEL_SUPPORT_Z_SCORE
        for name, mean, scale in zip(feature_names, means, scales, strict=True)
    )


def _predict_parts(
    model: tuple[list[float], list[float], list[float]],
    features: dict[str, float],
) -> float:
    return _predict_named_parts(model, features, FEATURE_NAMES)


def _predict_named_parts(
    model: tuple[list[float], list[float], list[float]],
    features: dict[str, float],
    feature_names: tuple[str, ...],
) -> float:
    means, scales, coefficients = model
    prediction = coefficients[0]
    for index, name in enumerate(feature_names):
        prediction += coefficients[index + 1] * (
            (features.get(name, 0.0) - means[index]) / scales[index]
        )
    return max(-1.0, min(10.0, prediction))


def _rmse(predictions: list[float], outcomes: list[float]) -> float:
    return math.sqrt(
        fmean(
            (prediction - outcome) ** 2
            for prediction, outcome in zip(predictions, outcomes, strict=True)
        )
    )


def _correlation(left: list[float], right: list[float]) -> float:
    if len(left) < 2:
        return 0.0
    left_mean = fmean(left)
    right_mean = fmean(right)
    numerator = sum(
        (left_value - left_mean) * (right_value - right_mean)
        for left_value, right_value in zip(left, right, strict=True)
    )
    left_sum = sum((value - left_mean) ** 2 for value in left)
    right_sum = sum((value - right_mean) ** 2 for value in right)
    denominator = math.sqrt(left_sum * right_sum)
    return 0.0 if denominator <= 0 else max(-1.0, min(1.0, numerator / denominator))


def _entry_validation_current(value: LearningModel | ChallengerSkillArtifact) -> bool:
    if isinstance(value, ChallengerSkillArtifact) and (
        value.skill != ChallengerSkill.ENTRY or value.schema_version == "challenger-skill-coach-v1"
    ):
        return True
    return value.hyperparameters.get("entry_validation_version") == ENTRY_VALIDATION_VERSION


def _skill_qualified(artifact: ChallengerSkillArtifact) -> bool:
    return (
        artifact.qualified
        and artifact.metrics.get("evidence_schema_current") is not False
        and _entry_validation_current(artifact)
        and math.isfinite(coverage_policy.artifact_minimum(artifact))
        and coverage_policy.validation_current(artifact)
    )


def _top_mean(predictions: list[float], outcomes: list[float]) -> float:
    if (
        not outcomes
        or len(predictions) != len(outcomes)
        or not all(math.isfinite(value) for value in [*predictions, *outcomes])
    ):
        raise ValueError("invalid top-group validation population")
    count = max(1, len(outcomes) // 3)
    boundary = sorted(predictions, reverse=True)[count - 1]
    selected = [
        value for score, value in zip(predictions, outcomes, strict=True) if score > boundary
    ]
    tied = [value for score, value in zip(predictions, outcomes, strict=True) if score == boundary]
    # Fractional inclusion at the boundary treats equal forecasts equally. Outcomes never
    # decide membership, and an unchanged prediction population is independent of row order.
    return (math.fsum(selected) + (count - len(selected)) * fmean(tied)) / count


def _model_summary(model: LearningModel | None) -> dict[str, Any] | None:
    if model is None:
        return None
    return {
        "version": model.version,
        "created_at": model.created_at.isoformat(),
        "model_family": model.model_family.value,
        "implementation_version": model.implementation_version,
        "recipe_version": model.recipe_version,
        "training_cutoff_at": (
            model.training_cutoff_at.isoformat() if model.training_cutoff_at else None
        ),
        "evidence_cohort_digest": model.evidence_cohort_digest,
        "payload_format": model.payload_format,
        "payload_digest": model.payload_digest,
        "outcomes_seen": model.outcomes_seen,
        "risk_mode": model.risk_mode.value if model.risk_mode is not None else None,
        "configuration_fingerprint": model.configuration_fingerprint,
        "sample_count": model.sample_count,
        "resolved_count": model.resolved_count,
        "minimum_outcome_coverage": coverage_policy.artifact_minimum(model)
        if math.isfinite(coverage_policy.artifact_minimum(model))
        else None,
        "outcome_availability_fraction": model.outcome_availability_fraction,
        "training_count": model.training_count,
        "validation_count": model.validation_count,
        "embargoed_count": model.embargoed_count,
        "validation_rmse": model.validation_rmse,
        "naive_rmse": model.naive_rmse,
        "learner_correlation": model.learner_correlation,
        "baseline_correlation": model.baseline_correlation,
        "learner_top_mean_return": model.learner_top_mean_return,
        "baseline_top_mean_return": model.baseline_top_mean_return,
        "overall_mean_return": model.overall_mean_return,
        "validation_in_distribution_fraction": model.validation_in_distribution_fraction,
        "policy_validation_count": model.policy_validation_count,
        "policy_observed_count": model.policy_observed_count,
        "policy_outcome_availability_fraction": model.policy_outcome_availability_fraction,
        "policy_supported_count": model.policy_supported_count,
        "policy_veto_count": model.policy_veto_count,
        "policy_winner_veto_count": model.policy_winner_veto_count,
        "policy_winner_veto_fraction": model.policy_winner_veto_fraction,
        "policy_mean_uplift": model.policy_mean_uplift,
        "policy_uplift_lower_bound": model.policy_uplift_lower_bound,
        "qualification_evidence_schema_version": model.qualification_evidence_schema_version,
        "qualified": model.qualified and _entry_validation_current(model),
    }


def _skill_artifact_summary(
    artifact: ChallengerSkillArtifact | None,
) -> dict[str, Any] | None:
    if artifact is None:
        return None
    return {
        "version": artifact.version,
        "codename": _challenger_codename(artifact.version, artifact.skill),
        "schema_version": artifact.schema_version,
        "created_at": artifact.created_at.isoformat(),
        "evidence_started_at": (
            artifact.evidence_started_at.isoformat() if artifact.evidence_started_at else None
        ),
        "evidence_ended_at": (
            artifact.evidence_ended_at.isoformat() if artifact.evidence_ended_at else None
        ),
        "model_family": artifact.model_family.value,
        "implementation_version": artifact.implementation_version,
        "recipe_version": artifact.recipe_version,
        "training_cutoff_at": (
            artifact.training_cutoff_at.isoformat() if artifact.training_cutoff_at else None
        ),
        "evidence_cohort_digest": artifact.evidence_cohort_digest,
        "payload_format": artifact.payload_format,
        "payload_digest": artifact.payload_digest,
        "skill": artifact.skill.value,
        "outcomes_seen": artifact.outcomes_seen,
        "sample_count": artifact.sample_count,
        "training_count": artifact.training_count,
        "validation_count": artifact.validation_count,
        "embargoed_count": artifact.embargoed_count,
        "minimum_outcome_coverage": coverage_policy.artifact_minimum(artifact)
        if math.isfinite(coverage_policy.artifact_minimum(artifact))
        else None,
        "qualified": _skill_qualified(artifact),
        "metrics": dict(artifact.metrics),
        "coverage_breakdown": coverage_breakdown(artifact.metrics, artifact.sample_count),
        "parameters": dict(artifact.parameters),
    }


def _champion_event_generations(
    state: ChallengerSkillState,
) -> list[tuple[ChallengerChampionEvent, int | None]]:
    """Derive friendly lineage numbers from recorded promotions without inventing old history."""

    generation = 0
    result: list[tuple[ChallengerChampionEvent, int | None]] = []
    for event in sorted(state.champion_journey, key=lambda item: item.occurred_at):
        if event.kind == "first_champion" and generation == 0:
            generation = 1
        elif event.kind == "promoted":
            generation = max(1, generation + 1)
        result.append((event, generation or None))
    return result


def _champion_generation(state: ChallengerSkillState) -> int | None:
    generations = _champion_event_generations(state)
    return generations[-1][1] if generations else None


def _finite_coverage(value: float) -> float | None:
    return value if math.isfinite(value) else None


def _coverage_proof_gates(
    artifact: ChallengerSkillArtifact | LearningModel,
    gates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if coverage_policy.POLICY_KEYS.intersection(artifact.hyperparameters):
        fresh = coverage_policy.validation_current(artifact)
        skill = artifact.skill.value if isinstance(artifact, ChallengerSkillArtifact) else "entry"
        gates.append(
            {
                "id": f"{skill}_coverage_fresh_validation",
                "label": "Validation after requirement change",
                "current": fresh,
                "target": True,
                "comparison": "=",
                "state": "passed" if fresh else "not_met",
                "unit": "boolean",
                "detail": "The validation window must start after this coverage "
                "requirement was saved.",
            }
        )
    return _finite_proof_gates(gates)


def _finite_proof_gates(gates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep explanatory gates JSON-safe without adding checks or changing proof."""
    for gate in gates:
        for key in ("current", "target"):
            value = gate.get(key)
            if isinstance(value, float) and not math.isfinite(value):
                gate[key] = None
                gate["state"] = "not_met"
    return gates


def _promotion_limits(usable: int, incumbent_vetoes: int) -> tuple[int, int]:
    return incumbent_vetoes + max(1, usable // 20), max(1, int(usable * 0.35))


def _promotion_blockers(proof: dict[str, Any]) -> list[str]:
    """Explain recorded common-forward operands only for the matching battle policy."""
    if proof.get("proof_version") != TOURNAMENT_PROOF_VERSION or proof.get("result") not in {
        "promoted",
        "collecting",
        "inconclusive",
        "rejected",
    }:
        return []
    usable = proof.get("common_usable_count", -1)
    losing = proof.get("candidate_harm_count", -1)
    vetoes = proof.get("candidate_winner_vetoes", -1)
    previous = proof.get("champion_winner_vetoes", -1)
    lower = proof.get("uplift_lower_bound")
    coverage = proof.get("availability_fraction")
    required = coverage_policy.saved_minimum(proof)
    if not all(type(v) is int and v >= 0 for v in (usable, losing, vetoes, previous)):
        return ["Incomplete contest evidence"]
    reasons = []
    max_vetoes, max_harm = _promotion_limits(usable, previous)
    if usable < TOURNAMENT_MINIMUM_COMMON_OUTCOMES:
        reasons.append(f"Need {TOURNAMENT_MINIMUM_COMMON_OUTCOMES} usable shared outcomes")
    if not isinstance(coverage, int | float) or not coverage >= required:
        reasons.append("Insufficient shared coverage")
    if not isinstance(lower, int | float) or not lower > 0:
        reasons.append("Positive lower bound against the incumbent required")
    if vetoes > max_vetoes:
        reasons.append("Too many additional winners vetoed")
    if losing > max_harm:
        reasons.append("Too many worse outcomes")
    return reasons


def _skill_qualification_gates(
    skill: ChallengerSkill,
    artifact: ChallengerSkillArtifact | None,
) -> list[dict[str, Any]]:
    if skill == ChallengerSkill.ENTRY and artifact and not coverage_policy.is_coach(artifact):
        return _entry_family_proof_gates(artifact)
    return _skill_policy_gates(skill, artifact)


def _skill_policy_gates(
    skill: ChallengerSkill,
    artifact: ChallengerSkillArtifact | None,
) -> list[dict[str, Any]]:
    def number(name: str) -> float | None:
        if artifact is None:
            return None
        value = artifact.metrics.get(name)
        return (
            float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None
        )

    def gate(
        gate_id: str,
        label: str,
        current: float | int | bool | None,
        target: float | int | bool | None,
        comparison: str,
        passed: bool,
        unit: str,
    ) -> dict[str, Any]:
        return {
            "id": f"{skill.value}_{gate_id}",
            "label": label,
            "current": current,
            "target": target,
            "comparison": comparison,
            "state": "passed"
            if passed
            else "collecting"
            if current is None or target is None
            else "not_met",
            "unit": unit,
            "detail": "Server-authoritative, chronological proof for this skill only.",
        }

    if artifact is None:
        return [
            gate(
                "samples",
                "Forward evidence",
                None,
                HOLD_TIMING_MINIMUM_SAMPLES
                if skill == ChallengerSkill.EXIT
                else MINIMUM_TRAINING_SAMPLES,
                ">=",
                False,
                "count",
            )
        ]
    specifications: tuple[tuple[str, str, float | int, str, str], ...]
    if coverage_policy.is_coach(artifact):
        # The artifact preserves the handoff, not all original experiment thresholds.
        # The matching Coach experiment owns those gates. Ordinary fit metrics do
        # not apply and would incorrectly show permanent evidence collection.
        seeded = artifact.metrics.get("coach_seeded")
        qualified = _skill_qualified(artifact)
        return [
            gate(
                "coach_handoff",
                "Coach research handoff",
                seeded if isinstance(seeded, bool) else None,
                True,
                "=",
                seeded is True,
                "boolean",
            ),
            gate("qualified", "Independent proof", qualified, True, "=", qualified, "boolean"),
        ]
    if skill == ChallengerSkill.ENTRY:
        specifications = (
            (
                "policy_outcome_availability",
                "Executable coverage",
                coverage_policy.artifact_minimum(artifact),
                ">=",
                "fraction",
            ),
            ("policy_samples", "Policy outcomes", 20, ">=", "count"),
            ("policy_supported", "Supported cases", 10, ">=", "count"),
            ("policy_vetoes", "Tested vetoes", 5, ">=", "count"),
            (
                "policy_winner_veto_fraction",
                "Winner veto rate",
                0.35,
                "<=",
                "fraction",
            ),
            ("policy_uplift_lower", "Conservative value", 0.0, ">", "fraction"),
        )
    elif skill == ChallengerSkill.MANIPULATION:
        specifications = (
            (
                "outcome_availability",
                "Executable coverage",
                coverage_policy.artifact_minimum(artifact),
                ">=",
                "fraction",
            ),
            ("in_distribution_fraction", "Familiar evidence", 0.90, ">=", "fraction"),
            ("policy_samples", "Policy outcomes", 20, ">=", "count"),
            (
                "policy_outcome_availability",
                "Policy coverage",
                coverage_policy.artifact_minimum(artifact),
                ">=",
                "fraction",
            ),
            ("policy_supported", "Supported cases", ENTRY_MINIMUM_POLICY_SUPPORTED, ">=", "count"),
            ("policy_vetoes", "Tested vetoes", 5, ">=", "count"),
            ("policy_uplift_lower", "Conservative value", 0.0, ">", "fraction"),
            (
                "policy_winner_veto_fraction",
                "Winner veto rate",
                0.35,
                "<=",
                "fraction",
            ),
        )
    elif skill == ChallengerSkill.SIZING:
        specifications = (
            (
                "outcome_availability",
                "Executable coverage",
                coverage_policy.artifact_minimum(artifact),
                ">=",
                "fraction",
            ),
            ("in_distribution_fraction", "Familiar evidence", 0.90, ">=", "fraction"),
            ("policy_samples", "Policy outcomes", 20, ">=", "count"),
            ("policy_changes", "Tested size changes", 5, ">=", "count"),
            ("uplift_lower_bound", "Conservative value", 0.0, ">", "fraction"),
            ("harm_fraction", "Harm rate", 0.35, "<=", "fraction"),
        )
    else:
        specifications = (
            (
                "validation_availability_fraction",
                "Executable coverage",
                coverage_policy.artifact_minimum(artifact),
                ">=",
                "fraction",
            ),
            (
                "validation_uplift_lower_bound",
                "Conservative timing value",
                0.01,
                ">=",
                "fraction",
            ),
        )
    gates: list[dict[str, Any]] = []
    if (
        skill == ChallengerSkill.EXIT
        and not exit_context.is_contextual(artifact)
        and artifact.schema_version in {"challenger-skill-v1", CHALLENGER_SKILL_SCHEMA_VERSION}
    ):
        # Explain the original operands, including the addition before comparison.
        # Rounding a difference first can disagree with the actual eligibility gate.
        baseline = artifact.parameters.get("baseline_horizon_seconds")
        selected = artifact.parameters.get("selected_horizon_seconds")
        earlier = selected < baseline if type(selected) is int and type(baseline) is int else None
        gates.append(
            gate(
                "earlier_review",
                "Earlier than Baseline",
                earlier,
                True,
                "=",
                earlier is True,
                "boolean",
            )
        )
        baseline_value = number("baseline_training_utility")
        selected_value = number("selected_training_utility")
        target_value = (
            baseline_value + HOLD_TIMING_MINIMUM_UPLIFT if baseline_value is not None else None
        )
        gates.append(
            gate(
                "training_value",
                "Training timing value",
                selected_value,
                target_value,
                ">=",
                selected_value is not None
                and target_value is not None
                and selected_value >= target_value,
                "fraction",
            )
        )
    if skill == ChallengerSkill.EXIT and exit_context.is_contextual(artifact):
        specifications += (
            ("selected_training_uplift", "Training timing value", 0.01, ">=", "fraction"),
            ("usable_validation_count", "Usable validation outcomes", 20, ">=", "count"),
            (
                "reference_availability_fraction",
                "Fixed-reference coverage",
                coverage_policy.artifact_minimum(artifact),
                ">=",
                "fraction",
            ),
            ("reference_uplift_lower_bound", "Advantage over fixed timing", 0.01, ">=", "fraction"),
            ("in_distribution_fraction", "Familiar entry context", 0.90, ">=", "fraction"),
            ("policy_changes", "Earlier reviews tested", 5, ">=", "count"),
            ("harm_fraction", "Harm rate", 0.35, "<=", "fraction"),
        )
    for gate_id, label, target, comparison, unit in specifications:
        current = number(gate_id)
        passed = bool(
            current is not None
            and (
                current <= target
                if comparison == "<="
                else current > target
                if comparison == ">"
                else current >= target
            )
        )
        gates.append(gate(gate_id, label, current, target, comparison, passed, unit))
    gates.append(
        gate(
            "qualified",
            "Independent proof",
            _skill_qualified(artifact),
            True,
            "=",
            _skill_qualified(artifact),
            "boolean",
        )
    )
    return _coverage_proof_gates(artifact, gates)


def _entry_family_proof_gates(
    artifact: ChallengerSkillArtifact | None,
    *,
    source: LearningModel | None = None,
) -> list[dict[str, Any]]:
    """Explain saved family evidence under the current validation contract."""
    if artifact is None:
        return []
    metrics = dict(artifact.metrics)
    if (
        artifact.model_family == StatisticalModelFamily.LINEAR
        and source is not None
        and artifact.version == f"{SKILL_ARTIFACT_VERSION_PREFIX}entry-{source.version}"
        and source.risk_mode == artifact.risk_mode
        and source.configuration_fingerprint == artifact.configuration_fingerprint
    ):
        metrics.setdefault("in_distribution_fraction", source.validation_in_distribution_fraction)
        metrics.setdefault("baseline_top_return", source.baseline_top_mean_return)

    def number(name: str) -> float | None:
        value = metrics.get(name)
        return (
            float(value)
            if isinstance(value, int | float)
            and not isinstance(value, bool)
            and math.isfinite(value)
            else None
        )

    naive = number("naive_rmse")
    baseline_rank = number("baseline_rank_fit")
    baseline_top = number("baseline_top_return")
    specifications: list[tuple[str, str, float | None, str, str, str]] = [
        (
            "outcome_availability",
            "Model outcome coverage",
            coverage_policy.artifact_minimum(artifact),
            ">=",
            "fraction",
            "Usable, fee-inclusive outcomes in this artifact's fitted cohort.",
        ),
        (
            "validation_rmse",
            "Validation error",
            naive * (1 - ENTRY_MINIMUM_RMSE_RELATIVE_IMPROVEMENT) if naive is not None else None,
            "<=",
            "number",
            "This artifact must improve on its untouched naive forecast by at least 2%.",
        ),
        (
            "rank_fit",
            "Forward rank fit",
            max(0.10, baseline_rank + 0.03) if baseline_rank is not None else None,
            ">=",
            "number",
            "Forward ranking must improve on the Baseline association.",
        ),
        (
            "top_return",
            "Top-group return",
            ENTRY_MINIMUM_TOP_RETURN,
            ">=",
            "fraction",
            "The highest-ranked untouched group must remain positive after costs.",
        ),
        (
            "top_uplift",
            "Top-group uplift",
            ENTRY_MINIMUM_TOP_UPLIFT,
            ">=",
            "fraction",
            "Improvement over the Baseline top group on the same held-out evidence.",
        ),
        (
            "in_distribution_fraction",
            "Familiar evidence",
            ENTRY_MINIMUM_IN_DISTRIBUTION_FRACTION,
            ">=",
            "fraction",
            "Validation evidence inside learned support. "
            "Unrecorded historical values stay unknown.",
        ),
    ]
    gates = []
    if not _entry_validation_current(artifact) or metrics.get("evidence_schema_current") is False:
        gates.append(
            {
                "id": "entry_evidence_contract",
                "label": "Current validation and economic proof",
                "current": False,
                "target": True,
                "comparison": "=",
                "unit": "boolean",
                "state": "not_met",
                "detail": "Preserved historical evidence requires a new compatible fit.",
            }
        )
    for name, label, target, comparison, unit, detail in specifications:
        current = number(name)
        if name == "top_uplift":
            # Compare exactly as both trainers do. Subtracting before comparison
            # can reject equality. Old artifacts may retain only the difference.
            if baseline_top is not None:
                current = number("top_return")
                target = baseline_top + ENTRY_MINIMUM_TOP_UPLIFT
                label = "Top return vs Baseline plus required uplift"
            elif current is not None and math.isclose(current, ENTRY_MINIMUM_TOP_UPLIFT):
                current = None
                detail = "Original Baseline operand unavailable at the rounding boundary."
        known = current is not None and target is not None
        passed = (
            current is not None
            and target is not None
            and (current <= target if comparison == "<=" else current >= target)
        )
        gates.append(
            {
                "id": f"entry_{name}",
                "label": label,
                "current": current,
                "target": target,
                "comparison": comparison,
                "unit": unit,
                "detail": detail,
                "state": "passed" if passed else "not_met" if known else "collecting",
            }
        )
    if artifact.model_family == StatisticalModelFamily.XGBOOST:
        earned = metrics.get("complexity_earned")
        current = earned if isinstance(earned, bool) else None
        gates.append(
            {
                "id": "entry_complexity_earned",
                "label": "Improvement over Linear",
                "current": current,
                "target": True,
                "comparison": "=",
                "unit": "boolean",
                "state": "passed"
                if current is True
                else "not_met"
                if current is False
                else "collecting",
                "detail": f"Saved validation check: at least {NONLINEAR_COMPLEXITY_MARGIN:.0%} "
                "lower error than the paired Linear model. The latest unrelated Linear "
                "generation is not substituted.",
            }
        )
    # Reuse the existing policy check definitions, but do not coerce unknown/non-finite evidence.
    for gate in _skill_policy_gates(ChallengerSkill.ENTRY, artifact):
        gate = dict(gate)
        if gate["id"] != "entry_qualified":
            raw = gate["current"]
            if raw is not None and not math.isfinite(raw):
                gate.update(current=None, state="collecting")
        else:
            gate["detail"] = (
                "The saved engine qualification result for this exact artifact. "
                "Passing individual displayed checks alone does not award a crown."
            )
        gates.append(gate)
    # The skill list already includes coverage freshness. Only sanitize the final
    # combined list here, including unavailable targets from malformed policy metadata.
    return _finite_proof_gates(gates)


def _entry_qualification_gates(
    model: LearningModel | None,
    *,
    usable_outcomes: int,
    current_availability: dict[str, Any],
    activation_available: bool,
) -> list[dict[str, Any]]:
    """Describe existing learner gates without making the UI reimplement policy."""

    saved_requirement = (
        coverage_policy.artifact_minimum(model)
        if model is not None
        else float(current_availability["minimum_fraction"])
    )

    def gate(
        gate_id: str,
        label: str,
        current: float | int | bool | None,
        target: float | int | bool,
        comparison: str,
        passed: bool,
        unit: str,
        detail: str,
    ) -> dict[str, Any]:
        return {
            "id": gate_id,
            "label": label,
            "current": current,
            "target": target,
            "comparison": comparison,
            "state": "passed" if passed else "collecting" if current is None else "not_met",
            "unit": unit,
            "detail": detail,
        }

    gates = [
        gate(
            "usable_outcomes",
            "Usable outcomes",
            usable_outcomes,
            MINIMUM_TRAINING_SAMPLES,
            ">=",
            usable_outcomes >= MINIMUM_TRAINING_SAMPLES,
            "count",
            "Fee-inclusive five-minute outcomes available for the current risk and provider setup.",
        )
    ]
    if model is None:
        pending = (
            (
                "model_outcome_availability",
                "Model outcome coverage",
                saved_requirement,
                "fraction",
            ),
            ("validation_error", "Validation error", 0.0, "number"),
            ("rank_fit", "Forward rank fit", 0.0, "number"),
            ("top_return", "Top-group return", ENTRY_MINIMUM_TOP_RETURN, "fraction"),
            ("top_uplift", "Top-group uplift", ENTRY_MINIMUM_TOP_UPLIFT, "fraction"),
            (
                "in_distribution",
                "Familiar evidence",
                ENTRY_MINIMUM_IN_DISTRIBUTION_FRACTION,
                "fraction",
            ),
            ("policy_samples", "Actionable policy outcomes", ENTRY_MINIMUM_POLICY_SAMPLES, "count"),
            (
                "policy_outcome_availability",
                "Policy outcome coverage",
                saved_requirement,
                "fraction",
            ),
            (
                "policy_supported",
                "Familiar policy cases",
                ENTRY_MINIMUM_POLICY_SUPPORTED,
                "count",
            ),
            ("policy_vetoes", "Tested vetoes", ENTRY_MINIMUM_POLICY_VETOES, "count"),
            (
                "policy_winner_veto_fraction",
                "Winner veto rate",
                ENTRY_MAXIMUM_WINNER_VETO_FRACTION,
                "fraction",
            ),
            (
                "policy_uplift_floor",
                "Conservative veto value",
                ENTRY_MINIMUM_POLICY_UPLIFT,
                "fraction",
            ),
        )
        gates.extend(
            gate(
                gate_id,
                label,
                None,
                target,
                (
                    "<="
                    if gate_id in {"validation_error", "policy_winner_veto_fraction"}
                    else ">"
                    if gate_id == "policy_uplift_floor"
                    else ">="
                ),
                False,
                unit,
                "Available after the first chronological challenger is fitted.",
            )
            for gate_id, label, target, unit in pending
        )
    else:
        error_target = model.naive_rmse * (1 - ENTRY_MINIMUM_RMSE_RELATIVE_IMPROVEMENT)
        rank_target = max(0.10, model.baseline_correlation + 0.03)
        top_target = model.baseline_top_mean_return + ENTRY_MINIMUM_TOP_UPLIFT
        gates.extend(
            [
                gate(
                    "model_outcome_availability",
                    "Model outcome coverage",
                    model.outcome_availability_fraction,
                    saved_requirement,
                    ">=",
                    model.outcome_availability_fraction >= saved_requirement,
                    "fraction",
                    "Enough modeled entries had executable, fee-inclusive outcomes.",
                ),
                gate(
                    "validation_error",
                    "Validation error",
                    model.validation_rmse,
                    error_target,
                    "<=",
                    model.validation_rmse <= error_target,
                    "number",
                    "The challenger must beat the untouched naive forecast by at least 2%.",
                ),
                gate(
                    "rank_fit",
                    "Forward rank fit",
                    model.learner_correlation,
                    rank_target,
                    ">=",
                    model.learner_correlation >= rank_target,
                    "number",
                    "Forward ranking must be useful and improve on the Baseline association.",
                ),
                gate(
                    "top_return",
                    "Top-group return",
                    model.learner_top_mean_return,
                    ENTRY_MINIMUM_TOP_RETURN,
                    ">=",
                    model.learner_top_mean_return >= ENTRY_MINIMUM_TOP_RETURN,
                    "fraction",
                    "The highest-ranked untouched group must remain positive after costs.",
                ),
                gate(
                    "top_uplift",
                    "Top return vs Baseline plus required uplift",
                    model.learner_top_mean_return,
                    top_target,
                    ">=",
                    model.learner_top_mean_return >= top_target,
                    "fraction",
                    "The challenger top group must improve on the Baseline top group.",
                ),
                gate(
                    "in_distribution",
                    "Familiar evidence",
                    model.validation_in_distribution_fraction,
                    ENTRY_MINIMUM_IN_DISTRIBUTION_FRACTION,
                    ">=",
                    model.validation_in_distribution_fraction
                    >= ENTRY_MINIMUM_IN_DISTRIBUTION_FRACTION,
                    "fraction",
                    "Almost all validation evidence must remain inside learned support.",
                ),
                gate(
                    "policy_samples",
                    "Actionable policy outcomes",
                    model.policy_validation_count,
                    ENTRY_MINIMUM_POLICY_SAMPLES,
                    ">=",
                    model.policy_validation_count >= ENTRY_MINIMUM_POLICY_SAMPLES,
                    "count",
                    "Only Baseline entries that could really have acted count toward veto proof.",
                ),
                gate(
                    "policy_outcome_availability",
                    "Policy outcome coverage",
                    model.policy_outcome_availability_fraction,
                    saved_requirement,
                    ">=",
                    model.policy_outcome_availability_fraction >= saved_requirement,
                    "fraction",
                    "Missing or stale exits stay unknown and reduce proof coverage.",
                ),
                gate(
                    "policy_supported",
                    "Familiar policy cases",
                    model.policy_supported_count,
                    ENTRY_MINIMUM_POLICY_SUPPORTED,
                    ">=",
                    model.policy_supported_count >= ENTRY_MINIMUM_POLICY_SUPPORTED,
                    "count",
                    "Enough Policy cases must be within learned support; "
                    "these may be kept or vetoed.",
                ),
                gate(
                    "policy_vetoes",
                    "Tested vetoes",
                    model.policy_veto_count,
                    ENTRY_MINIMUM_POLICY_VETOES,
                    ">=",
                    model.policy_veto_count >= ENTRY_MINIMUM_POLICY_VETOES,
                    "count",
                    "The proposed protection must be exercised often enough to judge.",
                ),
                gate(
                    "policy_winner_veto_fraction",
                    "Winner veto rate",
                    model.policy_winner_veto_fraction,
                    ENTRY_MAXIMUM_WINNER_VETO_FRACTION,
                    "<=",
                    model.policy_winner_veto_fraction <= ENTRY_MAXIMUM_WINNER_VETO_FRACTION,
                    "fraction",
                    "A protection that discards too many profitable entries cannot qualify.",
                ),
                gate(
                    "policy_uplift_floor",
                    "Conservative veto value",
                    model.policy_uplift_lower_bound,
                    ENTRY_MINIMUM_POLICY_UPLIFT,
                    ">",
                    model.policy_uplift_lower_bound is not None
                    and model.policy_uplift_lower_bound > ENTRY_MINIMUM_POLICY_UPLIFT,
                    "fraction",
                    "The confidence-adjusted value of the tested veto policy must be positive.",
                ),
            ]
        )
    gates.append(
        gate(
            "current_outcome_availability",
            "Current executable coverage",
            float(current_availability["availability_fraction"]),
            float(current_availability["minimum_fraction"]),
            ">=",
            float(current_availability["availability_fraction"])
            >= float(current_availability["minimum_fraction"]),
            "fraction",
            "Recent evidence must still be observable when the user chooses to activate.",
        )
    )
    gates.append(
        gate(
            "current_observed_outcomes",
            "Current coverage sample",
            int(current_availability["observed_count"]),
            MINIMUM_TRAINING_SAMPLES,
            ">=",
            int(current_availability["observed_count"]) >= MINIMUM_TRAINING_SAMPLES,
            "count",
            "Coverage needs a full recent sample before it can support activation.",
        )
    )
    gates.append(
        gate(
            "activation_ready",
            "Final safety approval",
            activation_available,
            True,
            "=",
            activation_available,
            "boolean",
            "The newest artifact, context, suspension history, and all proof gates agree.",
        )
    )
    return _coverage_proof_gates(model, gates) if model is not None else gates


def _lessons(model: LearningModel | None) -> list[dict[str, Any]]:
    if model is None or len(model.coefficients) != len(model.feature_names) + 1:
        return []
    ranked = sorted(
        zip(model.feature_names, model.coefficients[1:], strict=True),
        key=lambda item: abs(item[1]),
        reverse=True,
    )
    return [
        {
            "feature": feature,
            "label": FEATURE_LABELS.get(feature, feature.replace("_", " ")),
            "effect": "helped" if coefficient > 0 else "hurt",
            "coefficient": coefficient,
        }
        for feature, coefficient in ranked[:5]
    ]
