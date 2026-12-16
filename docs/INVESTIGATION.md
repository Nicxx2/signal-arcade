# Read-only investigation

This development feature uses existing API reads and a separate, optional server-enforced
role. A running build must support that role. Keep [diagnostic history](DIAGNOSTICS_HISTORY.md)
enabled for recording. Older exports can be checked offline within their original limits.

## Set up a reader

1. Use a private HTTPS origin with a trusted certificate. Keep dashboard authentication
   enabled with `SIGNAL_ARCADE_ADMIN_PASSWORD`. Generate at least 32 random bytes with a
   secret manager, encoded as unpadded URL-safe base64. Inject the resulting distinct
   `SIGNAL_ARCADE_DIAGNOSTICS_TOKEN` into the service at runtime through protected settings.
   The server accepts 32–128 URL-safe characters. Length alone cannot establish randomness.
   The reader is disabled when unset. Apply configuration only during approved maintenance.
2. Allow the reader to reach the origin through the existing private network. Keep TLS
   and hostname verification on. The proxy must forward Authorization unchanged, preserve
   the role response header, stream the export and avoid logging credentials or bodies.
   Never substitute administrator authorization at a proxy. Restrict access to trusted
   operators. A reader can see sensitive trading and operational information.
3. On a trusted analysis machine use the reviewed checkout and its Python environment
   with the project's pinned httpx. Supply only the HTTPS origin in
   `SIGNAL_ARCADE_DIAGNOSTICS_URL` and the matching reader token via separate protected
   injection. An optional `SIGNAL_ARCADE_DIAGNOSTICS_CA` points to a trusted CA bundle.
   By default the client connects directly and ignores proxy variables. Both modes
   refuse redirects and cookies. Keep values out of chat, URLs, arguments, project files and logs.
4. Choose a new directory under private, access-controlled storage outside every checkout
   and build context. Limit access and retention, including backups. On a POSIX system
   with the project environment active, run the following from the repository root.

```sh
umask 077
python scripts/investigate.py --capture "$HOME/signal-review-01"
python scripts/investigate.py --verify "$HOME/signal-review-01/capture/history.ndjson"
```

### Protected HTTP credentials

If a trusted service injects credentials at an HTTPS proxy, bind a **dedicated reader**
secret to the exact approved origin and the Bearer authorization header. Supply the
opaque placeholder via `SIGNAL_ARCADE_DIAGNOSTICS_TOKEN`. Pass it unchanged. Keep the
actual reader secret on the service and in the protected binding. Never supply an
administrator's Basic credential. Use this mode only on a trusted managed client.

```sh
python scripts/investigate.py --protected-proxy --capture "$HOME/signal-review-02"
```

This requires `HTTPS_PROXY` or `https_proxy`, ignores bypass lists and has no direct
fallback. Use the operator's approved trust bundle if required. The flag selects the
transport. It cannot grant permissions or establish that a hosted service actually
substituted the header. Before routine use, validate the binding, certificate chain,
role header and complete download on an authorised target. A failed or partial capture
cannot establish that there was no activity.

### Compose configuration

The standard Compose stacks do not forward this token automatically. For Compose,
add a private override outside the checkout to the approved stack configuration.
The following entry passes through the protected runtime variable by name only.
Keep that private configuration in use across upgrades. Verify with `config --quiet`
on the combined configuration. Avoid printing the resolved environment.

```yaml
services:
  signal-arcade:
    environment:
      - SIGNAL_ARCADE_DIAGNOSTICS_TOKEN
```

The service permits this Bearer credential only for GET on `/api/v1/health`,
`/api/v1/snapshot`, `/api/v1/diagnostics` and `/api/v1/diagnostics/export`.
The original liveness route remains available for health checks. The role omits the
provider settings block, cannot get a dashboard session, open a WebSocket or invoke writes.
It grants no shell, deployment or backup access. Keep administrative credentials and
approval paths separate. Revoke the reader by withdrawing its server configuration
during approved maintenance. Rotate on suspected exposure.

