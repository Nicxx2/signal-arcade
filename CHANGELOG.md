# Changelog

Signal Arcade uses semantic versions. Within the paper-trading generation, feature releases use
`1.x.0` and compatible fixes or fine tuning use `1.x.x`. Live execution is outside V1's scope and
would require a deliberate V2 release.

## 1.11.0 - 2026-12-17

Signal Arcade v1.11.0 updates Pump and PumpSwap pricing, retries failed learning
saves and shows how Champion decisions compare with Baseline after costs.
It also adds read-only diagnostic access. All trading remains simulated.

### Markets and paper execution

- Signal Arcade recognises the 17-byte Pump Global extension, retains support for
  older layouts and decodes updated Pump and PumpSwap events.
- Quotes use the rounding rules for each venue and distinguish signed virtual
  reserves from spendable liquidity. They account for accrued fees, retained
  liquidity provider fees, creator rates and creation-slot restrictions.
- Funding checks match order sizing to the lamport. Ordinary trades no longer
  clear verified PumpSwap buying or selling restrictions. Incomplete evidence
  can prevent a quote or fill, including during migration.
- Results separate trading fees from network and priority charges. A supported
  two-leg migration buy incurs one set of simulated network and priority fees.

### Learning and results

- Learning checks expiring observations sooner within their original windows.
  Failed saves can retry before outcomes count towards training. A crash can
  still lose an observation that never reached disk.
- Eligible Policy skills can train while Discovery waits for evidence.
  Qualification requirements, risk limits and provider budgets stay in place.
- After a processing delay, learning can resume at exactly five seconds of
  verified quiet. A training job remains eligible through its original
  120-second deadline if all other checks pass. Waiting cannot extend its life.
- See why a Champion is inactive and when Baseline took over. Paired comparisons
  use original costs and proceeds, including exceptional winners. Missing evidence
  stays visible. A smaller loss than Baseline is still a loss.
- Results show how unavailable inventory values can affect drawdown. A matching
  cash balance alone cannot verify each fee component. Use receipt replay for that.

### Operation and upgrades

- An optional restricted reader lets you investigate recording gaps and overlapping
  diagnostic exports without administrator credentials.
- Diagnostics report the age of the oldest pending training or proof report
  to microsecond precision. This rounding affects the display only.
- The installation guides include a shorter Compose example, a screenshot tour
  and optional settings. Start a local demo with just an administrator password.
- This release improves idle connection shutdown, database startup, dashboard
  reads, mobile charts and navigation. It also updates development dependencies.
- **Before upgrading**, select **Prepare for upgrade** in Settings, wait for
  **Ready**, stop the stack and verify a backup of both volumes and your configuration.
  Preparation cancels unfilled orders. An eligible order restored outside
  maintenance needs fresh evidence and uses the rules in effect at execution.
- Existing settings, seasons, positions and learning history carry forward.
  Older receipts replay under their original rules. Champions may need fresh
  evidence and requalification. Roll back only with the previous image and its
  matching pre-upgrade backup.

Market support is limited to verified routes. Bursts can still delay processing,
and retained evidence needs disk space. Local tests cannot establish live coverage
or future profitability.

## 1.10.12 - 2026-09-27

- Build static frontend assets on the builder's native platform and share them across
  AMD64/ARM64 images. Avoid a redundant emulated dependency install and UI build while
  retaining the frozen lockfile and each target's native Python runtime dependencies.
- Support dashboard notification connections when a browser omits Basic authentication on
  the WebSocket handshake. Existing authenticated reads renew a short-lived, origin-bound
  HttpOnly cookie accepted only by the notification route. Preserve API authentication,
  origin rejection, explicit invalid-credential rejection and existing refresh/retry pacing.
- Preserve training/proof diagnostic reports preferentially through the bounded interval
  handoff without reordering writes. Keep reports pending after interval encoding failure;
  separately account for events in lost intervals and writer/shutdown losses. Distinguish
  committed writes from subsequent status/checkpoint failures and unresolved write outcomes.
- Bound Solana subscription setup and recover a ping-responsive but silent subscribed stream
  through the existing retry path. Count valid notifications, including failed transactions,
  independently of executable trades; retain rate-limit handling and clean-stream safeguards.
- Repair missed dashboard WebSocket close callbacks during existing fallback polling,
  preserving authentication, retry limits, quiet open connections and hidden-tab pacing.
- Reuse Policy population selection within a single synchronous cached-checkpoint pass,
  while recalculating proof and Champion health immediately after every outcome. Clear
  selection on enrollment, committed evidence replacement and pruning, including failure;
  never retain it across passes or yields. Preserve ordering, missing/negative outcomes,
  training/proof separation, permissions and all qualification rules.
- Add bounded coherent heartbeat selection/governance and worker dispatch/resume detail.
  Attribute training-publication retries to their first admission blocker, with separate
  lock acquisition and diagnostic-collection spans. Preserve admission guards, the original
  job deadline, diagnostic byte limits, cancellation ownership and provider demand.
- Add differential checkpoint/governance, timestamp-tie, restart, invalidation and diagnostic
  payload tests. The isolated historical-fixture comparison passed its predeclared gates;
  live runtime acceptance remains separate. See `docs/V1_10_12_VALIDATION.md`.
- Keep trading/learning semantics, model recipes, qualification gates, provider budgets and
  schema 16 unchanged. Additional scheduling and training-copy experiments failed their
  performance gates and are excluded. Burst expiry, diagnostic gaps and retention backlog
  remain operational limits; this release does not certify long-term unattended reliability.

## 1.10.11 - 2026-09-25

- Complete the six-hour runtime review and document remaining limits: 119 complete saved
  training/proof groups, overall retention-debt reduction, but failed burst-expiry and
  diagnostic-gap comparison gates and uneven final-block cleanup recovery. Local validation
  supports monitored paper use, not a claim of proven unattended reliability.
- Yield cooperatively between complete market events after a nominal 25-millisecond slice.
  Keep persistence atomic, retain in-flight receipts, and recheck priority before continuing;
  urgent arrivals cannot cross a finite season boundary. The slice is not a hard latency
  guarantee. The final local repeated comparison passed its unchanged latency/retention gates;
  sustained live burst recovery remains required before an unattended-use claim.
- Let independently eligible history cleanup continue after an unavailable capacity read,
  retaining ordinary priority, original deadlines and unknown capacity. Stop further chunks
  when the storage-policy revision changes. Use a non-entry timestamp index and exact
  transaction-local boundary selection for decision retention, including season rotation;
  keep age-selection ties and protected ENTER decisions intact. Release private training
  workspaces on a joined worker, record bounded major-GC timing during reconstruction, and
  reuse Policy-twin population checks only within one coherent dashboard response. Proof,
  model recipes, trading rules, provider demand and SQLite durability are unchanged.
  These changes require the same runtime recovery/retention acceptance before an unattended-use claim.
- Show separate saved capacity/history measurement ages, keep cached capacity values paired
  with their timestamp, and describe overdue history without claiming catch-up. Clarify the
  soft live-data budget. Add atomic storage-policy revisions and guarded browser saves;
  preserve drafts on conflicts, fractional budgets, unknown measurements and honest timeout
  status. Keep durable/in-memory policy updates joined through cancellation. Existing API
  clients remain compatible; schema, cleanup rules and learning/trading semantics are unchanged.
- Avoid a repeated newest-cohort count when budget cleanup removes an older raw-event chunk;
  retain exact timestamp/identifier ordering within each transaction. Use bounded multi-row
  inserts for larger event batches while preserving whole-batch atomicity and duplicate IDs.
  Distinguish maintenance reader admission/setup/read work/restoration in bounded diagnostics.
  Durability, schema, learning/trading semantics and provider demand are unchanged. These
  latest candidates still require production-scale recovery and live acceptance.
- Move optional AI assessment saves to joined workers, retaining ownership through both durable
  save and pending-outcome registration. Preserve same-token tick ordering and make Settings
  upgrade preparation wait for the handoff after inference ends. Join optional incident and
  qualification work during shutdown. Refresh the newly protected token's queued priority and
  bounded prefetched batch after registration, preserving older-before-newer processing, season
  receipts and the unchanged chronology guard. No inference, qualification or trading rule changes.
- Separate cleanup statement execution/CPU from transaction exit and count only committed rows.
  Keep row adaptation from repeatedly shrinking solely because transaction exit is slow; retain
  total transaction time as the growth guard, existing row limits and cooperative deadlines.
  Add bounded synchronous feature/assessment and capacity dispatch/worker/resume attribution
  without enlarging diagnostic records or adding provider requests. Controlled mechanism results
  are separate from production-scale and live-soak acceptance.
- Bound optional incident/AI-audit cleanup by the original dispatch deadline, short writer-lock
  admission and cooperative SQLite interruption. Preserve unresolved evidence and the existing
  retained cohorts. Rotate paced category retries independently of settled primary cleanup.
  Optional retries yield to in-flight learning requests. Add a resolved-incident ordering index
  to avoid repeated full-backlog sorts. Report completed versus deferred attempts and committed
  row counts separately. Add fixed-size writer-wait
  reasons/durations, with existing pressure guards, proof priority and recording limits unchanged.
- Reduce accounting-read overhead with an additive covering ledger index and reuse the cash
  valuation within one synchronous entry assessment. Preserve fresh submission/fill checks,
  integer accounting order, drawdown watermark persistence and transaction visibility. Traverse
  current learning feature values with bounded built-ins without caching health or delaying
  governance. Project compact dashboard values before constructing discarded objects while
  retaining identical rolling-feature cache effects. Read related SQLite page counters in one
  statement. Add bounded candidate/governance work detail; runtime acceptance remains separate.
- Recheck maintenance-read admission after connection setup, including short queries and
  cancellation, and restore connection settings on exceptional cleanup. Move enrichment
  preparation and metadata/route application onto joined workers under the market boundary.
  Bind delayed route responses and retry bookkeeping to the original engine, token, source,
  provider generation and requested pool; preserve newer accepted verification. Keep normal
  trade updates on an unchanged pool valid. Add bounded candidate/enrichment work attribution
  and training reconstruction/fit CPU timings without changing proof or trading rules.
- Use indexed broker evidence reads while preserving chronological selection, duplicate references
  and preceding-build rollback traversal. Recheck cleanup deadlines after connection setup and
  report setup/restoration and worker CPU separately. Add reduced in-memory diagnostic captures
  during detail deferral, keeping bounded queues, complete publication groups and existing writer
  pressure guards. Retention measurements keep their original timestamps in a bounded optional
  event. Trading rules, proof requirements and training windows are unchanged; sustained runtime
  acceptance remains separate from isolated tests.
- Bound maintenance SQLite busy waits and include worker dispatch in cleanup deadlines; restore
  normal trading connection settings after every exit. Separate history-category batch adjustment,
  alternate budget-cleanup lanes and use indexed raw-event boundary lookup without changing the
  exact recent cohort or protected evidence. Add bounded equity timing and coherent slow-broker
  samples. Packaging/restart checks passed and the changes were deployed locally through Settings
  preparation on 21 September. Sustained-performance acceptance remains under observation;
  trading rules and learning requirements are unchanged.
- Record the completed prospective Manipulation selectivity screen: 298 matching opportunities,
  284 usable outcomes and one changed usable action with a negative fee-inclusive quoted outcome.
  The frozen candidate failed support/economic requirements and remains inactive; retain the
  incumbent rule.
- Keep the actual-entry disclosure inside Champion impact without inheriting the footer help
  control's absolute positioning. Show Results sort progress/retries beside the controls and
  identify the retained table's actual order; preserve server ranking and request cancellation.
- Bound maintenance reader admission using the original deadline, including capacity and retired
  catalog reads. Stop before maintenance work during upgrade preparation. Make optional counts
  cooperatively interruptible during large scans and run them after core cleanup when pressure
  allows. Rotate the next count attempt so an oversized table cannot starve smaller counters.
  Preserve completed deletions, stale counter timestamps and explicit unknown capacity.
  Record count/oldest-trade timing and residual elapsed work. Saved snapshot age now includes
  dashboard assembly and remains valid after cache invalidation. Deployed locally through Settings
  preparation on 21 September; OS scheduling/filesystem stalls remain outside hard time guarantees.
