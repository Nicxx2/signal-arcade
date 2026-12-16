# Paper execution semantics

## Lifecycle

A fresh database has no virtual cash and the paper engine is stopped. The user first creates a
SOL or USDC bankroll, chooses Safer, Balanced or Aggressive and may leave the advanced portfolio
drawdown halt at its personality default, set a custom 1–99% value, or disable that halt. The
resulting profile remains editable only until the first season genuinely starts. The user then
explicitly starts the engine. Stopping is non-destructive: pending
orders are cancelled, no decision or fill can be created, and cash, fills, and token quantities
remain in SQLite. The market feed continues updating retained token state and sell-side position
marks. Resume clears decision cooldowns, reassesses every holding against the freshest non-stale
state and restores exit risk management.

One season always has one immutable target: account currency, exact starting bankroll, personality
and drawdown policy. Before activity, the complete target can be replaced atomically without
creating an empty archived scorecard. After lock, changing any part starts a durable exits-only
transition rather than mutating the running experiment. New
entries stop, unfilled buys cancel, and active/dormant positions plus pending sells remain attached
to the exact policy context that opened them. The old season archives only when it is legitimately
settleable; its successor receives the exact requested currency and bankroll. A normal automatic
rollover inherits the exact target unless the user explicitly requested a different one. The
durable operation fingerprints the full target, so a retry is idempotent and a conflicting
mid-transition edit is rejected rather than partially applied.

The confirmation offers two explicit boundaries. **Finish safely** keeps the original exit policy
in control and gives dormant inventory the configured recovery window. **End season now** gives
fresh executable holdings a bounded 90-second opportunity to produce ordinary latency-, fee- and
impact-aware paper sell receipts. It never turns a last-known mark into a sale. After the recovery
or settlement window, a zero-value write-off requires healthy global data plus two fresh,
position-specific route-unavailable observations. A provider gap, restart without fresh proof, or
still-executable holding remains `incomplete_unknown` and defers a safe/automatic boundary; the
explicit end-now path instead honours its deadline, archives that unknown record and excludes the
manual season from comparison claims. Each
retired holding keeps token units, book cost, last-known indication, evidence time and blockers.
`End season now` stays visible but is excluded from best-season and performance comparisons; a
user-requested exit is also excluded from exit-policy proof. The archive, terminal records and
clean successor season commit atomically, and the durable deadline and exact target survive
restart.

## Fill timing

An ENTER decision creates a pending order with `fill_after = decision_time + entry_latency`.
Once that clock time passes, the order uses the newest observed reserves only while they are still
fresh and structurally executable. A later event updates that state, but an unrelated future trade
is not required: a real transaction can execute against unchanged on-chain reserves even when no
other trader acts. Exit orders use their own latency. If no fresh executable state exists within
90 seconds after eligibility, the order fails instead of inventing a fill.

The bounded runtime queue may prioritize a held position over ordinary candidate traffic, but a
per-mint slot/arrival cursor keeps that scheduling choice from reversing market chronology. A
lower-slot event, a reordered event inside the same slot, or a same-route clock regression cannot
change features, marks, orders, fills, learning checkpoints or AI outcomes. Once a PumpSwap route
is verified, a late bonding-curve trade cannot replace its reserves. Broker and database invariants
independently reject a fill before its order, configured latency or paper position; explicit
zero-latency configurations may still produce a legitimate same-timestamp fill.

The held-position watchdog timestamps an RPC account observation only after its response returns
and while holding the same causal boundary used by event processing. A successfully decoded Pump
or PumpSwap snapshot advances that mint's slot/sequence fence; partial, wrong-owner or wrong-route
responses advance nothing. Restart recovery replays live evidence by authoritative Solana slot,
while host-clock correction cannot move an event or reserve clock backwards. Every watchdog
snapshot receives its own `solana-rpc:<slot>:<mint>` observation ID and never inherits an older
stream signature. If any integration still proposes a fill before the retained reserve time, the
broker preserves the pending order and all accounting unchanged, and the database independently
rejects the impossible commit.

Pending buys reserve an open-position slot, exposure, and account-currency cash. This prevents a
burst of qualifying coins from bypassing the selected risk limits before their delayed fills.
Capacity, drawdown, exposure, conversion, and available cash are checked again at fill time in
case the risk mode, SOL/USDC rate, or portfolio changed while the order waited. A current Baseline
buy also reruns the deterministic entry thesis at its exact requested size against the fill-time
snapshot. The broker can cancel a deteriorated order but can never increase it during fill; a
scaled entry additionally requires market integrity to remain clean.

## Price and rounding