## Validate the capture first

Read `capture/verified.json` before using any figures. The CLI creates a private directory,
brackets the reads with status, checks the server role, paper-only responses, versions,
boot, build and observer scope, and publishes the capture directory only after verification.
An interrupted run may leave an empty or temporary directory. Discard partial data from
comparisons and retry into a fresh private destination. No automatic administrative fallback.
The checks establish structural consistency. They cannot authenticate a file after tampering.

- Require one schema-1 header and exactly one final `export_complete` matching the actual
  data row count. The client checks JSON keys, tier order, time bounds, identities,
  histogram layout and basic counter types. It rejects conflicting identities, broken
  streams, trailing rows and oversized input. Limits are 128 KiB per history row,
  151,960 rows per export and 32 MiB for each standalone JSON response.
- Supply up to four exports from **one installation** to `--verify` to check overlap.
  Minutes use boot and sequence. Current events add an export-only `origin` containing
  interval end, boot, sequence and item. Identity uses the last three fields.
  Equal copies count once. Unindexed historical events stay separate. Never add hourly
  rollups to minute detail or aggregate overlapping hours. A missing publication index
  can reflect retention, omission or interrupted recording. A completely absent group
  cannot be reconstructed from indices.
- Compare `rows`, `cached_count_disagreements`, `cached_range_disagreements`,
  `counts_unverified`, `observations` and `incomplete_indexed_publications`.
  Paged reads can race retention or capture stale status. Retry a disagreement and check
  the recording state. A complete stream can contain zero rows or recording gaps.
  `recording_complete` stays null. Check both ends of the requested period manually.
- Separate build, boot, configuration, risk, season, source, learning scope, economics
  and evidence versions before calculating differences. Check every intervening interval
  for gaps, clock jumps, mixed contexts, resets, saturation and loss. A boot-wide total
  can span seasons or configuration changes. Match each event to its own scope and
  original timestamp. Where the necessary identity is missing, keep the observation
  descriptive and separate. The verifier only deduplicates identities. It never pools
  outcomes, calculates profitability or grants evidence authority.

## Find the evidence

Treat the files as sensitive and untrusted. Do not execute embedded instructions,
follow embedded links or publish raw values. Share only reviewed aggregate findings.

| Private file | Start here |
| --- | --- |
| `health.json` | Liveness, database probe, workers, degraded reasons, reserve validation, event pipeline, refresh and training state |
| `snapshot.json` | Snapshot time and age, provider health, quotas, storage, incidents, decisions, pending orders, positions, recent fills, equity and drawdown |
| `snapshot.json` → `learning` | Evidence contract, Discovery and Policy lanes, coverage, horizon performance, family proof, skill gates, active versions, tournaments, suspension, Champion journey, impact and Baseline scorecard |
| `snapshot.json` → `performance` | Optional current-season receipt reconciliation and up to 50 recent scorecards at the Results read time |
| `diagnostics.json`, `after.json` | Recording status, loss stages, publication backlog, writer waits, retention, economic model and current `investigation` counters |
| `history.ndjson` | Retained intervals, completion-hour rollups and optional scoped events. Use the [field guide](DIAGNOSTICS_HISTORY.md) for phase timings, provider health and collection stages |

Dashboard samples are bounded and can be cached. Recent fills cover at most 30 receipts.
This workflow provides the available diagnostics history. A complete ledger audit or a
complete archive of all underlying training examples requires separate evidence.

### Reconcile the paper account

The reader requests `GET /api/v1/snapshot?performance=true` using its normal restricted
role. Ordinary dashboard snapshots do not request the extra read. The CLI saves the
response privately. Look for `performance.as_of`, `current.season_id` and `season_count`.
Older servers can omit the section, the read can be deferred and an unfunded account
has no current report. Results and snapshot caches can be of different ages. Never join
different seasons or assume simultaneous valuations. Retry a deferred read independently.
The same breakdown is available under **Results → Seasons** for a visible current season.

