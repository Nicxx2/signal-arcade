export type RiskMode = "safe" | "balanced" | "aggressive";
export type ProfileTransitionStrategy = "finish_safely" | "end_now";
export type DecisionAction = "enter" | "watch" | "pass" | "abstain";
export type QuoteCurrency = "SOL" | "USDC";
export type LearningMode = "off" | "shadow" | "active";
export type AiDecisionMode = "off" | "shadow" | "guarded";

export type DrawdownPolicyKind = "default" | "custom" | "disabled";

export interface DrawdownPolicy {
  kind: DrawdownPolicyKind;
  custom_threshold_bps: number | null;
}

export interface SeasonProfile {
  schema_version: number;
  provenance: "exact";
  risk_mode: RiskMode;
  risk_policy_version: string;
  baseline_version?: string;
  integrity_policy_version?: string;
  sizing_policy_version?: string;
  risk_limits: Record<string, number | string>;
  drawdown_policy: DrawdownPolicy;
  effective_drawdown_bps: number | null;
  profile_fingerprint: string;
  learning_fingerprint: string | null;
  locked_at: string | null;
}

export interface DataValue {
  value: number | string | boolean | null;
  unit: string;
  as_of: string;
  sources: string[];
  freshness_seconds: number;
  quality: number;
  missing_reason: string | null;
}

export interface FeatureSnapshot {
  mint: string;
  symbol: string;
  name: string;
  venue: string;
  computed_at: string;
  values: Record<string, DataValue>;
  data_confidence: number;
  hard_flags: string[];
}

export interface DecisionSkillReceipt {
  artifact_version: string;
  skill: string;
  evaluated_at: string;
  prediction: number | null;
  conservative_value: number | null;
  in_distribution: boolean;
  proposed_action: string;
  baseline_actionable: boolean;
  parameters?: Record<string, number | boolean | string | null>;
}

export interface Decision {
  decision_id: string;
  mint: string;
  symbol: string;
  created_at: string;
  action: DecisionAction;
  risk_mode: RiskMode;
  score: {
    opportunity: number;
    danger: number;
    execution: number;
    confidence: number;
    net_edge_index: number;
    composite: number;
  };
  reasons: string[];
  blockers: string[];
  feature_snapshot: FeatureSnapshot;
  model_version: string;
  season_id: string | null;
  season_profile_fingerprint?: string | null;
  configuration_fingerprint: string | null;
  planned_order_size_sol: number | null;
  challenger_assessments?: Record<string, DecisionSkillReceipt>;
  integrity_assessment?: {
    policy_version: string;
    state: "clean" | "uncertain" | "suspicious" | "severe";
    score: number;
    coverage: number;
    sample_count: number;
    category_count: number;
    categories: string[];
    evidence: string[];
  } | null;
  sizing_assessment?: {
    policy_version: string;
    base_size_sol: number;
    desired_size_sol: number;
    selected_size_sol: number;
    account_allocation_fraction: number;
    constraints: string[];
    reasons: string[];
  } | null;
  learning_assessment: {
    model_version: string;
    predicted_net_return: number;
    conservative_net_return: number;
    validation_rmse: number;
    applied: boolean;
    verdict: string;
  } | null;
}

export interface ExitAssessment {
  policy_version: string;
  evaluated_at: string;
  action: "hold" | "wait" | "exit";
  reason: string;
  support_score: number;
  pnl_fraction: number;
  peak_return_fraction: number;
  drawdown_from_peak_fraction: number;
  age_seconds: number;
  soft_hold_seconds: number;
  hard_hold_seconds: number;
  evidence: string[];
}

export interface Position {
  // Legacy field names: these use the portfolio's quote currency and decimals.
  position_id: string;
  mint: string;
  symbol: string;
  token_units: number;
  entry_cost_lamports: number;
  book_value_lamports: number;
  opened_at: string;
  last_mark_lamports: number;
  unrealized_pnl_lamports: number;
  last_marked_at: string | null;
  mark_age_seconds: number | null;
  mark_is_stale: boolean;
  mark_is_executable: boolean;
  mark_blockers: string[];
  market_status: "active" | "exit_blocked" | "dormant";
  risk_mode_at_entry: RiskMode | null;
  baseline_version_at_entry?: string;
  peak_mark_lamports: number;
  peak_marked_at: string | null;
  exit_assessment: ExitAssessment | null;
  integrity_warning_count?: number;
  integrity_warning_since?: string | null;
  integrity_last_warning_at?: string | null;
  integrity_last_evaluated_at?: string | null;
  integrity_last_state?: "clean" | "uncertain" | "suspicious" | "severe";
}

export interface Order {
  order_id: string;
  mint: string;
  symbol: string;
  side: "buy" | "sell";
  status: string;
  requested_sol_lamports: number;
  requested_token_units: number;
  reserved_account_minor: number;
  created_at: string;
  fill_after: string;
  baseline_version_at_entry?: string;
}