The `pump-native-v2` calculator prices supported Pump and PumpSwap observations in
integer base units. Sizing, learning trials, AI outcomes, position marks and execution
use the same [quote contract](PUMP_COMPATIBILITY.md). Strategy scores still use estimates.
Only an executable quote can produce a fill. A selected SOL amount converts to lamports by
decimal truncation. An order reserves its trade budget plus the simulated network and
priority charge. A buy spends the actual debit, leaving any unused budget with the buyer.

- Each leg rounds LP, protocol and creator charges up separately. The historical field
  `protocol_fee_lamports` is the **sum** of those charges. The versioned receipt gives the
  split, including the buyback slice when available. Redistribution incurs no extra charge.
- A sell rounds gross output down. Pricing uses effective reserves. Spendable quote must
  cover gross less retained LP fees. Wallet proceeds subtract all component fees and one
  network charge. A zero or negative net exit cannot produce a mark or a fill.
- A crossing buy records both legs in one fill. Each uses the curve schedule and the
  combined transaction incurs one network charge. The paper engine never synthesises
  a wallet identity, account balance or second market observation.

### Orders and receipts across upgrades

Orders keep their original side, size, reservation, eligibility time and risk checks.
An eligible pending order uses the **execution-time** calculator and current verified inputs.
A pending sell closes the original inventory against its saved book cost. A historical
zero sell request denotes the whole holding. The engine cannot silently sell a different
nonzero quantity. Existing cancellation, expiry and maintenance rules still apply. A
stopped engine cancels pending orders on ordinary startup.

`constant-product-v1` remains the historical recipe and the simulator for non-chain
demo data. It uses aggregate buy rounding. Receipt replay selects the stored model
and fee recipe together and never consults today's settings. Unknown versions or absent
provenance cannot prove a match. Keep a verified pre-upgrade backup. A strict older
reader may reject new evidence recording a completed curve's pool requirement. Restore
the matching pre-upgrade data for rollback instead of editing the journal.

Every receipt records gross quote amount, token units, protocol fee, network fee, price impact,
latency, triggering event, venue, and its assumptions. New receipts also embed the exact reserve
observation time, event ID, signature, slot, source, quote mint, fee rate and integer reserve values
used by the quote, so the execution remains reproducible after bounded raw events are pruned. A sell
receipt also freezes the full exit
assessment, entry mode, realized return, best executable mark, and peak return before the position
is removed. Results can therefore explain a closed trade from immutable evidence instead of a
reconstructed or current-state story. Older receipts remain readable and are labelled as legacy
when that newer context is absent. If an upgrade finds impossible timing in the retained
current-season receipts, the season is preserved but stopped and excluded from rankings,
comparisons and learning until a new season begins. Completed historical season summaries remain
preserved as originally archived because their cleared per-fill receipt stream cannot be
retroactively reconstructed. Fee-free or instant fills are never implied.

## Accounting

Every virtual cash movement is balanced in a double-entry ledger. Buy cost becomes inventory;
network fees become expense. Sell proceeds remove book inventory and record gain or loss. The
portfolio survives restart from SQLite. Each fill and all of its order, ledger, position, and
realized-P/L effects commit atomically, so a process failure cannot leave a half-applied fill. The
actual paper-execution evidence episode begins and completes inside those same transactions. It is
an execution audit, not a replacement for untouched policy counterfactuals: selecting only filled
trades would otherwise bias Challenger qualification. A confirmed terminal write-off records a
conservative loss without inventing a sell fill; provider-unknown dormant inventory remains
unavailable rather than receiving fabricated P/L.
After commit, the Learning read model is notified so the Paper execution lane reflects the fill
without requiring restart. Notification errors cannot roll back or repeat committed accounting;
restart and paper-season boundaries reconcile the display from SQLite.

The UI separates total cash from pending-order reservations, available cash, and freshly marked
sell-side value. A mark older than the configured 90-second position window is shown as last-known
but excluded from headline equity; this prevents hours-old prices from being reported as current
profit. Closed proceeds return to the bankroll, so the next decision always plans from
what is actually available. Baseline v1.5 starts from the personality's cautious reference size.
Only mature clean evidence with economically meaningful participation may target more of the
realized bankroll, and every selected amount is bounded by per-position exposure, remaining total
exposure, reserved/available cash and observed price impact. Current suspicious evidence blocks;
moderate unresolved evidence uses 70% of the reference; incomplete or extremely ambiguous evidence
waits instead of entering. Unrealized marks cannot enlarge a new order, and the policy never tries
to consume unused exposure merely because capacity exists. Older positions and seasons retain
their exact entry-generation behavior.