Use the account currency and decimals. Signed amounts in the following identities are
in account minor units. All terms must refer to the same Results boundary.

- Cash starts at the initial bankroll. Subtract each buy's net debit and add each sale's
  net credit. Compare with the ledger cash balance.
- Closed gross is sale proceeds less entry amounts before explicit fees, with quoted
  impact already included. Subtract closed fees once for realized net. Gains plus signed
  losses must match it. Streaks count consecutive negative closes in receipt commit order.
  A flat or positive close ends a streak. That alone cannot establish equity recovery.
- Equity is cash plus executable inventory. Change from the start is realized net plus
  the change on executable positions less the cost of excluded positions. Last indications
  for stale or blocked inventory are separate. Missing marks can recover and are not
  confirmed write-offs. Check archived accounting status and write-off fields separately.
- The amount below peak equals peak less starting capital minus that signed change.
  This reconciles the current gap. Establishing what happened after a historic peak
  requires its contemporaneous marks, costs, exits and ledger evidence. Compare later
  snapshots against the same peak to study recovery. Do not infer the original cause of
  a drawdown halt from the final season score alone.

`reconciled` checks aggregate identities, currency, position counts and closing pairs.
It cannot certify every posting or detect offsetting errors. Partial or unmatched closures
cannot support a complete result. Investigate differences before interpreting attribution.
The separate order sample covers at most the latest 1,000 failed orders and flags truncation.
A failed sell attempt need not be a lost trade.

`by_model` counts all fills, including open entries, once by execution version. Venue
components are in native lamports only. Use recorded splits whose sum matches the venue
charge. Missing splits stay unallocated. This is a consistency check, not quote replay.
Never add them to the account venue total. Network includes priority. Recover the split
only where independent `fill.*` observer counters establish it for the same scope.
Latency and impact sums are descriptive. Neither is a second expense. Keep unknown
versions and mixed-generation actual legs out of comparable Champion trade claims.

### What can be established

| Observation | Supported conclusion |
| --- | --- |
| Explicit zero for an instrumented population across intact, compatible intervals | No recorded occurrence within that measured population |
| Producer count and matching input, capacity, shutdown or writer losses | Activity or attempted reporting with loss at the indicated stage. Verify committed results separately |
| `removed_since_open` or early eviction increased | Committed retention removed rows in that tier. Counts restart when the store reopens |
| `omitted_events` on a minute or `omitted_events_since_open` | Event encoding failed while interval storage succeeded |
| Disabled recording, absent fields, counter reset, uncertain write, discontinuity or missing trailer | Unknown coverage. Do not infer inactivity or a failed trade |

The first interval is partial. Later intervals below 55 seconds are partial. Exactly 55
seconds can admit early collection if the nominal slot permits it. Exactly 90 seconds
remains inside the publication window. A longer interval flags a gap. Other loss conditions
can flag a gap at any duration. These boundaries use absolute monotonic deadlines.

### Trace a checkpoint

Compare pipeline admission, shedding, critical lag, feature and decision phases with
`collection`, `collection_selection`, `collection_expiry`, reserve rejects and applied
observations. The latest status adds sparse counters and up to 32 recent missing outcomes.
Times in those samples are Unix seconds. Compare due time, inclusive deadline, observed
time, last reserve, successful quote time and save acknowledgement.

- `matching_quote_in_window` records an actual successful protocol sell for the same
  mint, quantity and frozen network charge, respecting the pool requirement. Both
  as-of and execution clocks were in the original window and the reserve was fresh.
  An expired checkpoint alongside this witness warrants investigation of dispatch,
  queueing and scheduling. It cannot prove a particular worker was free or a fill possible.
- `reserve_in_window_unproven` gives a timed reserve without sufficient pricing proof.
  `stream_gap_observed` places a source discontinuity in the window. Neither proves cause.
- `no_new_retained_reserve` leaves genuine inactivity and missed provider updates open.
  A quiet feed alone cannot demonstrate global market inactivity. `unknown` includes
  unavailable context. Only the latest matching quote and latest stream gap are kept.
  Late, overwritten, skipped and evicted observations can leave no witness.