export interface Fill {
  fill_id: string;
  order_id: string;
  mint: string;
  symbol: string;
  side: "buy" | "sell";
  filled_at: string;
  token_units: number;
  gross_sol_lamports: number;
  protocol_fee_lamports: number;
  network_fee_lamports: number;
  net_sol_lamports: number;
  price_impact_fraction: number;
  latency_ms: number;
  venue: string;
  execution_model_version?: string;
  execution_fee_provenance?: Record<string, unknown> | null;
  reserve_snapshot?: {
    observed_at: string;
    event_id: string | null;
    signature: string | null;
    slot: number;
    source: string;
    venue: string;
    quote_mint: string;
    virtual_token_reserves: number;
    virtual_quote_reserves: number;
    real_token_reserves: number;
    real_quote_reserves: number | null;
    fee_bps: number;
  } | null;
  assumptions: string[];
  account_currency: QuoteCurrency;
  account_decimals: number;
  account_gross_minor: number;
  account_protocol_fee_minor: number;
  account_network_fee_minor: number;
  account_net_minor: number;
  sol_usd_price: number | null;
  exit_assessment: ExitAssessment | null;
  position_opened_at: string | null;
  entry_risk_mode: RiskMode | null;
  peak_account_minor: number;
  realized_return_fraction: number | null;
  peak_return_fraction: number | null;
}

export interface Portfolio {
  // Legacy *_lamports values are minor units: lamports for SOL, micro-USDC for USDC.
  initialized: boolean;
  quote_currency: QuoteCurrency;
  quote_decimals: number;
  cash_lamports: number;
  reserved_cash_lamports: number;
  available_cash_lamports: number;
  invested_value_lamports: number;
  last_known_invested_value_lamports: number;
  stale_invested_value_lamports: number;
  stale_position_count: number;
  route_blocked_invested_value_lamports: number;
  route_blocked_position_count: number;
  excluded_invested_value_lamports: number;
  excluded_position_count: number;
  starting_lamports: number;
  equity_lamports: number;
  last_known_equity_lamports: number;
  realized_pnl_lamports: number;
  unrealized_pnl_lamports: number;
  drawdown_fraction: number;
  risk_halted: boolean;
  risk_halt_reason: string | null;
  positions: Position[];
  pending_orders: Order[];
}

export interface EquityPoint {
  recorded_at: string;
  equity_lamports: number;
  cash_lamports: number;
  kind?: "checkpoint" | "hourly_close";
  period_end?: string;
  high_equity_lamports?: number;
  low_equity_lamports?: number;
}

export interface ProviderQuota {
  calls_this_month: number;
  projected_monthly_calls: number;
  monthly_limit: number | null;
  requests_per_minute: number;
  effective_requests_per_minute: number;
  reserve_fraction: number;
  monthly_pacing: boolean;
  billable: boolean;
  billable_allowed: boolean;
}

export interface ProviderPolicy {
  label: string;
  requests_per_minute: number;
  monthly_limit: number | null;
  reserve_fraction: number;
  paid_mode: boolean;
}

export interface ProviderPreset {
  id: string;
  label: string;
  requests_per_minute: number;
  monthly_limit: number | null;
  paid_mode: boolean;
}

export interface ProviderView {
  active: boolean;
  endpoint: string;
  stream_endpoint?: string;
  http_source?: "saved_override" | "environment_default";
  stream_source?: "saved_override" | "environment_default";
  stream_fallback_active?: boolean;
  custom_endpoint?: boolean;
  api_key_configured?: boolean;
  model?: string;
  policy: ProviderPolicy;
}

export interface ProviderSettings {
  providers: Record<"solana" | "dexscreener" | "jupiter" | "ollama", ProviderView>;
  presets: Record<string, ProviderPreset[]>;
  secret_store_error: string | null;
  notes: Record<string, string>;
}

export interface ProviderConfiguration {
  solana: ProviderPolicy;
  dexscreener: ProviderPolicy;
  jupiter: ProviderPolicy;
  ollama: ProviderPolicy;
}

export interface ProviderSettingsUpdate {
  configuration: ProviderConfiguration;
  secrets: {
    solana_http?: string;
    solana_ws?: string;
    jupiter_base?: string;
    jupiter_api_key?: string;
    ollama_url?: string;
    ollama_model?: string;
    clear: string[];
  };
}

export interface LearningModelSummary {
  version: string;
  created_at: string;
  model_family?: "linear" | "xgboost" | "deterministic";
  implementation_version?: string;
  recipe_version?: string;
  training_cutoff_at?: string | null;
  evidence_cohort_digest?: string | null;
  payload_format?: "inline" | "json" | "ubj";
  payload_digest?: string | null;
  outcomes_seen: number;
  risk_mode: RiskMode | null;
  configuration_fingerprint: string | null;
  sample_count: number;
  resolved_count: number;
  outcome_availability_fraction: number;
  training_count: number;
  validation_count: number;
  embargoed_count: number;
  validation_rmse: number;
  naive_rmse: number;
  learner_correlation: number;
  baseline_correlation: number;
  learner_top_mean_return: number;
  baseline_top_mean_return: number;
  overall_mean_return: number;
  validation_in_distribution_fraction: number;
  policy_validation_count: number;
  policy_observed_count: number;
  policy_outcome_availability_fraction: number;
  policy_supported_count: number;
  policy_veto_count: number;
  policy_winner_veto_count: number;
  policy_winner_veto_fraction: number;
  policy_mean_uplift: number | null;
  policy_uplift_lower_bound: number | null;
  qualification_evidence_schema_version: string | null;
  qualified: boolean;
}

export interface ReadinessGate {
  id: string;
  label: string;
  current: number | boolean | null;
  target: number | boolean | null;
  comparison: ">=" | "<=" | ">" | "=";
  state: "passed" | "collecting" | "not_met";
  unit: "count" | "fraction" | "number" | "boolean" | "milliseconds";
  detail: string;
}