If the user has explicitly activated a qualified Challenger, its Sizing skill remains subordinate
to that planner. It can choose only a previously proved 0.5×, 1×, 1.5× or 2× counterfactual and can
size above 1× only while the current deterministic integrity assessment is Clean. The resulting
amount applies only when that exact multiplier still fits realized cash, reservations,
per-position and total exposure, fresh route depth and price impact; otherwise a capacity
abstention leaves the deterministic Baseline amount unchanged. Submission and fill then validate
the exact frozen receipt and thesis again. A suspended Sizing version also leaves Baseline sizing
unchanged.

SOL bankrolls use lamports. USDC bankrolls use micro-USDC and conservatively convert each
SOL-denominated paper cost, fee, proceed, and mark with the fresh observed `price_usd / price_sol`
relationship saved on the receipt. If the conversion is absent or older than 120 seconds, new
USDC entries abstain and an existing mark retains its last trustworthy value. Synthetic Demo uses
an explicit fixed assumption of 150 USDC per SOL so it remains deterministic and offline.

## Exits

The selected mode's normal hold time is a review point, not an unconditional sale. At every fresh
executable state, a transparent exit policy recomputes continuation support from buy balance,
momentum, wallet breadth, trading velocity, recent drawdown, concentration, and data confidence.
A position with sufficiently complete, strong evidence may continue until the mode's separate
absolute ceiling. The latest assessment, support score, evidence, entry mode, and executable peak
mark persist with the position and survive restart.

For Baseline v1.5 positions, buy balance, momentum, wallet breadth and velocity earn hold support
only in proportion to economically meaningful volume and wallet participation. A synthetic-looking
wall of dust activity therefore cannot extend a position by itself. Earlier positions retain their
entry-generation behavior.

Stop loss, a recent creator sale, a newly failed mint-safety check, pre-migration route protection,
multi-signal deterioration, trailing profit after a mode-specific gain, and the absolute ceiling
schedule exits without learner discretion. A profit target starts protection rather than imposing
a fixed ceiling: a healthy winner can run, while a retracement from its saved peak locks the exit.
If the evidence set is incomplete or weak at the normal review point, the broker exits instead of
granting an extension.

For positions opened by Baseline v1.2, v1.3, v1.4 or v1.5, manipulation evidence can also request
an exit only after it persists across time-separated checkpoints. One alarming snapshot cannot
sell a position; uncertain evidence neither advances the warning nor pretends recovery, while a
mature clean sample resets it. The counters and timestamps persist across restart. Existing route
safety still decides whether the requested exit can produce a real paper fill.

Stale state or an unconfirmed route never creates a fabricated fill. A position can therefore
remain open past any clock threshold when no trustworthy executable route exists; it is labelled
as waiting, conservatively excluded from current equity after the mark-staleness window, and
retried when fresh route evidence returns. Pump-curve holdings exit before the configured
migration boundary when possible; a completed curve waits until a decoded PumpSwap state confirms
the new route.

Changing risk personality never rewrites a live position. Entry mode and policy provenance stay
with the holding across its normal reassessment, heartbeat/watchdog, stop, trailing, learned
timing, pending-sell and restart paths. The requested profile becomes active only after the clean
season boundary.

A qualified active Challenger Exit skill may recommend an earlier normal review learned from the
same risk cohort's exact executable checkpoints. It cannot postpone the Baseline review, change a
hard stop or structural exit, extend the absolute ceiling, or turn a stale mark into a paper sale.
Each learning observation freezes the exact candidate/champion Exit recommendation before its
future checkpoints, while the broker persists the actual review assessment used on a position. A
later health suspension removes future Exit influence without rewriting completed evidence.

Each mint can be entered once per paper season. This prevents repeated qualification during one
trend from turning evaluation into churn. Resetting the paper portfolio clears that guard and
returns to stopped bankroll setup. Switching between synthetic Demo and Solana Mainnet does the
same so synthetic and real-data paper performance cannot be mixed.

There is deliberately no mid-season cash top-up because it would blur strategy P/L with a new
capital contribution. Open positions continue to be supervised even when available cash is low;
new entries fail closed at the exposure, drawdown, or cash gate. To add more paper runway, start a
new season and choose a fresh bankroll. The season's portfolio journal resets, while live Learning
Lab observations and immutable model versions remain available to the next season.

Disabling portfolio drawdown does not disable stop loss, trailing protection, maximum hold,
position/exposure caps, stale-data, mint, route, execution or accounting safety. It lets the
season continue until the broker can prove that current cash cannot fund any permitted minimum
entry and no active position, pending order or still-recoverable dormant holding can restore that
capacity. Dormant assets keep their existing recovery/grace opportunity and never receive an
invented zero exit. Missing conversion, provider health or executable evidence is unknown—not
bankruptcy—and pauses the test. Only healthy, sustained proof may end such a season as
`bankroll_exhausted`; an ordinary enforced halt ends as `auto_drawdown`.