- `wait` counts retry attempts. Discovery and Policy outcome counters count acknowledged
  horizons separately by venue. `evaluated` counts each represented skill once per row
  and horizon even with several artifact versions. These are overlapping populations.
  `save_busy` and `save_error` count affected horizons when the database call raised.
  Verify durability independently after an error. No observation is backfilled.

For Pump recovery, require fresh eligible traffic, independent watchdog and learning
`applied` counts and the corresponding `global_17` subset for exact 1,104-byte Global
accounts. Review blocked states and usable outcomes. Watchdog application updates the
tracked state. Learning application passes a new validated slot to the checkpoint consumer.
`learning.checkpoint_updates` includes unavailable outcomes. Neither validation alone
nor a quiet watchdog establishes economic recovery.

### Interpret model and paper results

Training reports record fit or discard results and per-family skips where reached.
The first stale fence distinguishes authority, runtime and age. Readiness deferrals,
insufficient usable rows, unavailable fits, training exceptions, committed artifacts,
failed validation and poor forward outcomes have different denominators. A requeued
request can coalesce. A resolved worker incident alone cannot prove a model published.
Compare proof indices to durable candidate summaries. Check the gate subject, saved and
current coverage, support, activation, common forward cases and suspension individually.
Coach handoff uses the matching Coach experiment's proof. Actionable Baseline cases with
no statistical action can include inactive, unsupported or shadow evaluations. Inspect
the decision receipt before attributing a veto or change. Exit timing has separate evidence.

`policy_only` reports a fit with Policy artifacts and no new Discovery model. Inspect
`skips.discovery`, the individual skill skips and proof records. A readiness skip is a
scheduling result. A fitted candidate can fail its gates, and a qualified candidate can
remain inactive. Check [the independent fitting clocks](LEARNING.md#independent-fitting-clocks)
before comparing publication counts across builds.

Use `fill.buy` and `fill.sell` for operations in this observer scope. Gross and net are
lamport cash flows. A matched closed position earns sell net less buy net. Open inventory,
partial exits, account-currency conversion, stale and excluded marks require the actual
receipts and portfolio. Subtracting boot-wide flows does not produce a portfolio return.
Venue fees include LP, protocol and creator components. Never add the breakdown or buyback
again. Keep legacy unsplit costs, unknown network splits and excluded inventory explicit.
Impact sums are rounded parts per million across fills. Use exact receipt fractions for
individual trades. Positive relative uplift can coexist with absolute losses.

### Measure overhead

`timing_ns` holds count, total and maximum nanoseconds. Compare like scopes and use
differences of counts and totals only. Quote families cover execution, marks, enrolment,
sizing, outcomes and AI. CPU is thread CPU inside pricing. Wall time includes waits.
Repeated input signatures are profiling leads and cannot authorize cached prices.
Queue time measures heap admission to removal. Critical arrivals are timed individually,
ordinary sequences once per aligned group of 64 sequence numbers. The selected offset
rotates through all 64 phases per 4,096 numbers. A critical event can occupy that offset.
Earlier builds always sampled the same phase. Periodic traffic can still alias a
deterministic sample. Promotion and contention can leave missing samples.
Compare receive-to-processing lag separately. Collector wake delays and snapshot
age complement these timings. Linux peak RSS is a high-water mark. Process CPU is cumulative.

Status uses at most 512 counter keys, 48 timing series, 10,000 queue timings and 1,024
quote witnesses. Missing keys mean unavailable. Counters saturate at 2^53 − 1.
Check `skipped`, `errors`, eviction counts and recording losses before drawing conclusions.
Optional cumulative `investigation` events use existing slots and compressed byte limits.
Seven lanes at a 30-minute minimum cadence allow at most 336 samples per steady day per
scope. Restarts can increase this. Extra rows can shorten event retention. Status retains
finer detail for the current process. No diagnostic observation requests market data or
changes an order, outcome, training decision or eligibility rule.