export interface ChallengerSkillStatus {
  activation_blockers?: string[];
  promotion_blockers?: string[];
  latest_policy_unchanged?: boolean;
  suspension?: {
    reason: string | null; since: string | null;
    status: "waiting" | "collecting" | "passed" | "failed" | "context_changed" | "policy_changed" | "blocked" | "restored";
    enrolled_count: number; observed_count: number; usable_count: number;
    minimum_availability_fraction?: number | null;
    availability_fraction: number; window_size: number; restored_at: string | null;
    failed_checks?: string[] | null;
  } | null;
  support_proof?: { minimum_availability_fraction?: number | null; artifact_version: string; ready: boolean; usable_count: number; observed_count: number; availability_fraction: number; uplift_lower_bound: number | null } | null;
  skill: "entry" | "manipulation" | "sizing" | "exit";
  label: string;
  state: "collecting" | "collecting_proof" | "candidate_testing" | "qualified" | "active" | "suspended";
  latest_candidate: {
    version: string;
    schema_version?: string;
    evidence_started_at?: string | null;
    evidence_ended_at?: string | null;
    codename?: string;
    created_at: string;
    model_family?: "linear" | "xgboost" | "deterministic";
    implementation_version?: string;
    recipe_version?: string;
    training_cutoff_at?: string | null;
    evidence_cohort_digest?: string | null;
    payload_format?: "inline" | "json" | "ubj";
    payload_digest?: string | null;
    skill: string;
    outcomes_seen: number;
    sample_count: number;
    training_count: number;
    validation_count: number;
    embargoed_count: number;
    qualified: boolean;
    minimum_outcome_coverage?: number | null;
    metrics: Record<string, number | boolean | null>;
    coverage_breakdown?: {
      schema: number; resolved: number; usable: number;
      quote_liquidity: number; quote_fees: number; quote_other: number;
      stale_route: number; window_elapsed: number; other_missing: number;
    } | null;
    parameters: Record<string, unknown>;
  } | null;
  testing_version: string | null;
  gate_artifact_version?: string | null;
  gate_subject?: "testing_candidate" | "latest_candidate";
  testing_candidate?: ChallengerSkillStatus["latest_candidate"];
  pending_versions?: string[];
  champion: ChallengerSkillStatus["latest_candidate"];
  champion_generation?: number | null;
  active_version: string | null;
  common_forward_count: number;
  tournament: Record<string, number | boolean | string | null>;
  health: {
    state: "inactive" | "collecting" | "healthy" | "degraded" | "unverifiable" | "suspended";
    model_version: string | null;
    observed_count: number;
    usable_count: number;
    minimum_samples: number;
    minimum_availability_fraction?: number | null;
    availability_fraction: number;
    estimated_uplift: number | null;
    uplift_upper_bound: number | null;
  };
  gates: ReadinessGate[];
}

export interface ChallengerChampionEvent {
  event_id: string;
  occurred_at: string;
  skill: ChallengerSkillStatus["skill"];
  kind: "first_champion" | "promoted" | "defended" | "inconclusive";
  candidate_version: string;
  candidate_codename?: string;
  previous_champion_version: string | null;
  previous_champion_codename?: string | null;
  champion_version: string;
  champion_codename?: string;
  champion_generation?: number | null;
  common_observed_count: number;
  common_usable_count: number;
  availability_fraction: number;
  mean_uplift: number | null;
  uplift_lower_bound: number | null;
  candidate_model_family?: "linear" | "xgboost" | "deterministic" | null;
  candidate_recipe_version?: string | null;
  champion_model_family?: "linear" | "xgboost" | "deterministic" | null;
  champion_recipe_version?: string | null;
  previous_champion_model_family?: "linear" | "xgboost" | "deterministic" | null;
  resolution?: string;
}

export interface ChallengerChampionRecord {
  skill: ChallengerSkillStatus["skill"];
  champion_version: string;
  champion_codename: string;
  champion_generation: number | null;
  model_family: "linear" | "xgboost" | "deterministic" | null;
  recipe_version: string | null;
  crowned_at: string | null;
  retained_count: number;
  inconclusive_count: number;
  recorded_battle_count: number;
  active: boolean;
  influence_state?: "active" | "shadow" | "suspended";
  history_complete: boolean;
}

export interface BattleReplayPoint {
  sequence: number; at: string; observed: number; usable: number; coverage: number;
  mean: number | null; lower: number | null; upper: number | null;
}
export interface BattleReplayTimeline {
  version: "battle-checkpoints-v1"; cohort_key: string; skill: ChallengerSkillStatus["skill"];
  candidate_version: string; champion_version: string;
  minimum_samples: number; minimum_coverage: number; partial: boolean; sampled: boolean;
  points: BattleReplayPoint[];
}
export interface BattleReplayResponse {
  event_id: string; cohort_key: string; timeline: BattleReplayTimeline | null;
}

export interface ChallengerJourneyPage {
  events: ChallengerChampionEvent[];
  total: number;
  next_cursor: string | null;
}

export interface NonlinearEntryStatus {
  state: "collecting" | "eligible" | "testing" | "queued" | "qualified" | "champion" | "active" | "suspended" | "linear_retained" | "proof_not_met";
  eligible_training_count: number;
  training_count_at?: string | null;
  minimum_training_samples: number;
  required_linear_improvement_fraction: number;
  latest_artifact: ChallengerSkillStatus["latest_candidate"];
  entry_only: true;
}