Results defaults to the current exact comparison: currency, starting bankroll, immutable profile
and terminal-accounting policy. Different amounts, currencies, drawdown variants or personalities
remain separate for every count, chart, trend and summary. Currency-wide and All Seasons views are
chronological mixed-comparison history, not one strategy aggregate. Pre-migration seasons remain
Legacy / Unknown. Empty seasons, manual boundaries and provider-unknown endings remain visible but
cannot support improvement, best-return, profitability or average-win-rate claims. A safe or
automatic season with meaningful activity and independently confirmed write-offs remains an honest
complete paper result—the lost entry cost is part of its outcome and the write-off counts as a
terminal loss, without inventing a sell fill or learning outcome.

The scanner does not wait for current positions to close. Every incoming event first refreshes
the matching open position and applies the adaptive exit and permanent risk rules;
unowned candidates are scored in parallel. Safe/Balanced/Aggressive allow at most 2/4/6 occupied
or reserved slots. When full, otherwise-qualified candidates are recorded as PASS with
`portfolio_capacity_reached`, and can qualify again on a later event after a slot is freed.

V1 intentionally does not sell a valid holding merely because a newer coin has a higher snapshot
score. Scores observed at different times are not guaranteed comparable, and automatic rotation
would add another sell plus buy, price impact, fees, and churn. A future rotation strategy should
only be introduced with out-of-sample evidence that its net uplift exceeds those costs.

## Automatic season resolution in v1.10.4

After the configured grace period has accumulated verified eligible time, an eligible automatic
season gets one additional five-minute terminal-evidence deadline. The deadline belongs to the
season and is persisted: more dormant holdings, repeated requests and restarts cannot each add
another window. An outage does not become evidence, and the existing global-health gate still
blocks rollover. If a holding revives, a pending order appears, Stop is selected, another profile
operation owns the transition, or persistence fails, the engine rechecks those gates before acting.

The watchdog uses fully validated current accounts. Missing accounts, decode failures, timeouts,
unsupported routes, repeated slots and stale probes cannot confirm a worthless token. Two valid
unavailable observations at distinct advancing slots within 180 seconds may confirm a terminal
loss. Returning liquidity or a failed intervening probe breaks that chain. Confirmed losses are
archived as write-offs without fabricated sells; they preserve complete and potentially comparable
season accounting if the season satisfies the other comparison requirements.

If inventory remains unknown when the additional window ends, the eligible season may archive
as `incomplete_unknown` and begin a fresh bankroll. Its uncertainty and unresolved inventory remain
visible, its aggregate result is non-comparable, and existing valid learning receipts survive.
This prevents one unverifiable dormant token from imposing indefinite waiting while preserving the
difference between a proven loss and missing evidence. The deadline cannot bypass active holdings,
pending orders, Stop, unhealthy market data or a failed database transaction.

Rollover captures a finite set of admitted market events. Those events, including critical producers
waiting for capacity, finish before the boundary. Later arrivals park behind it and resume after the
transaction. Completion is based on unfinished admitted events, not the largest sequence number
or a requirement for the entire live stream to go quiet. Dashboard progress overlays cached page
data and shows a warning when its observation is more than fifteen seconds old.

Terminal policy `executable-boundary-v3` keeps these results separate from older comparison groups.
The upgrade preserves historical policy labels and does not retrospectively improve old seasons.

Manual resets and End now boundaries are excluded from performance comparisons even when their
ledger accounting is complete. v1.10.5 normalizes earlier manual-reset eligibility in the read view,
retaining `recorded_comparable` and the original scorecard. Automatic and safe finishes retain their
existing complete/unknown accounting rules; verified terminal losses remain valid losses. The UI
recognizes both v2 and v3 terminal policies but never merges their comparison groups.

## Not modeled completely

MEV ordering, leader geography, RPC propagation gaps, compute-unit variability, account creation
rent, route competition, blockhash expiry, transaction failure, and malicious UI/metadata effects
can make real execution worse. V2 must model and validate these before any live capability exists.

## Reading reconciled results

Results reconciles aggregate paper receipts with cash and inventory. A transfer of
one lamport between creator and protocol fees can leave the aggregate unchanged.
Check the individual receipt's fee replay to verify the split against its recorded
recipe. Missing historical proof stays unavailable. Fees already included in the
net account result must not be subtracted a second time.