- Rotate first admission among raw-trade, non-entry-decision and equity-history cleanup queries
  under the same shared deadline. Record bounded per-category query/lock detail and the chunk
  used for that pass. Protected evidence, adaptive chunk limits and trading rules are unchanged.
  These community-polish changes are deployed locally; sustained throughput, diagnostic continuity
  and retention improvement remain under observation.
- Add passive Champion entry/veto/fallback counts and a bounded actual-entry audit, keeping
  matched paper results separate from original Policy proof. Preserve unknown receipts and
  unresolved closes; use exact indexed provenance and current context.
- Allow one already-fetched learning RPC batch up to 0.5 seconds of lock-free waiting for an
  active storage chunk. Recheck every guard, route and original freshness deadline; preserve
  cleanup/held-position priority and report wait outcomes separately from accepted checkpoints.
  Keep interval payloads unchanged and split oversized optional runtime detail into finite lanes
  within the existing byte limit and proof-priority rules.
- Add a standalone prospective Manipulation selectivity screen against incumbent, Baseline and
  cash, with fixed contexts, chronological receipts, missingness and retention limits. Keep the
  fallback-transition feasibility study separate. No experimental buying rule or Champion
  permission changes. The engineering follow-up was deployed locally through Settings preparation
  on 21 September; sustained performance remains under observation. The completed study's
  unfavorable/insufficient result is recorded in `docs/SUPPORT_EVALUATION.md`.
- Keep the normal bounded catch-up delay after a completed core cleanup pass when only optional
  housekeeping yields to market traffic. Actual admission deferrals retain their longer delay;
  transaction deadlines, chunk bounds, cancellation and protected records are unchanged.
- Recover from provider HTTP 413 responses using only an already configured fallback and
  bounded endpoint/reconnect backoff. Honor bounded Retry-After values without splitting account
  requests or relaxing slot, generation, subscription or route validation.
- Join Baseline sizing, evaluation and entry-permission preparation in one worker dispatch.
  Preserve evaluation order, original clocks, cancellation ownership and pre-veto Policy enrollment.
  These reliability changes were deployed locally through Settings preparation on 21 September;
  sustained live benefit remains unverified.
- Record the completed first prospective activity study as inconclusive: 273 independent exact-
  context opportunities, 205 fresh inputs, 261 usable outcomes and zero pattern matches. Keep
  the frozen recipe and original evidence intact; no experimental buying filter is activated.
- Explain skill support failures without changing their verdicts: add bounded scalar receipt
  metadata for the first failing feature, distinguish invalid/unavailable models, and link later
  attempts to cached first-Policy identities without querying history or granting extra proof.
  Show applied versus unapplied skill influence separately from fills and integrity conclusions.
  Correct saved evidence ages to use measurement-to-decision time instead of snapshot freshness.
  This follow-up was deployed locally on 21 September; the completed study's archived evaluator
  and specification remain unchanged.
- Scope standalone activity research reads to a declared period using one bounded read-only
  snapshot and persistent first-Policy identities. Support compact private export/replay with
  digest checks and atomic non-overwriting output. Make retention uncertainty, stale inputs and
  insufficient pattern matches explicit; preserve the hypothesis, native selector and trading rules.
- Preserve optional, versioned activity evidence alongside newly enrolled Discovery and Policy
  parents, with a 4 KiB cap, atomic first insertion, immutable original clocks and indexed
  parent-retention cascades. Keep learning JSON, training copies, selection, models and trading
  authority unchanged. Add commit-aware aggregate diagnostics and an offline, read-only research
  screen that distinguishes missing evidence, missed winners and avoided losses. Deployed
  locally through Settings preparation on 20 September; no prospective strategy result or
  new entry rule is claimed.
- Bound dashboard action-history selection with indexed per-action limits and a single read
  snapshot. Preserve timestamp ties, transactional season rotation and rollback. Add token and
  decision section timings; displayed snapshot age includes worker assembly time.
- Record observational buy-volume share, signed net flow, trades of at least 0.01 SOL and
  corresponding wallet counts from the existing bounded stream window. Require complete observed
  amounts for numeric value-flow evidence and complete wallet identities for wallet counts.
  Preserve unknowns, cached observation times, venue boundaries and buffer/continuity warnings.
  Show the breakdown in saved decision details and clarify hold-score wording. Keep Baseline,
  learned features, qualification and exit policies unchanged pending prospective evaluation.
  Deployed locally through Settings preparation on 20 September; sustained performance and
  prospective trading effects remain unverified.
- Extend the optional native-skill coverage choices to **55%**, with 70% still the default and
  no lower choice. Keep fitted recipes, sample minima, all non-coverage proof, existing stricter
  receipts, chronology and permissions unchanged. Use the server's advertised Settings choices
  and reject unsupported drafts. Include 55% activation, health, recovery, restart and bounded
  contender checks. Deployed locally through Settings preparation on 20 September, preserving
  the existing 60% selection. A lower requirement accepts less complete evidence and is not
  established to improve trading. Rollback readers must
  understand saved 55% records even after another setting change.
- Isolate Solana HTTP operations by configuration generation, including changes during quota,
  fallback and market-lock waits. Old results cannot change a new endpoint's cooldown or update
  learning, held-position or candidate-safety evidence. Serialize settings changes with result
  application. Reset ordinary WebSocket backoff only after both subscriptions acknowledge and
  valid activity arrives at least 60 monotonic seconds later; preserve rate-limit handling and
  five-minute learning continuity. Add bounded, text-free provider diagnostics and selected/
  unselected deadline bands. Keep Discovery ordering and collection capacity unchanged after
  alternatives failed safety counterexamples. Recheck shutdown/configuration between decoded
  events in one notification, and retain the correct endpoint role for obsolete responses.
  Deployed locally through Settings preparation on 19 September; sustained improvement remains unproven.
- Follow up on burst diagnostics and optional AI dispatch. Start optional report cooldowns at
  interval collection, retry samples evicted before collection, coalesce same-scope cumulative
  summaries and fairly admit delayed streams within existing limits. Retain coherent slow
  market-batch and dashboard samples, including bounded AI CPU/wait detail. Skip future-only
  AI outcome executor calls while preserving event-loop yields, pending-token priority,
  outcome deadlines, fees and failure semantics. Reject malformed slow-sample elapsed values
  before queue comparison without interrupting valid reports. Deployed locally through Settings
  preparation on 19 September; sustained burst improvement and new Champion readiness remain unproven.
- Correct duplicate Entry coverage-freshness rows while retaining finite-value sanitization
  and immutable qualification. Expand saved-generation evidence details with family-specific
  counts, chronology exclusions and recorded periods, without reconstructing historical cohorts.
  Missing or malformed dates, including impossible calendar dates, remain unavailable.
  Keep the 1,000-observation window, fit recipes, proof and permissions unchanged. Add a fixed
  optional-event-type loss breakdown within the existing diagnostic event budget. This polish
  was deployed locally through Settings preparation on 19 September and included in v1.10.11.
- Add a collapsed Learning requirements section in Settings with 70% (default), 65% and 60%
  native skill coverage choices. Persist a versioned requirement independently of market/cohort
  identity; freeze it in new fitted, battle, activation and recovery proof. Require prospective
  validation after a change, fence in-flight fitting across changes, and atomically revoke
  authority that cannot meet a raised requirement. Keep failed trials closed, all other proof
  gates and fixed battle budgets intact, and Coach-derived support at 70%. Deployed locally
  through Settings preparation on 19 September and included in v1.10.11.
  A lower requirement accepts less complete evidence, not better performance.
- Recover diagnostic collection after historical lag when admitted market work has drained.
  Admit local learning work after five quiet seconds following a successful batch, preserving
  priority, maintenance/storage, job expiry and context rechecks. Account for dequeued work
  during the consumer handoff; leave RPC freshness and Champion proof unchanged.
- Add bounded collector admission counters, polling delay and coherent worst-operation samples
  for storage, heartbeat and event persistence. Keep nested elapsed times distinct from CPU
  time and retain existing diagnostic budgets, cadence and proof-event priority.
- Store optional fee provenance on new paper receipts and provide a pure arithmetic replay
  audit. Preserve execution formulas, ledger values and schema 16. Legacy or malformed optional
  provenance cannot make historical holdings unreadable; missing evidence is not a passed audit.
- Add a bounded four-publication diagnostic backlog, preserving original timestamps and group
  indices while retaining the eight-event writer limit and existing cadence. Show pending
  collection separately; retain honest overflow/error counters and valid malformed-report siblings.
- Add opt-in admitted-RPC selection samples by lane/horizon, with explicit exclusion categories,
  unique route budgets and deadline bands. Preserve selections, clocks, priorities and guards.
  Isolate malformed or extreme clocks on already-excluded records from the optional sample;
  report unclassifiable clocks separately without changing the selection result or evidence.
- Filter ineligible Policy history before chronological sorting. Preserve independent earliest
  identities, the proof window, missing/negative outcomes, immediate health checks and permissions.
- Index order-to-Policy decision lookups without rewriting evidence or changing
  schema 16. Preserve atomic order/link commits and deterministic legacy duplicate selection;
  split writer-lock admission and lookup timings within existing diagnostic budgets.
- Retain optional numeric coverage counts on newly fitted Entry and Manipulation
  artifacts. Explain each Entry family's saved cohort, including valid quote failures and unknown
  outcomes. Preserve the complete denominator, negative returns, chronological embargo, Policy
  separation, payload hashes and every qualification/activation requirement. Historical counts
  are not reconstructed from current collection, and RPC collection pressure is unchanged.
- Prune obsolete in-memory position route probes at existing heartbeat/watchdog boundaries,
  preserving current holdings and saved terminal evidence. Ignore late probe results for an
  earlier position in the same mint.
- Add bounded cumulative dashboard-section and learning-RPC timings, with precise post-fetch
  discard reasons. Separate low-priority detail events preserve existing diagnostic byte limits
  and proof priority; diagnostics never influence collection or qualification.
- Clarify the difference between usable outcome coverage, prediction accuracy, fitted-generation
  proof and permission to influence decisions.
- Prioritize training/proof over optional diagnostic events within the existing eight slots;
  attribute input losses and whole-interval losses with fixed counters. Compression omissions
  remain separate. Keep the saved loss count and recording-gap flag consistent when the
  background writer rejects an interval. Distinguish routine-storage guards from explicit
  upgrade preparation.
- Base retention chunk adaptation on measured SQLite query work, preserving absolute deadlines
  across writer-lock waits. Briefly defer nonurgent cleanup for an admitted learning request
  only when recent capacity evidence allows it, with an eight-second deferral bound.
- Queue one shared dashboard refresh through storage activity, without holding the market lock
  while waiting. Measure remaining snapshot assembly work without caching health or permissions.
- Validate existing 5/10/20-route batches against slow replies, exact checkpoint deadlines,
  stale results and all post-fetch guards. Keep collection settings and safety rules unchanged.
- Preserve earlier diagnostic publication reports at an admitted boundary near the normal
  collection deadline, sharing one bounded cadence with the regular collector. Recheck pressure
  and job validity afterward; leave long catch-up and unavailable/full writers to normal recovery.
- Add bounded worker-detail timings for broker operations, decision persistence and RPC outcome
  application, with separate dispatch/resume measurements. Attribute collector/reporting exceptions
  without changing transaction semantics, proof, event-slot limits or the diagnostic disk budget.
- Retain schema 16, the default 70% requirement, chronological validation, evidence separation,
  Champion permissions and fixed recovery windows. No new season or data reset is required;
  changing the optional coverage setting requires prospective validation under its new revision.