export interface EntryProofStatus {
  version: "entry-proof-v1";
  families: Array<{
    family: "linear" | "xgboost";
    artifact: ChallengerSkillStatus["latest_candidate"];
    state: "collecting" | "proof_not_met" | "qualified" | "queued" | "testing" | "champion" | "active" | "suspended" | "previously_tested";
    gates: ReadinessGate[];
  }>;
  activation: {
    champion: EntryProofIdentity | null;
    subject: EntryProofIdentity | null;
    source: "skill_champion" | "legacy_linear" | null;
    ready: boolean;
    active: EntryProofIdentity | null;
    consent_granted: boolean;
    gates: ReadinessGate[];
  };
}
export interface EntryProofIdentity {
  version: string;
  model_family: string;
  codename: string;
}

export interface ChampionImpactComparison {
  better_count?: number;
  worse_count?: number;
  equal_count?: number;
  unknown_count?: number;
  paired_fallback_count?: number | null;
  exposure?: { added_lamports: number; reduced_lamports: number; higher_loss_count: number } | null;
  action_outcomes?: Record<string, { profit: number; loss: number; flat: number; unknown: number }> | null;
  slices?: Array<{
    group: string;
    observed_count: number;
    usable_count: number;
    mean_advantage: number | null;
    reference_mean: number | null;
    supported_mean: number | null;
  }>;
  actions?: { supported_entry: number; supported_veto: number; fallback: number; unavailable: number } | null;
  cash_reference_mean?: number | null;
  subject: ChallengerSkillStatus["skill"] | "team";
  state: "collecting" | "positive" | "negative" | "uncertain";
  observed_count: number;
  usable_count: number;
  pending_count: number;
  not_reached_count: number;
  coverage: number;
  mean_advantage: number | null;
  lower_bound: number | null;
  upper_bound: number | null;
  reference_mean: number | null;
  supported_mean: number | null;
  from: string | null;
  to: string | null;
  reference_horizon_seconds: number;
}

export interface ChampionImpactReport {
  execution_sample?: {
    state: "available" | "unavailable";
    sample_limit?: number;
    unlinked_entries?: number;
    skills?: Array<{
      skill: "entry" | "manipulation"; observed_count: number; supported_entry: number;
      fallback: number; unknown: number; later_fallback: number;
      outcomes: Array<{ category: string; currency: string; decimals: number; closed_count: number;
        unresolved_count: number; net_minor: number; winning_count: number }>;
    }>;
  };
  schema_version: 1;
  state: "available" | "unavailable";
  as_of: string;
  season_id: string | null;
  profile_fingerprint: string | null;
  versions: Partial<Record<ChallengerSkillStatus["skill"], string>>;
  since: string | null;
  window_size: number;
  minimum_pairs: number;
  minimum_coverage: number;
  comparisons: ChampionImpactComparison[];
}

export interface CoverageSettings {
  percent: 70 | 65 | 60 | 55;
  revision: number;
  effective_at: string | null;
  options: number[];
  error: string | null;
  coach_percent: number;
}

export interface LearningStatus {
  coverage_policy?: CoverageSettings;
  mode: LearningMode;
  state: "paused" | "collecting" | "challenger_testing" | "ready" | "active";
  demo_excluded: boolean;
  collecting_from_current_source: boolean;
  live_only: boolean;
  observation_count: number;
  usable_outcome_count: number;
  pending_count: number;
  unavailable_outcome_count: number;
  unavailable_outcome_reasons?: Record<string, number>;
  clock_checkpoint_limit?: number;
  minimum_training_samples: number;
  retained_observation_limit: number;
  retained_model_limit: number;
  model_window_observations: number;
  entry_outcome_availability: {
    observed_count: number;
    available_count: number;
    availability_fraction: number;
    minimum_fraction: number;
    qualified: boolean;
  };
  outcomes_until_next_training: number;
  challenger_interval_outcomes: number;
  horizons_seconds: number[];
  horizon_performance: Array<{
    horizon_seconds: number;
    observed_count: number;
    available_count: number;
    availability_fraction: number;
    mean_net_return: number | null;
    conservative_utility: number | null;
  }>;
  recommended_hold_seconds: Record<RiskMode, number>;
  hold_timing_validation: Record<RiskMode, {
    qualified: boolean;
    selected_horizon_seconds: number;
    baseline_horizon_seconds: number;
    sample_count: number;
    training_count: number;
    validation_count: number;
    embargoed_count: number;
    selected_training_utility: number | null;
    baseline_training_utility: number | null;
    selected_validation_utility: number | null;
    baseline_validation_utility: number | null;
    validation_uplift_lower_bound: number | null;
    validation_availability_fraction: number;
  }>;
  adaptive_hold_applied: boolean;
  latest_model: LearningModelSummary | null;
  active_model: LearningModelSummary | null;
  active_model_health: {
    state: "inactive" | "collecting" | "healthy" | "degraded" | "unverifiable" | "suspended";
    model_version: string | null;
    observed_count: number;
    usable_count: number;
    minimum_samples: number;
    availability_fraction: number;
    baseline_mean_return: number | null;
    learner_mean_return: number | null;
    estimated_uplift: number | null;
    uplift_upper_bound: number | null;
    supported_count: number;
    vetoed_count: number;
    winner_vetoed_count: number;
    suspension_reason?: "degraded" | "unverifiable";
    suspended_at?: string;
  };
  activation_available: boolean;
  consent_granted?: boolean;
  auto_participation?: boolean;
  active_skill_versions?: Partial<Record<"entry" | "manipulation" | "sizing" | "exit", string>>;
  champion_impact?: ChampionImpactReport | null;
  skills?: ChallengerSkillStatus[];
  nonlinear_entry?: NonlinearEntryStatus;
  champion_records?: ChallengerChampionRecord[];
  champion_journey?: ChallengerChampionEvent[];
  champion_journey_total?: number;
  champion_journey_next_cursor?: string | null;
  champion_journey_cohort_key?: string | null;
  evidence_lanes?: Array<{
    id: "discovery" | "policy" | "execution";
    label: string;
    purpose: string;
    observed_count: number;
    usable_count: number;
    pending_count: number;
    unavailable_count: number;
    qualification_role: "proposal" | "authoritative" | "audit";
  }>;
  baseline_scorecard?: {
    risk_mode: RiskMode;
    configuration_fingerprint: string | null;
    baseline_version: string;
    policy: {
      observed_count: number;
      usable_count: number;
      availability_fraction: number;
      mean_return: number | null;
      median_return: number | null;
      conservative_return: number | null;
      positive_fraction: number | null;
      median_entry_impact_fraction: number | null;
      cost_basis: string;
    };
    executions: Array<{
      currency: string;
      observed_count: number;
      realized_count: number;
      unresolved_count: number;
      mean_return: number | null;
      median_return: number | null;
      conservative_return: number | null;
      positive_fraction: number | null;
      total_entry_minor: number;
      total_fee_minor: number;
      median_hold_seconds: number | null;
    }>;
    decisions: {
      observed_count: number;
      actions: Record<string, number>;
      top_blockers: Array<{ reason: string; count: number }>;
    };
    changes_policy: false;
  };
  evidence_contract?: {
    evidence_schema_version: string;
    feature_schema_version: string;
    baseline_version: string;
    collection_started_at: string | null;
  };
  challenger_common_forward_minimum?: number;
  challenger_minimum_availability?: number;
  qualification_gates?: ReadinessGate[];
  qualification_passed?: number;
  qualification_total?: number;
  entry_proof?: EntryProofStatus;
  lessons: Array<{
    feature: string;
    label: string;
    effect: "helped" | "hurt";
    coefficient: number;
  }>;
  guardrails: string[];
}

export interface AiModelCatalogEntry {
  name: string;
  label: string;
  download_bytes: number;
  recommended_ram_gb: number;
  role: string;
  installed: boolean;
  installed_bytes: number | null;
  digest: string | null;
  fits_recommended_ram: boolean;
}

export interface AiModelDownload {
  model: string;
  status: "queued" | "downloading" | "ready" | "error";
  completed_bytes: number;
  total_bytes: number;
  progress_fraction: number;
  message: string;
  error: string | null;
}

export interface AiQualification {
  qualified: boolean;
  curated_model: boolean;
  model_digest: string | null;
  configuration_fingerprint: string;
  assessments: number;
  resolved: number;
  minimum_resolved: number;
  veto_outcomes: number;
  minimum_veto_outcomes: number;
  valid_fraction: number;
  minimum_valid_fraction: number;
  mean_counterfactual_uplift: number | null;
  uplift_lower_bound: number | null;
  p95_latency_ms: number | null;
  maximum_p95_latency_ms: number;
  gates?: ReadinessGate[];
  passed?: number;
  total?: number;
}

export interface AiCriticAssessment {
  assessment_id: string;
  decision_id: string;
  mint: string;
  symbol: string;
  created_at: string;
  mode: AiDecisionMode;
  applied: boolean;
  model_name: string;
  input_sha256: string;
  input_payload: Record<string, unknown>;
  latency_ms: number;
  valid: boolean;
  invalid_reason: string | null;
  verdict: "support" | "veto" | "insufficient_evidence" | null;
  confidence: string | null;
  evidence_refs: string[];
  risk_flags: string[];
  summary: string;
  outcome_net_return: number | null;
  counterfactual_uplift: number | null;
  outcome_missing_reason: string | null;
  resolved_at: string | null;
  season_profile_fingerprint?: string | null;
}

export interface AiLabStatus {
  mode: AiDecisionMode;
  selected_model: string;
  selected_model_installed: boolean;
  ollama_available: boolean;
  ollama_reachable: boolean;
  ollama_version: string | null;
  deployment: "bundled" | "external";
  configured_accelerator: "cpu" | "nvidia" | "amd" | "external";
  runtime_compute: "unavailable" | "unknown" | "idle" | "cpu" | "gpu" | "hybrid";
  loaded_model_count: number;
  loaded_model_bytes: number;
  loaded_vram_bytes: number;
  last_checked_at: string | null;
  system_memory_bytes: number | null;
  catalog: AiModelCatalogEntry[];
  downloads: AiModelDownload[];
  queue_depth: number;
  queue_capacity: number;
  queue_drops: number;
  inference_busy: boolean;
  qualification: AiQualification;
  recent_assessments: AiCriticAssessment[];
  model_storage: "ollama_external";
  model_storage_counts_toward_app_limit: false;
}

export interface CoachReview {
  review_id: string;
  created_at: string;
  outcomes_seen: number;
  risk_mode: RiskMode;
  baseline_version?: string;
  feature_schema_version?: string;
  dependency_versions?: Record<string, string>;
  model_name: string;
  candidate_count: number;
  latency_ms: number;
  valid: boolean;
  selected_candidate_id: string | null;
  summary: string;
  failure_reason: string | null;
}

export interface CoachCondition {
  feature_name: string;
  operator: "<=" | ">=";
  threshold: number;
}