The latest saved-evidence presentation and diagnostic-loss polish was deployed locally on
19 September. See the [build and rollout checks](docs/V1_10_11_VALIDATION.md#learning-presentationdiagnostic-polish-live-rollout--19-september-2026)
and [bounded follow-up review](docs/V1_10_11_VALIDATION.md#post-rollout-read-only-edge-review--19-september-2026).
The sample does not establish sustained burst performance; earlier losses and limited disk
headroom remain open concerns.

The earlier idle-recovery, slow-work evidence and receipt-audit additions were deployed locally
through Settings preparation on 19 September. See their
[rollout record](docs/V1_10_11_VALIDATION.md#idle-recovery-and-audit-live-rollout--19-september-2026)
and [local validation](docs/V1_10_11_VALIDATION.md#idle-recovery-and-audit-follow-up--19-september-2026).

The diagnostics/cleanup/dashboard follow-up and subsequent publication-boundary collection and
worker-detail timings are deployed locally through Settings upgrade preparation. Community
publication remains on hold for longer natural-traffic validation.
The order-lookup and fitted-coverage changes were also deployed locally through Settings on
18 September 2026; historical artifacts remain unchanged and new reports require natural refits.
See [validation and rollout status](docs/V1_10_11_VALIDATION.md).
The publication-backlog, selection-sampling and proof-sorting follow-up was deployed locally
through Settings preparation on 19 September. The
[rollout record](docs/V1_10_11_VALIDATION.md#publication-retention-live-rollout--19-september-2026)
distinguishes packaged and continuity checks from short live observations and remaining limits.
These changes do not promise
70% coverage, a Champion, profitable trading or sustained burst capacity.

## 1.10.10 - 2026-09-09

- Remove future-outcome tie breaking from Entry top-group validation. Use equal boundary-tie
  weights for Linear, XGBoost and Baseline comparisons; require the corrected validation contract
  for native Entry qualification and activation while preserving historical artifacts.
  Keep XGBoost qualification and participation labels consistent with that contract while
  retaining historical Champion and suspension labels.
- Commit Champion grants, upstream/downstream authority, mode and manual consent before
  publishing memory. Preserve tournament object references. Safety revocations remove all
  affected authority even on a failed save and retry before granting new support.
- Collect new Coach forward studies from canonical, post-selection Policy entries. Persist
  bounded enrollment and pending evidence; evaluate chronological resolved prefixes, retain
  unknown outcomes and detect unscanned retention gaps. Close unfinished legacy studies once
  without rewriting their results or changing contribution permission. Active studies avoid
  repeated historical-screen reads; internal enrollment records stay out of dashboard payloads.
- Preserve valid Coach outcome differences beyond the single-return range, including their
  confidence bounds, so large gains or losses do not make persisted research unreadable.
  Research thresholds and the underlying fee-inclusive outcomes are unchanged.
- Show newly reported reserve-validation faults even while the dashboard snapshot is stale.
  Preserve existing market warnings, fresh-confirmation recovery and request pacing; this is
  a display correction with no trading, learning or backend scheduling change.
- Recover stalled dashboard WebSocket handshakes, missed close events, network changes and
  suspended browser sessions without a reload. Preserve bounded backoff and shared in-flight
  refreshes, keep fallback polling from being postponed by retries, and suppress notification
  refreshes in hidden tabs. Label the fallback **Auto refresh**; backend trading is unchanged.
- Add a passive Champion impact panel in Learning Overview. Compare frozen decisions on matched,
  fee-inclusive checkpoints for each active skill and the exact combined team. Preserve unknown
  outcomes in coverage, show uncertainty and reset the comparison scope on season, version or
  activation changes. Reuse bounded Policy evidence without new storage, model calls, permissions
  or trading changes. This is not a second portfolio or a measure of realized account profit.
  Distinguish Shadow learning awaiting active support from paused comparisons, including after
  a replacement crown. Keep suspended skills labelled separately and hide inactive results.
- Let Coach research resume during a freshly assessed adaptive hold after the normal review,
  while preserving order, market-pressure, restart/season freshness and hard-exit guards.
  Bound the complete inference request to its 75-second budget. Keep research screening,
  forward proof, contribution permission and trading rules unchanged.
- Score unsupported Entry/Manipulation proposals as Baseline fallback in shared battles and
  manual health/join checks. Count only executable, supported vetoes as winner vetoes. Preserve
  unavailable outcomes, qualification thresholds, existing Exit proof and frozen replay history.
- Show XGBoost training eligibility from the latest matching Linear/XGBoost fit, rather than
  the largest retained training count. Explain that familiar Policy cases may be kept or vetoed.
- Add bounded collection diagnostics by evidence lane and horizon, including RPC failure stages
  and completed/expired checkpoints. Emit compact periodic events within existing storage limits;
  no additional per-attempt database writes, deadline changes or live configuration changes.
- Recheck temporary reserve-collection guards after 1–1.25 seconds instead of losing a full
  interval to brief maintenance or market pressure. Keep the configured wait after every actual
  attempt, provider backoff, disabled/idle pacing and all market-protection guards.
- Record bounded expiry attribution by the last known RPC stage, with separate trajectory clocks
  and explicit unknown history after restart/eviction. Add low-priority heartbeat substep timings;
  preserve evidence records, operation order and diagnostics storage limits.
- Report repeated shared-account layout failures separately from market lag and process health,
  with independent learning/watchdog and curve/swap status. Preserve rejection of unreviewed
  extensions and add independent public-account regression fixtures.
- Include bounded account-layout lengths and sample digests in optional diagnostic events.
  Separate cumulative learning dispatch and resumption waits without enlarging interval records
  or displacing queued proof. Unknown layout bytes are still rejected.
- Skip market-event learning worker dispatches between checkpoints, checking Discovery and
  Policy entry clocks independently. Preserve due/expired evidence, feature updates, held-position
  processing, joined cancellation and the unchanged training/proof populations.
- Decode the holder-reward Global, BondingCurve and Pool extensions using official Pump
  documentation revision `f216b6724c6ede79d7cef9ce210b741f7e17e93b`. Keep existing fee amounts,
  event prefixes and legacy accounts; reject malformed booleans, nonzero partial fields and
  later unknown extensions. Creation permission does not disable trading existing coins.
- Reuse Discovery feature-vector validation only inside one locked dashboard response. Drop
  temporary checks on completion or error; never reuse them across threads or later responses,
  or cache coverage, health, permissions or qualification conclusions.
- Support the Pump/PumpSwap account extensions documented in the official Rust client 0.1.13,
  including configured creator fees and Mayhem AMM fee-tier supply. Keep legacy account support,
  unchanged stream/event decoding, fee-component rounding and current route validation. New
  reserve receipts identify the revised recipe; saved outcomes are not rewritten. See the
  validation record for the isolated checks, confirmed live collection recovery and observation limits.
- Retain schema 16, the 70% coverage requirement, fees, training/proof separation and Baseline
  boundaries. A comparison spanning the scoring correction begins a partial replay; new battles
  retain their complete recording. No new season or learning reset is required.

See the [v1.10.10 validation record](docs/V1_10_10_VALIDATION.md) for regression results,
the isolated collection-capacity comparison and remaining live-observation requirements.
The additional Pump Global suffix observed on 12 September is covered by the pinned holder-rewards
contract. Initial post-deployment checks confirm collection recovery; mature coverage and sustained
burst performance still require longer observation.

## 1.10.9 - 2026-09-08

- Separate suspended trade support from an ongoing shadow comparison in Champion Arena.
  Preserve genuine learning/source pauses, saved evidence and unavailable-artifact states.
- Record failed recovery checks for new fixed trials and display compact results. Legacy trials
  remain readable without inventing missing reasons; failed windows do not restart.
- Add one bounded Linear Exit family using original entry features and allowed review horizons.
  Train before the chronological embargo, validate against both Baseline and the unchanged fixed
  selector, then require fresh common-forward battle and independent activation proof.
- Freeze the reigning Champion identity in contextual predictions so replacing a suspended
  Champion cannot reuse battle evidence for activation. Keep unavailable post-crown outcomes in
  coverage and reject activation receipts from earlier review builds without that separation.
- Persist an entry-frozen contextual review plan through order latency, fills and restart.
  Current permission, health, exact policy/context and upstream activation epochs override the
  plan. Missing, unfamiliar or incompatible context uses Baseline normal-review timing.
- Preserve stop loss, structural and trailing exits, absolute hold limits and execution checks.
  Contextual Exit works with independently qualified upstream skills and Coach contenders;
  unknown sized quotes remain unavailable when evaluating an Exit/Sizing combination.
- Verify contextual payloads at selection, activation, health, recovery and restart boundaries.
  Retain immutable Champions and use a distinct activation receipt for safe older-build fallback.
- Keep all supported skill/family combinations in bounded diagnostics summaries, with optional
  fixed-reference comparison fields readable by earlier schema-1 diagnostics readers.
- Move advisory detail and Results revision reads off the event loop with bounded reader waits,
  retryable pressure responses, joined cancellation and unchanged cohort/accounting checks.
- Value each heartbeat/watchdog update once while preserving durable marks, exit assessments,
  due-order guards and fresh standalone order processing.
- Recheck market pressure before publishing completed training. Keep one bounded workspace,
  reject stale results, retain cancelled requests and admit small candidate backlogs safely.
- Release a prepared training job if forced task cancellation interrupts its result handoff.
  Preserve a pending retry without publishing the cancelled job or leaving the learner busy.
- Reuse derived values within the existing trade window, validate Exit timing and attribution
  together, and share Policy population selection only within one outcome update. Health,
  permissions and suspension decisions are recalculated; no proof is cached across updates.
- Order prefetched events by their freshly checked priorities so newly protected mints take
  precedence within that finite batch. Preserve urgent limits, expiry and loss reporting.
- Retain schema 16, existing learning populations, Entry Linear/XGBoost recipes, permissions,
  coverage thresholds, fixed Exit candidates and all v1.10.8 recovery and performance changes.

## 1.10.8 - 2026-09-08

- Allow a health-suspended Champion to earn support back through one fixed prospective shadow
  trial, with existing coverage, advantage, harm and permission gates. Preserve failed trials,
  suspension history and Champion generations; commit restored authority atomically.
- Keep identical native deterministic Exit fits in the audit without redundant battles or loss
  of a different queued contender. Explain suspension and recovery in compact expandable details.
- Retry transient diagnostics export reads within short per-page and per-export limits. Reduce
  slow query pages within the existing deadline and retry budget, retaining fully read rows
  instead of retrying the same prefix after scheduling delays. Distinguish lock contention,
  query deadlines, file failures and invalid records in incomplete downloads,
  and report recorded history that disappears instead of falsely completing an empty or partial
  export. Keep recording, retention, trading and learning behaviour unchanged.
- Preserve verified zero protocol fees in new learning observations and correctly label their
  provenance in execution receipts. Unknown fees still use the configured fallback.
- Join Coach workers through repeated cancellation and condition forward updates on the saved
  study still matching, so a refresh cannot overwrite a newer contribution handoff.
- Move Coach active-study and control-response reads off the main async loop. Recheck research
  permission, market pressure and the skill context after the monitor lookup returns.
- Process retained forward studies in bounded indexed pages beyond the recent display window.
  Keep exact contract/dependency matching and fairly retry waiting contributions across restarts.
- Let forward monitoring yield under market pressure. Skip a Coach history read during inference
  backoff only when no unfinished forward study requires monitoring.
- Reuse Policy selection within one dashboard response or tournament pass, without caching
  qualification or health decisions across evidence changes.
- Avoid redundant skill-state writes while preserving pending candidates, Champion history and
  replay records. Keep replay work pending until the enclosing publication transaction commits,
  so a rollback can retry it without requiring new evidence.
- Retain schema 16, Baseline boundaries, saved permissions, historical evidence, Linear/XGBoost
  recipes and the 70% coverage requirement. No learning reset or new season is required.

## 1.10.7 - 2026-09-07

- Prioritize checkpoints in their final 15-second collection window within each evidence lane.
  Preserve the 3:1 Policy/Discovery share, request limits, original deadlines and unknown outcomes.
  A shared Policy/Discovery token keeps the earliest eligible clock while using one fetch slot.
- Keep a bounded cache of unqueryable route identities so they stop consuming RPC selection slots;
  retry when the identity changes. Cached fresh evidence and transient RPC failures remain eligible.
- Retry brief diagnostics lock deferrals at the next five-second poll without reporting false
  data loss. Actual collection failures and long recording gaps remain explicit.
- Record bounded learning-refresh deferrals, requests, accepted routes and failures in the separate
  diagnostics history. Report a discarded response as yielding and clear recovered worker errors.
- Match current Entry coverage to its source, feature schema and Baseline contract. Preserve compact
  Policy identities across payload retention so later seasons cannot recycle a token into proof
  or release its Discovery twin into training. Schema 16 backfills retained evidence without
  inventing deleted history; rolling back requires the matching pre-upgrade data backup.
- Separate Coach research/battle context, fresh crown activation and active health receipts.
  Require new composition proof after replacement and count missing mature health receipts as
  unavailable. Preserve native activation receipts and every existing permission and risk guard.
- Keep one bounded waiting Coach slot separately from native model families. Compare validation
  scores only for matching cohorts and cutoffs; otherwise serve waiting cohorts chronologically.
- Use an indexed equity-retention boundary without changing which rows are retained. Stream exact
  season accounting and indexed entry joins, removing the 100,000-fill authority/history limit.
- Match retained Policy identity to its original episode and exact UTC entry time, including
  same-season re-enrollment, equivalent timezone offsets and subsecond timestamps. Later journal
  records cannot recreate independent proof or release a reserved Discovery token into training.
- Require matching Policy populations as well as Discovery cohorts before comparing Entry family
  scores. Include resolved unavailable outcomes in that provenance; legacy or mismatching metadata
  keeps chronological waiting order without changing qualification thresholds.
- Keep Results/Seasons snapshots consistent across fills, currency changes and season rollover.
  Bound retries and cancel interrupted readers before starting another scan. Reuse bounded closed
  results only at the same accounting revision while refreshing open positions from indexed buys.
- Exercise actual Coach battle wins, fresh activation, healthy/harmful/unavailable evidence and
  restart across all four skills, including replacement of an active native Champion.
- Reduce repeated learning work by filtering unusable training rows before Policy identity checks
  and reusing only immutable identity digests in a bounded process-local cache. Proof, coverage,
  retained identity receipts and active health are still evaluated from current evidence.
- Invalidate market-event storage counts inside the writer boundary so committed events cannot
  expose an old cached count or wait a second time behind maintenance just to invalidate it.
- Join submitted engine thread work before cancellation releases its owner, including repeated
  cancellation during shutdown. Recheck training admission after waiting for the event boundary,
  preserving pending requests when market pressure or maintenance has arrived meanwhile.
- Reuse the Discovery training count within one dashboard response and the exact Policy population
  within one active-health pass. Recompute health for every skill and rebuild the population at
  the next pass; unavailable receipts and immediate demotion remain effective.
- Add bounded worker CPU, executor/event-loop delay and event-boundary wait diagnostics to help
  distinguish remaining burst costs. Queue limits, loss reporting and checkpoint budgets stay intact.
- Avoid marking and saving the same held position twice within one market update. Independent
  order processing still refreshes marks; exit assessments and season attribution remain durable.
- Commit the first newly arriving urgent event immediately, then persist its queued backlog in
  groups of at most 16 without waiting for more events. Preserve priority changes between events,
  duplicate handling, rollback/cancellation boundaries and the finite per-batch urgent allowance.
- Preserve Linear/XGBoost recipes, the 70% coverage requirement
  and independent Champion proof. Improved collection does not guarantee qualification or profit.
- Update release metadata, Docker quick start and documentation for v1.10.7, with fresh live
  screenshots in a separate version folder. Earlier screenshots remain unchanged.

## 1.10.6 - 2026-09-07

- Coordinate candidate pruning and enrichment selection with in-flight market and learning updates.
  Preserve newly pending evidence during concurrent updates and keep provider requests outside
  the short shared boundary. Learning, qualification and trading rules are unchanged.
- Explain the Coach's research-to-Challenger path and expose **Allow when ready** before proof
  completes. Save advance contribution permission without resuming paused learning or research;
  preserve all forward-proof, tournament, activation and Local AI Off guards. Keep confirmed
  opt-ins and revocations visible if refreshing fails, and reconcile uncertain save responses
  with fresh server state.
- Keep native Manipulation and Sizing activation proof progressing when a downstream Champion
  is already active. Match exact upstream versions using frozen bounded shadow comparisons;
  require downstream skills to requalify after the join. Scope automatic-support health to the
  current activation and upstream composition, preserving all sample, coverage and harm gates.
- Match diagnostic skill summaries to the current Baseline and feature schema after upgrades,
  and record active support from the runtime skill map. Preserve historical evidence without
  mistaking an older cohort for the current Champion or changing learning/trading authority.
- Let newly arriving position, order and due-checkpoint events interrupt prefetched candidate
  batches, with bounded admission and unchanged persistence, duplicate and season-boundary guards.
  Reduce stream-decoding CPU with the existing native public-key codec and avoid rebuilding the
  same configuration fingerprint for every row in learning views. Preserve proof and risk rules.
- Align battle and Coach sample-minimum labels, Entry activation milestones and paused proof
  messages. Distinguish saved Shadow reviews, approved Coach research contributions and legacy
  Guarded entry vetoes without exposing new trading controls or changing qualification rules.
  Report season win-rate changes in percentage points and align Synthetic demo guidance.
- Clarify training intervals, retained observations and Champion support counts. Label sample
  minima separately from coverage, distinguish battle evidence from activation proof, and keep
  the observed denominator under artifact details. Paused support stays explicitly labelled.
- Summarize saved Champions and actual skill support across all skills in the Learning overview.
  Keep Entry proof labels specific to Entry, including when another skill is active first.
- Add explicit automatic Champion support permission. A non-Entry skill may be the first active
  skill only after its own qualification and fresh Baseline/composition proof. Keep all existing
  sample, coverage, uncertainty and harm thresholds. Persist activation receipts, validate them
  on restart, and remove affected authority when dependencies change or health fails. Reject
  legacy manual activation while automatic support is enabled, including while paused.
- Freeze bounded Sizing decisions for participation proof. Exit/Sizing combinations require
  executable evidence at that bounded size and both horizons; missing older receipts stay unknown.
- Show the saved season number, elapsed duration, starting bankroll and season peak in Arena.
  Add hover, touch and keyboard equity inspection in Arena and Replay, with Journey/Timeline
  spacing. Label older hourly closes and exclude rollups overlapping recent exact checkpoints.
  Keep observations with the same timestamp individually selectable across history refreshes.
  Label scale high/low beside the chart in Arena and Replay, keep flat ranges readable, and
  put chart guidance behind a compact help button. Keep the latest shown or selected values
  visible, with hourly closes labelled when inspected.
- Clarify pause/resume and automatic-support controls, distinguish permission from influence,
  and stop describing a previous model fit as proof of the current training-row minimum.
- Update release metadata and upgrade guidance for v1.10.6. Refresh the README with new
  desktop/mobile captures from the running v1.10.6 app in a separate versioned screenshot folder,
  preserving all earlier captures.
- Add compact per-season strategy usage in Results, including applied Champion skills, legacy
  learners and AI vetoes. Preserve first-use identities across restarts and season rollover;
  distinguish mixed, partial, unknown and no-decision histories without inferring past influence.
  Schema 15 adds a bounded usage sidecar; historical scores and learning gates are unchanged.
- Trim in-memory trade buffers to the five-minute feature window while preserving its inclusive
  boundary and capacity-loss evidence. Feature values and decision rules are unchanged.
- Reduce private training copies by leaving bulky reserve audit payloads in the durable journal;
  retain all fitting values, missing outcomes, timestamps and Policy sizing evidence. Release
  serialized inputs after reconstruction and completed workspaces before the trainer waits.
- Pace storage retries while market processing is busy, preserving bounded cleanup catch-up.
- Defer optional Shadow AI assessments while market work, training or another generation is busy.
  Recheck queue age, AI mode and maintenance before inference; expose the deferral reason.
  Preserve inference deadlines, the 70% coverage requirement and all promotion/execution gates.

## 1.10.5 - 2026-09-04

- Repair PumpSwap quote identity during fully validated reserve refresh and commit it atomically
  with watchdog reserves. Migrated/restored holdings with a cached native-SOL marker recover
  through fresh Pool/vault proof, including legacy states incorrectly marked verified. Keep
  unsupported pools, stale responses, empty-liquidity rules and historical outcomes unchanged.

- Refresh the README with dated live v1.10.5 desktop/mobile captures in a new screenshot folder,
  preserving earlier versions. Add capture provenance and a read-only headless capture script.

- Retain the Arena’s last measured advantage and first-Champion proof during delayed updates,
  with an evidence timestamp and compact delay label. Pause live moves without blanking valid
  evidence; keep missing estimates unknown and retain existing qualification and freshness gates.
- Show fighter signatures on skill launchers, preserve selected profiles when model generations
  change, and explain family chest marks separately from cosmetic armor and handheld shields.

- Support verified Mayhem curve refresh using current mint supply for SDK-compatible sell fees;
  retain owner, mint, route, slot, timestamp and token-extension checks. Save compact failure
  evidence on unquotable checkpoints without inventing returns or rewriting historical outcomes.
- Replace bulk decision deletion at season handover with an atomic journal rotation and bounded,
  restart-recoverable cleanup. Add season-boundary timing to diagnostics; retain schema 14.
- Give storage cleanup a separate paced worker and bounded count refresh with per-counter ages.
  Yield routine cleanup during model fitting to keep learning ahead of retention catch-up.
  Show measured raw-history backlog in Settings and rate-limit compact cleanup diagnostics.
- Allow optional Coach research during healthy open positions and ordinary market batches;
  cooperatively pause read/screening work under pressure, retaining complete cohorts and joining
  cancelled workers. Pending execution, stale positions, imminent reviews and training take priority.

- Copy complete training cohorts in immutable batches of up to 32 rows per input category and
  yield between reconstruction batches. Preserve row order, Policy sizing trials, fit outputs
  and authority checks; reject partial or malformed copies without publishing evidence.
- Reuse one fresh portfolio valuation within each sizing calculation, preserving calculated
  sizes and performing fresh submission/fill checks after cash, reservations or marks change.
- Keep Local AI qualification history reads off the core reader lock; use additive chronological,
  evidence-retention and trajectory indexes without changing schema-14 records or proof gates.
- Adapt dashboard snapshot reuse to measured read cost and market/training pressure (5–12
  seconds), retaining explicit invalidation, real timestamps and one fair refresh waiter.
- Add bounded operation timings inside market batches to distinguish persistence, features,
  checkpoint updates, broker work and candidate evaluation without recording market payloads.
- Prevent periodic AI Coach history reads from holding the core database reader lock. Check
  market/training pressure before reading, fetch through a detached read-only connection, sort
  compact keys instead of full JSON records, and abandon interrupted reads without evaluating
  partial evidence. Move candidate screening off the event loop and recheck pressure, research
  permission and cohort identity before inference. Preserve observation contents, chronology,
  proof thresholds, Shadow mode and the main database schema.

- Add bounded local diagnostics history with a separate 512 MiB allowance, a dedicated I/O writer
  thread, fixed queues, storage-pressure guards and authenticated paged exports from Settings.
  Preserve build/configuration identities, non-overlapping event counts and latency histograms,
  real fit and cleanup completions, compact skill proof and existing conservative equity samples.
  Keep actual fit timings after readiness-only checks. Record gaps and partial/mixed intervals;
  do not create missing history, use diagnostics for training or change qualification gates.

- Include degraded market processing in the compact system status, using existing snapshot and
  fallback health responses. Keep warnings through successful HTTP requests, missing status and
  stale cached reports; clear them on confirmed recovery without treating historical drops as a
  current fault. No extra polling or changes to trading, learning, storage or provider settings.

- Remove the brief 2D fighter flash while a selected 3D Arena loads. Reuse the active renderer when
  switching skills, replace and dispose only the old fighter resources, and remember Auto's last
  measured tier in the local browser. Preserve explicit graphics choices, adaptive performance
  safeguards, hidden-stage deferral, reduced motion, 2D fallback and disposal on close.
- Separate Entry's latest Linear and XGBoost proof from current activation readiness. Bind saved
  validation and policy measurements to each named artifact, preserve unknown historical values,
  identify the actual activation subject, and explain the single Entry crown and separate consent.
  Keep older-server diagnostics explicitly Linear. Add a read-only status report without changing
  training, qualification, activation or trading rules. Clarify exact-zero battle retentions and
  single-point uncertainty ranges without inventing an advantage or asserting identical policies.
  Fall back safely for unsupported or incomplete proof-report envelopes in both the panel and
  its summary, without treating an unknown report version as current Champion evidence.
- Extend stable fighter identities with shared SVG/3D helmet, visor, shoulder, emblem and trim
  details. Add family marks and branching XGBoost antennae without changing existing colours,
  builds, crests or signatures. Give fighters repeatable strike, defence, pose and celebration
  styles, bounded to the existing rig and clip durations. Preserve recorded results, unknowns,
  first-Champion ceremonies, reduced motion, graphics fallback and resource cleanup. No learning,
  trading, API, recording, dependency or server-configuration changes.
- Show valid early comparison averages as preliminary, with evidence counts beside the fighters.
  Build a bounded chart from already-shown replay checkpoints, preserve unknown gaps and exact ties,
  and name the saved result near playback controls. Keep promotion gates, guarded fighter momentum,
  trading logic, backend recordings and playback/resource budgets unchanged.
- Distinguish candidates still qualifying from actual battle contenders, label previous battle
  results as historical, and explain why a saved Champion can appear alone. Allow status labels
  and card footers to wrap on small screens; learning and trading behaviour are unchanged.
- Record up to 32 actual tournament checkpoints for historical comparison playback, preserving
  exact values, immutable participants and the final result. Keep legacy recaps final-only and
  label partial or sampled recordings. Synchronize the comparison bars and illustrative fighter
  exchanges; support pause, scrubbing, reduced-motion stepping and responsive controls. Read
  recordings on demand with cohort and result validation, cancellation and no polling. Store
  optional records separately in existing transactions without changing qualification, scoring,
  trading decisions or schema-14 compatibility.

- Clarify Arena live advantages, exact ties, retained crowns and inconclusive results with named
  explanations. Add a fixed-scale contender advantage bar with live uncertainty, separate shared
  evidence and first-Champion check progress, and expandable comparison numbers. Keep missing,
  stale or insufficient evidence neutral; never display win probabilities or manufacture a crown.
  Preserve backend trading, training, qualification, provider calls and graphics resource budgets.
- Accept UTF-8 Basic-auth passwords and reject incorrect Unicode credentials cleanly for HTTP and
  WebSockets. Bound decoded XGBoost runtime objects to eight recently used models and evict archived
  entries, preserving saved artifacts, model recipes and qualification rules.
- Restore XGBoost's one-thread execution setting after loading portable model JSON; explicitly
  bound training/prediction input conversion as well as fitting.
- Following live review, skip no-op training before copying retained history and omit audit-only
  fields from frozen fitting inputs, preserving Policy sizing trials and identical fitted outputs.
  Expose preparation, reconstruction, fitting and publication timings separately.
- Preserve a single dashboard refresh through browser timeouts/cancellation; shrink maintenance
  transactions adaptively, interrupt overdue SQLite cleanup, and join workers before shutdown.
  Invalidate storage caches inside committed cleanup transactions so yielding does not reacquire
  a busy writer lock. Verify writer contention and recovery from a failed dashboard refresh.
- Recognize v3 season accounting alongside v2 without merging generations; exclude elective reset
  boundaries from comparisons while preserving their raw scorecards and historical eligibility.
- Bind skill proof gates to the displayed contender, clarify Champion availability and local AI
  roles, and timestamp retained API row counts separately from refreshed storage capacity.
- Add an optional Champion Arena to the four Challenger skill cards and Champion Journey, with
  stable original robot fighters, evidence-driven exchanges and explicitly labelled result recaps.
  Show immutable identities, actual testing pairs, proof metrics and current influence separately.
- Keep first-Champion, promotion, crown retention, inconclusive and interrupted comparisons distinct.
  Freeze completed recaps across later snapshots; fence views and asynchronous history by cohort.
  Pause live exchanges on stale or uncertain snapshot provenance without inventing outcomes.
- Lazy-load a pinned Three.js renderer with original articulated geometry, one selected stage,
  bounded motion, adaptive quality, reduced motion, complete 2D fallback and explicit GPU cleanup.
  Add keyboard focus handling, responsive layouts and a session-wide limit on context-loss retries.
- Pause stages clipped by scrolling, defer graphics initialisation while hidden and count only visible
  loading time toward the timeout. Preserve early Skip commands, recover keyboard focus after a
  control disappears and retain incomplete historical outcomes in 2D without a misleading ceremony.
- Distinguish first-Champion qualification and coronation from completed battles. Add matching static
  portraits to Reigning Champions, preserving retention counts and suspension labels without loading 3D.
- Bound manually paged Champion history in memory, preserve access to older pages, handle obsolete
  cursors and propagate cancellation before an already-aborted history request reaches fetch.
- Preserve all v1.10.4 trading/learning rules, risk profiles, model generations, consent and schema 14.
  No new Solana/AI calls or learning writes; graphics settings remain browser-local.
- Update release metadata, usage/rollback guidance, dependency notices and validation evidence.

## 1.10.4 - 2026-09-04

- Bound automatic season resolution with one persisted five-minute unknown-inventory deadline
  after the configured verified grace period, and drain a finite admitted event set before rollover.
  Preserve Stop, pending-order, active-position, health and persistence gates; expose fresh progress.
- Require complete, matching on-chain account validation and distinct advancing slots for terminal
  probes. Failed refreshes remain unknown. Confirmed write-offs remain complete losses; unresolved
  inventory remains non-comparable without discarding valid lessons.
- Rotate cached checkpoints fairly between Policy and Discovery, and add an optional, disabled by
  default background reserve worker with shared RPC quotas, bounded batches and immutable snapshots.
  Validate mint, program ownership, PDAs, vault mapping, token state, current fee configuration,
  timestamps and slots. Do not extend freshness or lower the 70% qualification requirement.
- Score Exit tournaments on all required paired horizons and advance governance on secondary
  checkpoints. Version this proof and suspend previously promoted Exit authority until requalified.
- Freeze training inputs and publish only against matching authority/runtime context. Allow Coach
  work with dormant inventory when the event pipeline is quiet; preserve its zero trading authority.
- Commit each training publication as one transaction and expose its in-memory candidate state only
  after commit. Failed writes and commits roll back and remain retryable across restart.
- Discard parked events and fence already-dequeued batches when switching Mainnet/Demo; release
  admitted batch accounting if collection is cancelled before processing starts.
- Preserve original Decision Lab checkpoint fees and require fresh, funded executable exit routes;
  use critic schema v5 for new qualification. Account for individually rounded protocol fees and
  retained LP fees in validated sell quotes.
- Migrate to schema 14 with indexed Champion events, bounded in-memory history, and archived
  metadata for pruned heavy payloads while retaining protected authority/dependency artifacts.
- Update release metadata, Compose refresh controls, upgrade/rollback guidance and verification notes.
  The prospective portfolio experiment remains outside this release.

## 1.10.3 - 2026-09-04

- Replace the five-minute full-table storage scan with fast SQLite page/WAL capacity checks and
  small committed cleanup chunks. Routine work yields to market traffic, receives one bounded
  chance after sustained deferral so retention cannot starve, and remains interruptible by safe
  upgrade preparation.
- Reclassify every queued event against current broker and learning state before expiry or
  persistence, including protection gained earlier in the same batch. Once a season has fully
  finished with a mint and all saved Challenger/AI outcomes are resolved, later trades for that
  mint no longer consume candidate capacity.
- Distinguish transient SQLite BUSY/LOCKED contention from corruption and I/O failure, expose
  protected-event lag plus bounded maintenance timings, and show whether cleanup is working,
  yielding, ready or unable to meet a target without deleting immutable proof.
- Bound equity, AI-assessment and incident retention writes as well as raw trades and decisions.
  Baseline v1.5, feature values, paper execution, learning cohorts, Champion gates and Local AI
  authority are unchanged; no new season or learning reset is required.

## 1.10.2 - 2026-09-04

- Make held-position RPC observations causal with the live event stream: reserve time is assigned
  only after the response has returned and the shared event boundary is held, accepted snapshots
  fence already-queued same/lower-slot rows, and genuinely later same-slot or higher-slot evidence
  remains usable.
- Rebuild live feature state in authoritative Solana-slot order after restart, keep reserve and
  event clocks monotonic across host-clock correction, and retain the existing arrival-time model
  for deterministic Synthetic Demo events.
- Give Pump and PumpSwap watchdog refreshes exact synthetic observation IDs while clearing stale
  stream signatures, so every new paper receipt identifies the reserve source it actually used.
- Add a broker-level fail-closed guard that defers—without failing or mutating—the pending order
  when a proposed fill precedes its reserve observation. The independent database chronology
  validator remains strict, and no schema, Baseline or Challenger authority cohort changes.

## 1.10.1 - 2026-09-04

- Make the Challenger view easier to follow without changing model authority: Entry now shows its
  exact-cohort XGBoost eligibility and current state, Road to influence is explicitly identified as
  Entry proof, and detailed disclosures still begin collapsed.
- Add honest per-skill Champion reign records plus a bounded, paginated battle history. Recent
  rows identify both Champion and contender, while accessible battle details expose the shared
  forward sample, coverage, mean edge, conservative floor, model families and recorded resolution.
  Crown retentions are labelled as failed replacement proof—not guaranteed wins—and suspended
  Champions remain visibly distinct from inactive Shadow Champions.

- Preserve per-mint causality even when the bounded priority queue lets a held-position event pass
  older candidate traffic. Lower-slot, same-slot reorder and clock-regression events can no longer
  mutate features, paper fills, exits, learning or AI outcomes; verified PumpSwap routes also ignore
  late bonding-curve trades.
- Make every new fill independently reproducible with its exact reserve timestamp, event,
  signature, slot, source, route, quote mint, fee and reserve values. Database commits reject fills
  before their order, configured latency or paper position, while marks remain monotonic.
- Detect impossible legacy paper chronology on upgrade without rewriting history. The affected
  season stops safely, cannot auto-roll, rank, compare or qualify learning, and remains visible in
  Latest as **Not counted** until the user starts a clean season; Arena labels that preserved state
  explicitly instead of offering a resume control.
- Keep long-running public-feed memory bounded by pruning causal and decision caches with expired
  candidate features, while queued and saved Local AI outcomes remain protected until resolved.
- Start the `challenger-features-v5` / `learner-v6` authority cohort so evidence collected before
  strict causal execution stays preserved but cannot silently qualify a current Champion.

## 1.10.0 - 2026-09-03

- Add a fixed, single-thread CPU XGBoost Entry contender beside the native Linear learner. It is
  attempted only after 250 training rows, must beat the Linear validation error by at least 2%,
  and still passes every existing chronological, independent-policy and common-forward Champion
  gate; Linear wins marginal comparisons.
- Store nonlinear model JSON in a bounded, digest-verified SQLite artifact table and commit it
  atomically with immutable Challenger metadata. Missing, oversized, mismatched or corrupt payloads
  fail closed and cannot activate or participate in a tournament.
- Make first-Champion family selection independent of training completion order, keep at most one
  waiting generation per model family, and start each queued contender on fresh common-forward
  receipts. Training completed for a no-longer-current mode/configuration remains historical and
  cannot gain current authority.
- Add bounded 5-minute and 1-hour event-pipeline telemetry plus passive SQLite WAL pressure status,
  and show Baseline exact-cohort outcomes without converting unknown exits into losses or wins.
- Show the actual testing contender, model family, first unmet gate, bounded queue and collapsed
  artifact provenance in the Learning Lab while preserving its compact desktop and mobile layout;
  the prominent Demo-separation reminder appears only while Synthetic Demo is actually selected.
- Separate broad discovery observations from generation-bound, actionable policy proof and actual
  paper-execution audit episodes. A later actionable ENTER can now create honest policy evidence
  even when the same mint was first observed as PASS, while one mint-season trajectory remains
  idempotent and cannot inflate sample size.
- Commit evidence lifecycle changes atomically with paper orders, fills, ledger entries and
  positions. Confirmed terminal write-offs retain a conservative loss; provider-unknown dormant
  inventory remains unavailable rather than receiving fabricated P/L.
- Move statistical fitting to one coalesced quiet-time worker. Immediate Champion health and
  tournament safety remain synchronous, while held positions, pending orders and due outcomes keep
  priority over routine candidate learning during market bursts.
- Start `challenger-features-v4`, `learner-v5` and `challenger-skill-v2` qualification. New artifacts
  must prove the exact current `learning-evidence-v2` policy cohort with at least 70% outcome
  coverage, sufficient kept and vetoed cases, a bounded winner-veto rate and positive conservative
  value. Out-of-distribution evidence falls back to the Baseline and can never be counted as a
  successful veto.
- Preserve the complete, restart-safe Champion journey and every artifact it references while
  keeping the Learning view compact. Deterministic contender codenames, separated Discovery /
  Policy proof / Paper execution lanes and a visible current-generation boundary make progress
  easier to understand without changing promotion standards.
- Drive retraining, Champion tournaments, active-skill health and downstream joins from the
  authoritative Policy journal, including a later actionable entry after an earlier completed
  PASS. Requests arriving during an active quiet-time fit remain queued for the next run.
- Refresh the in-memory Paper execution lane only after its accounting transaction commits and
  reconcile unresolved boundary outcomes from SQLite. A display callback failure cannot undo or
  repeat a fill, and provider-unknown inventory never receives fabricated performance.
- Keep first-bankroll controls locked in a clear Creating state while the safe event boundary is
  pending, allow the initial request enough time to finish on a busy upgraded system, and reconcile
  the authoritative snapshot before presenting a lost response as a failed creation.

## 1.9.2 - 2026-09-01

- Add Baseline v1.5 / integrity gates v3: raw trade count and wallet breadth now receive only the
  economic credit supported by meaningful on-chain quote flow, while dust-trade share, median
  size, meaningful volume/wallet participation, path efficiency and rapid reversals become
  coverage-aware evidence. No single small trade or chart shape is a manipulation verdict;
  current entries wait or pass only when sufficiently complete independent evidence corroborates.
- Make the same uninterrupted five-minute candidate window authoritative for current Baseline
  decisions, Challenger lessons, the local Critic and Coach research. Reconnects, represented
  queue shedding, venue changes and a saturated bounded trade buffer fail closed without
  rewriting old v1.1–v1.4 seasons, positions, observations or artifacts.
- Keep structural computation bounded during event bursts with a one-second venue-local cache,
  exclude pre-migration trades from post-migration measurements, and preserve exact freshness and
  missing-data provenance. Held, pending and saved-outcome events keep their protected queue path.
- Prevent synthetic-looking raw activity from earning a long adaptive hold or a larger paper size
  in the new strategy. Persistent corroborated warnings may still request an exit only across
  time-separated fresh executable checkpoints; one burst can neither buy nor force a sale.
- Start `challenger-features-v3`, Coach research v4 and AI Critic v4 forward cohorts. Older evidence
  remains readable and auditable but cannot silently qualify under fields it never observed.

## 1.9.1 - 2026-09-01

- Add Baseline v1.4 uncertainty handling: a new entry waits until integrity evidence reaches its
  minimum time, trade and coverage sample; an extreme isolated warning must clear or gain
  corroboration; and moderate unresolved evidence receives only 70% of the cautious reference
  size. Mature clean evidence may still scale inside every hard cap, while locked v1.3 seasons,
  pending fills, positions and Challenger cohorts retain their exact previous behavior.
- Add Baseline v1.3 / integrity gates v2: extreme wallet-volume concentration combined with
  overwhelming one-trade participation is now an independent concentrated-dispersion category.
  Alone it prevents a size-up; only separate corroboration can reduce or veto an entry. Locked
  v1.2 seasons, pending fills, positions and Challenger cohorts retain their exact prior policy.
- Correct Challenger skill presentation so an unqualified contender with no Champion is shown as
  collecting proof, while a genuinely suspended non-null Champion remains explicitly suspended.
- Replace the static auto-season delay badge with server-authoritative live states for remaining
  verified time, paused progress, due rollover, position management, settlement and data waits.
- Skip the sparse-event batching delay whenever feed work is already queued, reducing recovery
  latency during public-RPC bursts without reordering events, weakening evidence gates or changing
  the protected critical-event backpressure path.

## 1.9.0 - 2026-08-31

- Split the statistical Challenger into independently versioned Entry, Manipulation, Sizing and
  Exit skills with immutable candidates, saved champions and restart-safe common-forward
  tournaments; a weaker new candidate no longer replaces the best proved artifact.
- Add one explicit activation consent, bounded per-skill composition, exact decision audit
  receipts and rolling health suspension. Later skills can join only after incremental forward
  proof beside the active ensemble, and no skill can create an entry or bypass permanent safety.
- Sample due outcomes fairly from fresh cached route state without extra RPC traffic, retain exact
  unavailable-route reasons, and add fee/impact-aware 0.5–2× sizing trials plus conservative
  earlier-review proof without fabricating fills or returns.
- Show Contender, best-proved Champion, influence and shared-forward progress independently for all
  four Challenger skills, plus a bounded, restart-safe Champion journey of honest promotions,
  defences and inconclusive battles. Existing Champions are preserved without fabricated history.
- Close a Challenger battle as inconclusive when prolonged route unavailability prevents the 70%
  coverage gate from recovering, retain the saved Champion, and store its journey in a rollback-
  readable sidecar rather than extending the strict skill-state payload.
- Add Baseline v1.2 with coverage-aware, multi-category market-integrity conclusions; preserve the
  exact v1.1 path for already-locked legacy seasons and start a new learning/configuration cohort.
- Add deterministic realized-bankroll sizing receipts: only mature clean evidence can size above
  the personality reference, within per-position/total exposure, cash, reservation and impact caps.
- Keep an active Sizing recommendation at the Baseline amount when its exact larger multiplier no
  longer fits every hard cap, and validate its immutable receipt again at submission and fill.
- Route each newly resolved outcome to its exact retraining cohort, exclude still-pending horizons
  from availability-health denominators, carry a promoted active champion forward safely, and make
  dependent skills re-prove beside that new version.
- Remove downstream authority when a new upstream skill joins, preserve its Champion and journey,
  and require fresh proof for the exact new ensemble before it can influence again.
- Protect in-flight tournament artifacts during bounded retention and restore only the exact saved
  active dependency chain after restart; incomplete or inconsistent state fails back to Baseline.
- Revalidate the exact entry thesis at fill time without ever increasing a pending order, and
  require persistent time-separated manipulation evidence before an adaptive exit.
- Replace separate profile controls with one responsive next-season editor for currency, exact
  virtual bankroll, personality, drawdown policy and safe or bounded immediate transition.
- Persist the complete target through restart and apply an unstarted edit atomically without
  archiving an empty season or altering retained learning.
- Version season-boundary accounting as complete, confirmed write-off, provider-unknown, empty or
  legacy; require two distinct, fresh position-specific route probes before recording a zero-value
  write-off, then count that terminal disposition as a loss without inventing a sell fill.
- Compare Results only within the same currency, starting bankroll, exact profile and terminal
  accounting policy, while keeping mixed, manual, empty and legacy history visible without
  unsupported aggregate claims.
- Add a Helius Economy preset that uses paced keyed HTTP for safety lookups and the configured
  default/public WebSocket for the high-volume stream, with explicit route-source telemetry.
- Keep long position evidence and values readable on narrow screens without hiding paper P/L or
  changing execution, strategy, Challenger, or AI Coach behavior.
- Expand the optional AI Coach into four bounded Entry, Manipulation, Sizing and Exit research
  lanes, selected only from deterministic allowlists while market work is quiet.
- Persist exact post-proposal Coach evidence and per-context lifetime outcome clocks so restart,
  pruning and rolling history cannot replay proof or reset a study; close unsupported work as
  rejected or inconclusive after bounded evidence or time.
- Keep the Coach research-only and independently pausable. A supported idea needs explicit user
  permission, an existing matching Challenger Champion and a fresh common-forward tournament;
  it can never trade, create the first Champion or replace one directly.
- Revalidate every contributed Coach policy against the deterministic allowlist at the Challenger
  boundary so malformed or incompatible persisted research fails closed before a tournament.
- Show Coach lane activity, exact proof milestones, an honest research notebook and the guarded
  road to contribution in the Learning tab, with responsive layouts and durable milestone alerts.
- Replace the native season-comparison select with an accessible responsive picker, distinguish
  otherwise identical bankroll/profile rows by strategy generation, accounting boundary, finish
  type and season range, and avoid repeating the current exact group as a second choice.

## 1.8.1 - 2026-08-30

- Freeze the current personality's canonical profile when an automatic rollover follows a legacy
  season, while preserving the historical season's honest legacy/unknown provenance.
- Compare season performance only within the same currency and exact risk profile; mixed or
  legacy history remains visible without producing unsupported best-season or improvement claims.

## 1.8.0 - 2026-08-30

- Freeze each paper season to one immutable, versioned risk profile and use a restart-safe
  exits-only transition for personality or drawdown changes.
- Add backend-derived Safer, Balanced and Aggressive setup/Arena controls plus exact-profile
  Results filtering, legacy-safe history and auditable terminal reasons.
- Add typed Default, Custom and Disabled portfolio-drawdown policies; Off preserves every other
  permanent safety gate and rolls only after genuine, healthy-evidence bankroll exhaustion.
- Keep Challenger learning separated by personality rather than drawdown experiment, while
  persisting exact season/profile provenance and excluding non-actionable entries from influence
  proof.
- Add explicit Finish Safely and End Season Now profile transitions. The bounded manual path uses
  real paper exits only, archives untradeable inventory without fabricated fills, and excludes
  user-forced or unresolved endings from like-for-like Results claims.

## 1.7.6 - 2026-08-30

- Add a compact Replay summary for the currently visible receipts, including buy/sell mix,
  combined simulated fees, average recorded impact, and median paper-fill latency.
- Make receipt cash direction explicit with signed net flow, show gross value plus separate protocol
  and simulated network fees, and include the local calendar date beside every fill time.
- State that Replay is current-season and transparently bound its live receipt list to the newest 30
  while Results continues to summarize the complete current season.
- Replace hidden narrow-screen receipt columns with accessible two-column cards so fees, impact,
  latency, cash flow, token, side, and time remain available on phones and tablets.

## 1.7.5 - 2026-08-30

- Reorganize Learning into Overview, Baseline, Challenger, AI Coach, Shadow Reviews, and Safety
  sub-tabs so only the selected player's information is visible at one time.
- Start every device on the compact Overview, keep Challenger proof and evidence collapsed by
  default, and remember the selected sub-tab and opened details locally on that device.
- Preserve learning milestone attention until the Overview that contains it is actually visited,
  with keyboard-accessible tabs and a horizontally scrollable narrow-screen layout.
- Migrate the previous Learning layout safely without changing trading, learning, Coach, season,
  provider, or stored evidence behavior.

## 1.7.4 - 2026-08-30

- Recompose Learning into clear Fast Baseline, Statistical Challenger, and Local AI Lab sections,
  with per-device collapse preferences and compact always-visible player states.
- Report the Challenger, AI Coach, and Shadow decision-review proof gates directly from the
  backend so evaluation timing can never be mistaken for qualification or activation.
- Add stable, acknowledged learning milestones and a subtle Learning-tab indicator for meaningful
  proof, activation, suspension, and Coach experiment changes without replaying historical alerts.
- Keep Qualified Coach and Live Critic explicitly unavailable: Coach Shadow progress is visible,
  while Live Critic makes no readiness claim before that future feature exists.

## 1.7.3 - 2026-08-30

- Clarify that detailed trade results belong to the current season and show realized net P/L,
  simulated fees, win/loss context and saved exit-audit coverage without changing execution.
- Keep exit evidence and per-trade fees accessible on narrow mobile screens, explain when open
  positions appear, and disclose when a bounded Results list is showing only part of a season.
- Add the best completed season to the existing season read while preserving every scorecard.
- Bound the all-season SVG to representative extrema-aware trend points, preserve missing-data
  breaks and exact endpoints, and keep every exact season value available in the table below.

## 1.7.2 - 2026-08-30

- Start the five-minute source-integrity horizon only after a healthy WebSocket recovery is
  confirmed, so a long outage can never age the safeguard while no evidence is arriving.
- Fail closed for challenger and AI Coach learning after an exceptional event-worker batch
  failure by marking every represented mint incomplete without replaying possible broker effects.
- Escalate an unidentified failed event or bounded tracking saturation to a source-wide clean
  window, while clean unrelated tokens remain eligible after identified token-local failures.
- Start the corrected `stream-integrity-v4` forward cohort while retaining all previous evidence
  and models for audit.

## 1.7.1 - 2026-08-30

- Require a complete fresh five-minute integrity window after process startup, WebSocket
  reconnects, fallback activation and explicit market-source changes before the challenger or AI
  Coach may accept a new lesson.
- Track shed or expired candidate evidence per mint so an incomplete token is excluded without
  unnecessarily pausing clean learning for every unrelated token.
- Fail closed with a source-wide continuity reset if missing evidence has no mint or the bounded
  per-mint tracker reaches its safety limit.
- Start the corrected `stream-integrity-v3` forward cohort while retaining every earlier
  observation and model for audit without mixing them into the corrected learner.

## 1.7.0 - 2026-08-30

- Add point-in-time market-integrity evidence from the existing Solana event stream: one-trade
  wallet share, rapid wallet round trips, round-trip volume, gross-versus-net flow, side
  alternation, clustered sizing, slot concentration, price-direction consistency and bundled
  signature activity.
- Keep these measures observational: they do not label a token as a scam and do not change the
  transparent baseline, a safety gate, position size or exit policy.
- Start a new forward-only learner cohort and `learner-v4` model family so older lessons remain
  auditable without being zero-filled or retroactively reinterpreted under the new feature schema.
- After a provider burst sheds low-priority candidate ticks, wait for a complete clean five-minute
  stream window before starting a new challenger or local-AI assessment; the baseline and all
  protected position, pending-order and saved-outcome processing continue unchanged.
- Let the bounded AI Coach screen the new deterministic measures only as shadow entry-veto
  experiments; every proposal still needs later fee-inclusive outcomes, coverage and independent
  seasons before it can qualify.
- Show the frozen integrity evidence and coverage in decision explanations, including explicit
  unknown states when wallet, amount, slot, price or signature data is incomplete.

## 1.6.7 - 2026-08-29

- Preserve verified automatic-season countdown time through brief provider, queue and processing
  interruptions instead of restarting the full delay after a transient data-health wobble.
- Pause rollover while evidence is unhealthy, invalidate the observation window only after a
  sustained five-minute interruption, and resume with an explicit verified-time status.
- Reset the countdown when a holding genuinely revives, an exit fills, an order is pending, the
  risk guard clears or the engine stops; a due rollover still waits for queued evidence safely.
- Persist pause and continuity checkpoints across restarts and upgrade preparation so offline or
  paused time cannot be mistaken for verified dormant-market observation.

## 1.6.6 - 2026-08-29

- Add a two-step **Prepare for upgrade** workflow under Settings that quiesces paper actions at an
  atomic boundary, cancels only unfilled orders, pauses optional Coach/model work, waits for a
  bounded storage chunk, and verifies the ledger before declaring the stack ready.
- Preserve open positions, bankroll configuration, engine preference, automatic-season countdown,
  seasons, learning, provider settings and downloaded models; after a container replacement the
  durable operation reconciles and resumes only the engine state that existed before preparation.
- Serialize all web mutations against the preparation boundary, keep repeat preparation requests
  idempotent, provide a safe cancel-and-resume path, and restore normal operation if any readiness
  check fails.
- Show global progress, explicit Docker Compose commands, preserved-state details and a bounded
  expected-restart status in the responsive UI without mounting or exposing the Docker socket.
- Let large storage cleanup stop between committed chunks and allow Compose up to 45 seconds for a
  direct graceful shutdown, while normal clean exits still complete immediately.

## 1.6.5 - 2026-08-29

- Batch exact mint-safety and PumpSwap pool-account checks so one quota-governed Solana request
  can verify many independent candidates without weakening any entry gate.
- Prioritize near-actionable candidates while reserving bounded capacity for aging candidates,
  preventing busy-market churn from indefinitely starving verification.
- Keep held and pending route checks on the critical path, isolate partial, stale, malformed and
  mismatched batch results per token, pin exact PumpSwap quotes until the pool changes, and discard
  exact or optional metadata responses that cross a market-source switch.
- Run optional DEX metadata concurrently only after exact checks, so a slow metadata endpoint can
  no longer serialize or delay safety verification. Trading thresholds and retained learning are
  unchanged.

## 1.6.4 - 2026-08-29

- Add Journey and Real-time equity views to Arena and Replay so long unchanged periods no longer
  hide meaningful season moves, while stored timestamps and audit evidence remain untouched.
- Render System Status in a viewport-level, keyboard-contained dialog with mobile safe-area,
  long-message, focus-return, and narrow-screen handling.
- Make the guarded automatic-season delay configurable from 1 to 24 hours, defaulting to 24,
  persisted across restarts, locked while a countdown is enabled, and serialized when concurrent
  API clients try to enable different delays.
- Add durable, single-flight season operation progress for reset, bankroll creation, and engine
  start; duplicate controls are blocked, reset returns promptly, and interrupted operations
  reconcile against the committed ledger without erasing seasons or learning.
- Give the season win-rate chart a dedicated bottom label gutter so signed return percentages stay
  fully visible on desktop and narrow screens.

## 1.6.3 - 2026-08-28

- Keep every season and complete scorecard available while showing the newest 20 rows first, with
  compact controls to reveal another 20 or the full retained history.
- Add Latest 10, Latest 25, and All chart ranges once history grows; recent ranges keep readable
  bars and open on the current season, while All switches to a bounded trend that scales beyond
  100 seasons without widening the page.
- Preserve honest gaps for seasons without closed outcomes, sample only axis labels rather than
  data, distinguish the current season, and remove the chart's unintended vertical scrollbar.
- Add 105-season, missing-outcome, sorting, full-history, accessibility, and responsive regression
  coverage without changing trading, learning, Coach, season, or storage behavior.

## 1.6.2 - 2026-08-28

- Keep the Learning page's live state, outcome totals, and active Coach experiment visible while
  collapsing detailed AI assessments, validation diagnostics, lessons, and permanent boundaries
  until requested.
- Add accessible expand/collapse controls and regression coverage so the information-dense Learning
  page stays tidy on desktop and mobile without hiding whether learning or coaching is active.

## 1.6.1 - 2026-08-28

- Rename the AI Decision Lab roadmap stages to Shadow, Qualified Coach, and Live Critic so the UI
  matches the intended evidence-led progression.
- Keep Qualified Coach and Live Critic visibly marked as future stages, disabled and explained by
  accessible hover/focus help; only Off and Shadow are selectable in this release.
- Relabel legacy guarded qualification counts as Shadow evidence and clarify that observation alone
  never grants trading influence.

## 1.6.0 - 2026-08-28

- Add an asynchronous AI Coach Shadow that studies completed, fee-inclusive learning outcomes
  without entering the market-processing, decision, position-management, or dashboard fast paths.
- Allow the local model to select only from deterministic, allowlisted entry-veto and earlier-review
  experiments; strict structured output cannot create a rule, action, size, or safety exception.
- Separate historical discovery from a durable forward cutoff so old outcomes may screen or reject
  an idea but can never qualify it; forward support requires at least 60 usable outcomes, 70%
  availability, two seasons, and a positive conservative uplift floor.
- Keep low-coverage experiments inconclusive and reject unsupported ideas after a larger forward
  sample, while isolating all evidence by risk mode and decision-relevant configuration.
- Defer optional coach inference during open-position management, pending orders, event backlog,
  processing lag, in-flight batches, or other Ollama work, with bounded retry and retained evidence
  across restarts and upgrades.
- Add an AI Coach Room to Learning that clearly shows zero influence, the active bounded experiment,
  historical screen, new forward evidence, outcome coverage, independent seasons, and guardrails.
- Persist bounded coach reviews and hypotheses under a schema migration without changing existing
  season history, learning evidence, provider settings, or the paper-only boundary.

## 1.5.0 - 2026-08-28

- Added one quota-governed `getMultipleAccounts` watchdog for all held positions so an exact
  program-owned curve or pool can refresh an executable paper mark when the trade stream is quiet.
- Keep RPC reserve freshness separate from trade freshness: watchdog observations cannot create a
  trade, qualify an entry, inflate market activity, or enter learning outcomes.
- Validate Pump bonding-curve discriminators and owners, and PumpSwap pool mints, quote routes,
  token-account owners, authorities and balances before any refreshed reserve is accepted.
- Pace free providers from their configured monthly routine allowance with an eight-second floor,
  allow explicitly capped paid plans to run faster, batch all holdings, and make no watchdog calls
  without open positions.
- Preserve a critical pending-exit lane while keeping provider cooldown endpoint-specific, so a
  keyed RPC `429` can use the public fallback without disabling it or starting a retry storm.
- Persist exact position route metadata for restart recovery; missing, partial, malformed, old-slot
  or unavailable RPC evidence remains stale and can never manufacture a fill or a portfolio gain.
- Isolate each holding's slot watermark and split long-lived portfolios at Solana's 100-account
  ceiling, prioritizing pending exits so one anomalous route cannot stall every other position.
- Cap every executable paper sell and mark by the exact observed Pump/PumpSwap quote liquidity;
  virtual pricing reserves can no longer imply SOL that the real curve or vault does not hold.
- Preserve an exit recommendation when liquidity is insufficient without repeatedly creating
  doomed pending orders; the next verified executable reserve state retries the policy normally.
- Discard a live watchdog response that was already in flight when the user switched to the fully
  reset demo source, preventing evidence from crossing source boundaries.
- Require a genuinely newer RPC context slot before renewing reserve freshness, so a cached or
  stalled provider response cannot keep an old executable mark looking current indefinitely.

## 1.4.4 - 2026-08-28

- Separate total usable learning outcomes from the minimum-training gate so exceeding the first
  80 samples can no longer look like proof that a challenger qualified.
- Show the bounded 10-outcome progress cycle toward the next challenger after the first model
  exists, including accessible progress semantics and singular/plural status copy.
- Expose the challenger retraining interval in the snapshot instead of duplicating a backend
  learning constant in the browser.

## 1.4.3 - 2026-08-28

- Reserve a bounded dashboard lane for recent ENTER/WATCH checkpoints so a high-volume abstain
  burst cannot push every useful signal out of the Decisions tab before the browser refreshes.
- Reconcile each reserved positive checkpoint with that mint's latest recorded state, preventing a
  superseded WATCH from appearing beside a newer PASS or ABSTAIN.
- Preserve the measured market-freshness field in compact decision payloads so the browser can
  validate current signals instead of rejecting every real checkpoint as missing freshness.
- Explain an empty Best signals group using the live Passed count, and clear decision-view memory
  at manual season/data-source resets so checkpoints never bleed between seasons.

## 1.4.2 - 2026-08-27

- Keep manual paper-season stop, pending-order cancellation, and atomic archive/reset persistence
  off the HTTP event loop so storage contention cannot make the app server appear unavailable.
- Give the explicitly confirmed reset action a dedicated 60-second client window and visible
  in-progress state, avoiding a false failure while a safe archive finishes.
- Added a maintenance-writer contention regression proving health and the event loop remain
  responsive while reset waits, with the season reset completing once storage becomes available.

## 1.4.1 - 2026-08-27

- Defer a due automatic rollover while any queued or in-flight market batch could contain a
  last-moment holding revival; the earned countdown remains intact and retries when processing is
  idle.
- Save the automation preference and cleared countdown in one database transaction, updating
  runtime state only after it succeeds so a storage fault cannot leave the UI and durable policy
  disagreeing; the write also runs off the HTTP event loop during storage contention.
- Clear previous-season route retry backoff after a successful rollover so any token rediscovered
  with fresh evidence in the next season receives a fresh route assessment.
- Keep HTTP liveness bounded during abnormal SQLite or filesystem waits by probing through the
  low-timeout reader off the event loop; dashboard work and maintenance lock contention fail fast.
- Added failure-injection, queued/in-flight evidence, and database-contention regression coverage
  for these boundaries.

## 1.4.0 - 2026-08-27

- Added an opt-in **Auto new season** control to the Arena's Risk card for genuinely unattended
  multi-week paper experiments; it remains off on new and upgraded installations.
- Require a continuous 24-hour drawdown pause, no pending orders, only dormant holdings, current
  market data, low queue pressure, and bounded processing lag before a rollover can occur. A
  revived holding, stopped engine, or unhealthy feed cancels the countdown.
- Archive the completed scorecard and create the next numbered season in one SQLite transaction,
  restoring the exact same starting paper bankroll and quote currency while retaining market,
  learning, AI-audit, provider-quota, and incident history.
- Serialize the UI toggle with the heartbeat worker so disabling automation cannot race a due
  rollover, and persist countdown/last-rollover state for clear status and crash recovery.
- Added fault-injection, policy-gate, persistence, API, accessibility, and responsive UI regression
  coverage for automatic seasons.

## 1.3.0 - 2026-08-27

- Added a dedicated Seasons view beside the existing default trade rankings, with comparable
  win-rate, net-return, drawdown, fee, bankroll and duration scorecards.
- Added a compact win-rate progression chart and an evidence-bounded comparison between the two
  latest completed seasons; a single run is presented as a baseline rather than a trend.
- Persist completed season summaries atomically before a portfolio reset. Learning and retained
  market evidence continue as before, while a new bankroll receives the next season number.
- Kept cross-currency comparisons percentage-based so SOL and USDC seasons are never added into a
  misleading money total.
- Added reset-safety, season numbering, API and responsive Results-view regression coverage.

## 1.2.17 - 2026-08-27

- Prevented a delayed initial Results request from rendering the false `No paper results yet`
  state while saved trades still existed.
- Retained the last successful Results table during background refresh and sort retries, with a
  compact honest progress message until the requested order arrives.
- Added regression coverage for initial request failure and last-good-table retention.

## 1.2.16 - 2026-08-27

- Fixed header compression after the global strategy-pause indicator was introduced: the brand
  remains intact, wide layouts use available space, and tablet navigation wraps deliberately.
- Kept the risk state visible while lower-priority connection copy yields first on narrower
  screens, avoiding clipped or crowded controls.

## 1.2.15 - 2026-08-27

- Added a compact global `Risk paused` strategy badge so an intentional drawdown halt remains
  visible from Results, Replay, Decisions, Learning and Settings without being reported as a
  service incident.
- Added regression coverage proving a pending entry cannot cross the drawdown boundary while
  existing positions retain unrestricted exit management.

## 1.2.14 - 2026-08-27

- Replaced unavailable `?` token symbols with a stable shortened mint throughout Decision feed,
  the full journal, explanations, Results, positions, fills and local-AI audits.
- Kept the complete address available through hover, copy controls and research links, including
  accessible labels, so an identity still being enriched looks deliberate rather than broken.
- Added regression coverage for unknown-token decisions across the compact feed and journal.

## 1.2.13 - 2026-08-27

- Added recovery grace periods so brief Solana reconnects and self-healed candidate bursts stay
  auditable in resolved history without flashing a misleading current outage.
- Coalesced repeated recovered episodes into bounded history records while sustained stream or
  processing failures still become visible current incidents and resolve after verified recovery.
- Decoupled Results refreshes from high-frequency dashboard updates, kept one request in flight,
  retained the last good table, and quietly retried one transient failure before raising an issue.

## 1.2.12 - 2026-08-27

- Made Results refresh safely from live snapshots without blocking the market loop: concurrent
  tabs now share a short-lived history scan based on an immutable copy of open positions.
- Added bounded WebSocket reconnection after app, proxy, or network interruptions while retaining
  the slower HTTP polling fallback, so an open browser returns to efficient live updates itself.
- Added regression coverage for concurrent Results readers and browser reconnection timing.

## 1.2.11 - 2026-08-27

- Kept Results-board history parsing and ranking off the HTTP event loop so a mature multi-month
  season cannot delay health checks, dashboard refreshes, or other connected browser tabs.
- Live-load verified the shared snapshot cache under 24 simultaneous readers while market-event
  priority processing continued; held positions, pending orders, and saved outcomes remain
  protected during exceptional candidate bursts.

## 1.2.10 - 2026-08-27

- Isolated learner fitting, activation, and hold-timing validation to the exact risk mode and
  decision-relevant configuration that produced each point-in-time lesson.
- Added forward validation of the actual actionable-entry veto policy, including minimum policy
  samples/vetoes and a positive conservative fee-inclusive uplift bound before activation.
- Saved baseline actionability during Shadow learning and added an out-of-distribution fallback,
  so unfamiliar evidence leaves the transparent baseline in control instead of extrapolating.
- Automatically returns an Active learner to Shadow after a risk or provider-policy change while
  preserving all observations and immutable older model audits.

## 1.2.9 - 2026-08-27

- Replaced the local critic's free-form explanation field with schema-constrained verdicts,
  supported risk flags and exact saved-evidence references; concise UI summaries are now derived
  deterministically from those bounded values.
- Reduced CPU inference work with rounded compact evidence, a 1K context, a 96-token ceiling and
  one unresolved five-minute assessment per actionable token instead of correlated repeat calls.
- Added an app-side single-inference gate: Shadow work cannot create a hidden Ollama queue, while
  interactive explanations immediately use the complete deterministic fallback if AI is busy.
- Applied every structured-call timeout to lock waiting and generation together, so a busy Shadow
  critic cannot make a Guarded check exceed its measured end-to-end latency budget.
- Bounded and freshness-checked the app-side Shadow queue, and discard obsolete queued work when
  AI is turned off or its model changes instead of evaluating stale market bursts.
- Bounded llama.cpp's independent-prompt cache to 512 MiB by default instead of allowing it to
  grow toward 8 GiB, while preserving the selected model in memory for responsive reuse.
- Reworded optional AI failures as safely ignored timeouts/deferred work and exposed whether the
  selected CPU/GPU runtime is ready or actively working.

## 1.2.8 - 2026-08-27

- Gave every installed local model a stable, separated action area so Selected, Select and Remove
  controls no longer collide or shift between rows.
- Kept Data Health and Storage Budget visible while making Local AI Models and Data Providers
  compact, accessible disclosures with useful selected-model and connection summaries.
- Automatically opens Local AI Models for first-time setup, active downloads and runtime problems,
  so tidier settings never hide progress or an issue that needs attention.

## 1.2.7 - 2026-08-27

- Made the shared dashboard snapshot compact and short-lived cached, while keeping complete saved
  decision evidence available on demand.
- Prevented multiple open browser tabs from multiplying expensive dashboard reads or waiting behind
  a long market/AI operation; stale fallback views are explicitly timestamped.
- Reduced live refresh churn, slowed hidden-tab polling, and distinguished a delayed dashboard from
  an unavailable trading engine by checking the lightweight health path.
- Kept dashboard reads responsive while multi-gigabyte storage maintenance runs, and removed the
  unnecessary cleanup pass that previously competed with the first page load after every restart.
- Removed repeated full scans of pending learning outcomes from the market hot path, and made burst
  recovery skip only expired candidate ticks while preserving holdings, orders and saved outcomes.
- Adapted candidate re-scoring frequency under exceptional queue pressure so the engine favors
  current actionable evidence over an increasingly stale backlog.
- Kept health checks and browser requests schedulable while a provider delivers a dense run of
  already-buffered WebSocket messages.
- Added compressed API responses and returned complete evidence with on-demand explanations.

## 1.2.6 - 2026-08-27

- Removed minimum-width navigation overflow and improved selected-control accessibility.
- Kept only the newest checkpoint for each token in the Arena feed.
- Added responsive provider-save feedback and friendlier Data Health values.

## 1.2.5 - 2026-08-27

- Made storage-policy saves persist and respond immediately instead of holding the browser open
  while multi-gigabyte pruning and budget enforcement run.
- Moved requested cleanup onto the recoverable maintenance worker, with a follow-up pass guaranteed
  when a newer policy arrives during active maintenance.
- Added clear Saving/Saved feedback and honest timeout wording so an interactive write never looks
  unresponsive or claims an automatic retry that does not occur.

## 1.2.4 - 2026-08-27

- Made on-demand local-AI explanations start directly with the saved action and cite two or three
  decisive values in one short, complete plain-text answer.
- Removed generated disclaimers, Markdown, meta-commentary, and incomplete trailing sentences;
  invalid model prose now falls back to the concise deterministic explanation.
- Kept the single unobtrusive paper-education notice at the bottom of the explanation drawer.

## 1.2.3 - 2026-08-27

- Isolated dashboard and decision reads from the storage-maintenance writer with a dedicated
  SQLite WAL reader, so bounded cleanup cannot stall the trading-state lock.
- Kept UI portfolio snapshots atomic and read-only while equity-peak persistence remains on the
  broker's trading and heartbeat paths.
- Added contention regressions proving database reads and complete authenticated-style snapshots
  remain available while the maintenance writer owns its connection lock.

## 1.2.2 - 2026-08-27

- Kept read-only mint-safety verification available through the configured public Solana RPC
  whenever a keyed RPC is rate-limited or unavailable, without weakening the fail-closed checks.
- Made dormant holdings compact by default and stated explicitly that they remain monitored while
  no longer consuming active trading slots.

## 1.2.1 - 2026-08-27

- Kept unexpected or malformed Ollama responses behind the optional-provider boundary and
  automatically returned stale Guarded configurations to non-influential Shadow mode.
- Added bounded retry/backoff with honest streamed errors for transient model-registry failures.
- Corrected nominal Docker RAM-tier guidance and added confirmed Web UI removal for unused models;
  deleting the selected model safely turns the AI critic off.
- Disabled default model thinking, bounded context/output, and compacted saved evidence so the
  CPU-first 2B default can provide explanations without starving the paper engine.

## 1.2.0 - 2026-08-27

- Bundled a private, persistent, CPU-first Ollama companion service in both source and image-only
  Compose stacks; local AI no longer requires a separate host installation.
- Added optional NVIDIA and AMD ROCm overlays while keeping the ordinary stack as a safe CPU
  fallback that never makes paper trading depend on GPU availability.
- Added honest AI runtime reachability, pinned Ollama version, configured/actual compute, and
  background model-refresh status to the web UI.
- Kept model downloads serialized, RAM-aware, progress-visible, local-only, cloud-disabled, and
  stored in a separate Docker volume outside the trading database budget.

## 1.1.5 - 2026-08-27

- Migrated legacy equity-peak watermarks onto the executable-route valuation basis using only
  trustworthy recorded cash and current executable equity.
- Prevented historical indicative token marks from falsely holding the paper engine at its
  drawdown limit after upgrading, while preserving genuine cash-peak risk protection.
- Released active slot and exposure capacity when a holding becomes dormant, while retaining it
  for revival monitoring and counting it again whenever a fresh market returns.

## 1.1.4 - 2026-08-27

- Verified migrated PumpSwap exit routes from program-owned on-chain Pool accounts before treating
  reserve marks or paper exits as executable.
- Separated active, exit-blocked, and dormant positions; executable equity now excludes indicative
  or stale values while preserving last-known context and revival monitoring.
- Corrected PumpSwap fee interpretation so buyback and cashback redistribution are not charged a
  second time against simulated sell proceeds.
- Prioritized held-position and saved-outcome events with lossless backpressure while processing
  high-volume candidate ticks ephemerally instead of growing raw history without bound.
- Increased bounded legacy cleanup throughput, exposed event-pipeline degradation honestly, and
  added client request timeouts so one slow snapshot cannot permanently stop UI polling.

## 1.1.3 - 2026-08-27

- Made storage/enrichment and risk-heartbeat workers recover after unexpected runtime failures.
- Added persistent worker incidents and core background-loop liveness to health responses.
- Kept fill accounting and portfolio snapshots on one atomic UI boundary for consistent P/L views.

## 1.1.2 - 2026-08-27

- Added compact mint-copy and GMGN research actions to positions, decision feeds, and results.
- Added the full token research handoff to saved decision explanations as well as expanded details.
- Kept external research links isolated from the paper engine; opening GMGN never places a trade.

## 1.1.1 - 2026-08-27

- Fixed a live market/UI race that could mutate a rolling trade window during snapshot assembly.
- Kept paused streams bounded to positions and unresolved learning evidence instead of future entries.
- Avoided rebuilding full candidate feature snapshots between decision-cooldown checkpoints.
- Verified the active engine through sustained public-stream load and scheduled maintenance with no
  queue drops, incidents, restarts, or snapshot failures.

## 1.1.0 - 2026-08-27

- Added the opt-in local AI Decision Lab with Off, Shadow, and qualification-locked Guarded modes.
- Added curated local-model downloads and resource guidance in Settings.
- Added adaptive hold/exit review, forward-only learning safeguards, and persistent audit evidence.
- Added the Results leaderboard, richer decision explanations, and a review-friendly decision UI.
- Added persistent incident status, bounded event ingestion, storage budgets, and long-run rollups.
- Added guided RPC key setup, quota pacing, stronger secret redaction, and provider edge handling.
- Added rate-limit-aware Solana reconnects and a visible public-stream fallback for keyed RPC 429s.
- Isolated recurring SQLite work from HTTP, with responsive bounded maintenance on large histories.
- Added the running release badge and cross-project version-alignment tests.

## 1.0.0

- Initial self-hosted, paper-only Solana trading simulator.