export interface CoachHypothesis {
  hypothesis_id: string;
  created_at: string;
  updated_at: string;
  cutoff_at: string;
  kind: "entry_veto" | "manipulation_veto" | "sizing_multiplier" | "earlier_review";
  skill?: "entry" | "manipulation" | "sizing" | "exit";
  state: "testing" | "promising" | "inconclusive" | "not_supported";
  title: string;
  rationale: string;
  risk_mode: RiskMode;
  baseline_version?: string;
  feature_schema_version?: string;
  dependency_versions?: Record<string, string>;
  model_name: string;
  feature_name: string | null;
  operator: "<=" | ">=" | null;
  threshold: number | null;
  conditions?: CoachCondition[];
  hold_seconds: number | null;
  baseline_hold_seconds?: number | null;
  size_multiplier?: number | null;
  discovery_observed_count: number;
  discovery_usable_count: number;
  discovery_availability_fraction: number;
  discovery_mean_uplift: number | null;
  discovery_uplift_lower_bound: number | null;
  forward_observed_count: number;
  forward_usable_count: number;
  forward_availability_fraction: number;
  forward_season_count: number;
  forward_mean_uplift: number | null;
  forward_uplift_lower_bound: number | null;
  forward_uplift_upper_bound: number | null;
  minimum_forward_samples: number;
  minimum_availability_fraction: number;
  last_evaluated_at: string | null;
  resolved_at?: string | null;
  resolution_reason?: string | null;
  contribution_state?: "research_only" | "ready" | "waiting_for_champion" | "handed_off" | "stale";
  contributed_artifact_version?: string | null;
  influence_applied: false;
  context_active: boolean;
}

export interface CoachResearchLane {
  skill: "entry" | "manipulation" | "sizing" | "exit";
  label: string;
  state: CoachHypothesis["state"] | "observing";
  current_title: string | null;
  best_title: string | null;
  studies: number;
  supported_studies: number;
}

export interface CoachStatus {
  mode: "off" | "shadow";
  research_enabled?: boolean;
  state: "off" | "waiting" | "reviewing" | "testing" | "promising" | "inconclusive" | "not_supported";
  influence: "none";
  worker_running: boolean;
  busy: boolean;
  paused_reason: string | null;
  last_error: string | null;
  last_attempt_at: string | null;
  review_interval_outcomes: number;
  outcomes_seen: number;
  outcomes_until_review: number;
  minimum_forward_samples: number;
  minimum_forward_seasons: number;
  minimum_samples_per_season?: number;
  contribution_enabled?: boolean;
  contribution_ready?: boolean;
  contribution_candidate?: {
    hypothesis_id: string;
    title: string;
    skill: "entry" | "manipulation" | "sizing" | "exit";
    state: "ready" | "waiting_for_champion";
  } | null;
  research_lanes?: CoachResearchLane[];
  qualification_gates?: ReadinessGate[];
  qualification_passed?: number;
  qualification_total?: number;
  recent_hypotheses: CoachHypothesis[];
  recent_reviews: CoachReview[];
  guardrails: string[];
}

export interface OperationalIncident {
  incident_id: string;
  scope: string;
  severity: string;
  title: string;
  detail: string;
  first_seen_at: string;
  last_seen_at: string;
  occurrences: number;
  resolved_at: string | null;
  metadata: Record<string, unknown>;
}

export interface StorageStatus {
  row_counts_as_of?: string;
  row_count_timestamps?: Record<string, string>;
  market_events: number;
  decisions: number;
  paper_orders: number;
  fills: number;
  positions: number;
  equity_points: number;
  equity_rollups: number;
  learning_observations: number;
  learning_models: number;
  ai_critic_assessments: number;
  coach_reviews: number;
  coach_hypotheses: number;
  operational_incidents: number;
  database_bytes: number;
  live_bytes: number;
  reclaimable_bytes: number;
  wal_bytes: number;
  wal_database_fraction?: number;
  wal_pressure_state?: "quiet" | "watch" | "attention";
  total_disk_bytes: number;
  max_database_bytes: number;
  raw_trade_retention_hours: number;
  policy_revision?: number;
  maintenance_interval_seconds: number;
  maintenance?: {
    active: boolean;
    requested: boolean;
    budget_state: "within_budget" | "cleanup_needed" | "retained_evidence_above_target" | "capacity_unknown";
    deferred_reason: string | null;
    deferred_since: string | null;
    last_started_at: string | null;
    last_completed_at: string | null;
    last_duration_seconds: number;
    last_phase_seconds: Record<string, number>;
    last_removed: Record<string, number>;
    removed_since_start?: Record<string, number>;
    oldest_retained_trade_at?: string | null;
    history_checked_at?: string | null;
    capacity_checked_at?: string;
  };
  model_storage_included: false;
}

export interface LeaderboardRow {
  mint: string;
  symbol: string;
  status: "open" | "closed";
  pnl_minor: number;
  last_known_pnl_minor: number;
  return_fraction: number;
  fees_minor: number;
  opened_at: string;
  closed_at: string | null;
  hold_seconds: number | null;
  audit_status?: "verified" | "legacy_unverified" | "invalid";
  audit_reason?: string | null;
  exit_reason: string | null;
  exit_assessment: ExitAssessment | null;
  peak_return_fraction: number | null;
  peak_capture_fraction: number | null;
  entry_risk_mode: RiskMode | null;
  entry_decision_id: string | null;
  mark_is_stale: boolean;
  market_status: "active" | "exit_blocked" | "dormant" | "closed";
  mark_is_executable: boolean;
  quote_currency: QuoteCurrency;
  quote_decimals: number;
}

export interface Leaderboard {
  sort: "profit" | "loss" | "recent";
  rows: LeaderboardRow[];
  available_rows: number;
  summary: {
    closed_trades: number;
    open_trades: number;
    wins: number;
    losses: number;
    total_realized_pnl_minor: number;
    invalid_results?: number;
    legacy_unverified_results?: number;
    audited_exits: number;
    winner_reversals: number;
    average_peak_capture_fraction: number | null;
    total_fees_minor: number;
    quote_currency: QuoteCurrency;
    quote_decimals: number;
  };
}

export interface SeasonStrategyUsage {
  status: "unknown" | "no_decisions" | "baseline" | "assisted" | "mixed";
  complete_from_start: boolean;
  tracking_started_at?: string;
  baseline_observed?: boolean;
  first_baseline_at?: string | null;
  skills_observed?: ("entry" | "manipulation" | "sizing" | "exit")[];
  ai_observed?: boolean;
  champion_observed?: boolean;
  unattributed_use?: boolean;
  details_limited?: boolean;
  participants: {
    kind: "champion" | "learner" | "ai_critic";
    skill: "entry" | "manipulation" | "sizing" | "exit" | "";
    version: string;
    name: string;
    first_used_at: string;
  }[];
}

export interface PaperSeason {
  strategy_usage?: SeasonStrategyUsage;
  season_id: string;
  season_number: number;
  started_at: string;
  ended_at: string | null;
  quote_currency: QuoteCurrency;
  quote_decimals: number;
  starting_minor: number;
  ending_equity_minor: number | null;
  last_known_ending_equity_minor: number | null;
  peak_equity_minor: number;
  realized_pnl_minor: number;
  net_pnl_minor: number;
  total_fees_minor: number;
  closed_trades: number;
  wins: number;
  losses: number;
  break_even: number;
  ending_drawdown_fraction: number;
  open_positions: number;
  status: "current" | "completed";
  win_rate: number | null;
  net_return_fraction: number | null;
  duration_seconds: number;
  risk_mode: RiskMode | null;
  profile_fingerprint: string | null;
  profile: SeasonProfile | null;
  profile_provenance: "exact" | "legacy_unknown";
  profile_locked_at: string | null;
  comparison_key?: string;
  terminal_reason: string | null;
  result_quality?: "complete" | "unresolved";
  accounting_status?: "current" | "complete" | "complete_with_writeoffs" | "incomplete_unknown" | "empty" | "legacy";
  terminal_policy_version?: string;
  boundary_type?: "open" | "automatic" | "finish_safely" | "end_now" | "reset" | "other" | "legacy";
  meaningful_activity?: boolean;
  write_off_count?: number;
  write_off_entry_minor?: number;
  comparable?: boolean;
  unresolved_inventory?: Array<{
    position_id: string;
    mint: string;
    symbol: string;
    token_units: number;
    entry_cost_minor: number;
    book_value_minor: number;
    last_known_mark_minor: number;
    last_marked_at: string | null;
    market_status: "active" | "exit_blocked" | "dormant";
    mark_blockers: string[];
    quote_currency: QuoteCurrency;
    quote_decimals: number;
    retirement_reason: string;
    retired_at: string;
    was_executed: false;
    terminal_disposition?: "write_off" | "unknown";
    terminal_evidence?: Record<string, unknown>;
  }>;
}

export interface Seasons {
  performance?: {
    season_id: string;
    state: "reconciled" | "unreconciled";
    starting_minor: number;
    equity_minor: number;
    cash_minor: number;
    peak_minor: number;
    drawdown_minor: number;
    net_minor: number;
    realized_minor: number;
    closed_gross_minor: number | null;
    closed_fees_minor: number | null;
    executable_inventory_minor: number;
    marked_change_minor: number;
    excluded_cost_minor: number;
    unavailable_marks: number;
    current_losing_streak: number | null;
    longest_losing_streak: number | null;
    order_sample: { failed_exits: number; failed_orders: number; truncated: boolean };
    by_model: Record<string, { fills: number; venue_fees_minor: number; network_including_priority_minor: number; unsplit_fills?: number }>;
  } | null;
  generated_at: string;
  seasons: PaperSeason[];
  current_profile_fingerprint: string | null;
  current_comparison_key?: string | null;
  profiles: Array<{
    profile_fingerprint: string;
    risk_mode: RiskMode;
    drawdown_policy: DrawdownPolicy;
    effective_drawdown_bps: number | null;
    season_count: number;
  }>;
  comparison_groups?: Array<{
    comparison_key: string;
    quote_currency: QuoteCurrency;
    quote_decimals?: number;
    starting_minor?: number;
    terminal_policy_version?: string;
    profile_provenance: "exact" | "legacy_unknown";
    profile_fingerprint: string | null;
    risk_mode: RiskMode | null;
    drawdown_policy: DrawdownPolicy | null;
    effective_drawdown_bps: number | null;
    baseline_version?: string | null;
    integrity_policy_version?: string | null;
    sizing_policy_version?: string | null;
    first_season_number?: number;
    last_season_number?: number;
    has_current?: boolean;
    completed_count?: number;
    comparable_count?: number;
    boundary_types?: string[];
    season_count: number;
  }>;
  summary: {
    season_count: number;
    completed_seasons: number;
    comparable_seasons?: number;
    comparison_group_count?: number;
    comparison_claims_available?: boolean;
    profitable_seasons: number;
    losing_seasons: number;
    average_win_rate: number | null;
    best_return_fraction: number | null;
  };
}

export interface SeasonAutomation {
  enabled: boolean;
  state: "off" | "maintenance" | "no_bankroll" | "engine_stopped" | "monitoring" | "pending_orders" | "managing_positions" | "waiting_for_data" | "operation_pending" | "confirming" | "countdown" | "paused" | "due" | "waiting_for_terminal_evidence";
  detail: string;
  grace_seconds: number;
  eligible_since: string | null;
  paused_since?: string | null;
  verified_seconds?: number | null;
  rollover_at: string | null;
  remaining_seconds: number | null;
  last_rollover_at: string | null;
  observed_at?: string;
  age_seconds?: number | null;
  terminal_resolution?: { season_id: string; due_since: string; deadline: string; policy_version: string } | null;
  in_flight_batches?: number;
  boundary_sequence?: number | null;
}

export interface SeasonOperation {
  operation_id: string;
  kind: "reset" | "setup" | "start" | "profile_transition";
  state: "running" | "completed" | "failed";
  stage: string;
  detail: string;
  started_at: string;
  updated_at: string;
  completed_at: string | null;
  target_risk_mode?: RiskMode;
  target_profile_fingerprint?: string;
  target_quote_currency?: QuoteCurrency;
  target_starting_minor?: number;
  target_season_fingerprint?: string;
  previous_running?: boolean;
  transition_strategy?: ProfileTransitionStrategy;
  manual_settlement_started_at?: string | null;
  manual_settlement_deadline?: string | null;
  unresolved_positions?: number;
}

export interface MaintenanceOperation {
  operation_id: string;
  kind: "upgrade";
  state: "running" | "ready" | "completed" | "cancelled" | "failed";
  stage: string;
  detail: string;
  started_at: string;
  updated_at: string;
  ready_at: string | null;
  completed_at: string | null;
  prepared_version: string;
  restarted_version: string | null;
  previous_running: boolean;
  auto_season_remaining_seconds: number | null;
  cancelled_pending_orders: number;
  interrupted_ai_downloads: number;
}

export interface Snapshot {
  version: string;
  running: boolean;
  service_running: boolean;
  started_at: string | null;
  server_time: string;
  snapshot_generated_at?: string;
  snapshot_age_seconds?: number;
  demo_mode: boolean;
  paper_only: boolean;
  paper_execution_audit?: {
    status: "verified" | "quarantined";
    issues: Array<{
      fill_id: string;
      order_id: string;
      mint: string;
      side: "buy" | "sell";
      reason: string;
    }>;
  };
  risk_mode: RiskMode;
  season_profile: SeasonProfile | null;
  season_profile_provenance: "exact" | "legacy_unknown";
  season_profile_catalog: SeasonProfile[];
  candidate_window_minutes: number;
  stale_market_seconds: number;
  provider_health: Record<string, unknown>;
  database_ok: boolean;
  events: Record<string, number>;
  event_pipeline: {
    queue_depth: number;
    queue_capacity: number;
    enqueued: number;
    processed: number;
    persisted: number;
    ephemeral: number;
    critical_processed: number;
    retired_candidate_events?: number;
    dropped: number;
    shed_candidate_events?: number;
    expired_candidate_events?: number;
    reordered_events?: number;
    route_regression_events?: number;
    queue_utilization: number;
    last_processed_at: string | null;
    last_source_event_at: string | null;
    processing_lag_seconds: number;
    critical_processing_lag_seconds?: number;
    last_critical_processed_at?: string | null;
    recent_windows?: Record<
      "5m" | "1h",
      {
        received: number;
        processed: number;
        shed: number;
        expired: number;
        reordered?: number;
        dropped: number;
        drop_fraction: number;
        processing_lag_p50_seconds: number;
        processing_lag_p95_seconds: number;
      }
    >;
    degraded: boolean;
    degraded_reasons: string[];
    reserve_validation?: ReserveValidationStatus;
  };
  portfolio: Portfolio;
  season_automation: SeasonAutomation;
  season_operation: SeasonOperation | null;
  maintenance_operation: MaintenanceOperation | null;
  tokens: FeatureSnapshot[];
  decisions: Decision[];
  fills: Fill[];
  equity_history: EquityPoint[];
  season_context?: {
    season_id: string;
    season_number: number;
    started_at: string;
    peak_equity_minor: number;
  } | null;
  quotas: Record<string, ProviderQuota>;
  provider_settings: ProviderSettings;
  learning: LearningStatus;
  ai_lab: AiLabStatus;
  coach: CoachStatus;
  operational_incidents: OperationalIncident[];
  storage: StorageStatus;
}

export interface ReserveValidationStatus {
  attention: boolean;
  components: {
    source: "learning" | "watchdog";
    venue: "pump_curve" | "pump_swap";
    active: boolean;
    state: "not_observed" | "checking" | "verified" | "blocked";
    failed_batches: number;
    reason: string | null;
    account_type: string | null;
    last_failure_at: number | null;
    last_success_at: number | null;
  }[];
}

export interface HealthStatus {
  ok: boolean;
  running: boolean;
  service_running: boolean;
  database_ok: boolean;
  degraded: boolean;
  degraded_reasons: string[];
  reserve_validation?: ReserveValidationStatus;
  paper_only: boolean;
  version: string;
}
