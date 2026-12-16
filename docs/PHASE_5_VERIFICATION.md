# Integrated local verification

The reference is v1.10.12 at `cd1db04`. All results below use disposable data.
The working source contains changes beyond the published image. Keep the
[remaining gates](V1_10_13_PLAN.md#integrated-verification) open until independently verified.

## Service reliability

- Close an idle notification socket, cancel the endpoint, disconnect during a blocked
  send, then reconnect and deliver a message. The outgoing subscription and receive
  task must both terminate. Prior code waited for another bus event.
- Cancel a request during a blocked SQLite probe and issue ten concurrent reads.
  Two runs with the prior code each used nine workers. Both revised runs used one.
  Waiters share the original half-second deadline and receive an unhealthy result
  on timeout. A completed probe is never cached. A stalled filesystem call may
  still occupy its worker past the HTTP deadline.
- Hold the history reader across an advisory request. Both builds returned 503,
  kept liveness available and returned 200 after release. Preserve the 50 ms
  contention budget and cooperative 100 ms SQL work limit. A busy reader can
  establish process liveness without proving that the history query succeeded.
- Interrupt diagnostics DDL during first use and retry. A transaction now publishes
  the unchanged schema and its version together. An export that reaches an empty,
  unversioned store during creation fails explicitly. Foreign schemas remain unsupported.
- Use the [reader workflow](INVESTIGATION.md) with an ephemeral private CA, two
  boots and 220 synthetic minutes per boot. Reject the untrusted connection.
  Perform twelve concurrent dashboard reads. Verify a reconciled account, four
  skill reports and unavailable Champion comparison in demo mode. Combining the
  overlapping captures retains 440 unique minutes and 440 unique indexed events.
  Exercise managed header substitution using an isolated mock transport. Real
  protected credential injection and authentication remain hosted checks.

## Accounting and upgrade rehearsal

Reproduce the same PumpSwap buy and close using the independent reserve fixture
in `tests/test_season_performance.py`. All amounts are lamports. Gross result
was −40,901 and total venue fees were 421,073 in every case.

| Network per transaction | Priority per transaction | Two transaction charges | Net result |
| ---: | ---: | ---: | ---: |
| 5,000 | 0 | 10,000 | −471,974 |
| 5,000 | 10,000 | 30,000 | −491,974 |
| 5,000 | 25,000 | 60,000 | −521,974 |

The difference is entirely configuration. Reconcile each receipt, split counters,
closed gross, cash ledger and cached totals. A completion buy crossing two venues
charges for one transaction. The broker supports a full close. An inconsistent
partial-quantity request fails with no second receipt, inventory movement or charge.
Replay the [independent reference vectors](PUMP_COMPATIBILITY.md) for quote arithmetic.

For the source-upgrade rehearsal, export the original revision into a separate
directory and verify imports resolve inside it. Use a disposable SOL season, one
filled position, pending orders on both sides, a previously activated Sizing
artifact, 30 observations, 31 evidence episodes and a diagnostics interval.
Stop all writers and compare the complete backup byte for byte. Test a clean
restore and a second copy interrupted immediately after a saved skill-state change
during startup. Reopen with the working source. Verify the cash, season, orders,
original receipt, evidence and artifact. The incompatible artifact stays historical.
Settle each pending order once against fresh synthetic evidence, reject a second
submission, reopen and replay all three receipts. Check ledger equality and chronology.
Restore another pre-upgrade copy with the original code and check the original
authority, balances, pending orders and diagnostics. See [recovery](UPGRADES.md).
This rehearsal covers application data. A real filesystem failure and a production
volume migration still need separate testing.

## Measurement protocol

Start with the [local workload guide](LOCAL_BASELINE.md). Use one numerical worker,
separate interpreters and new storage. Verify imports for every reference. Require
the same committed work, conservation, decision boundaries, evidence and recording
counts before comparing timings. Investigate median shifts above 5% against mirrored
order and identical-code repeats. A timing change within control variability is
inconclusive. Preserve individual tails and separate CPU pressure from quieter runs.

### Accelerated retention

Pass 46,000 consecutive synthetic one-minute samples with three indexed events per
minute through the real diagnostics writer. Close, reopen, check SQLite integrity
and repeat the last sample at 10,000, 30,000, 43,200 and 46,000. The final store
contained 43,200 minutes, 768 hourly buckets and 100,000 indexed events in about
41 MiB. The last segment removed 2,800 minutes and 8,400 events. No append failed.
The last segment's write p95 and p99 were 20.3 and 34.3 ms under competing test load.
The run took about 235 seconds. It models row and age caps with compressible data.
It provides no multi-week elapsed evidence, full-year hourly coverage or guarantee
that live storage pressure will behave the same way.

### Elapsed endurance under contention

Run the demo server for three consecutive ten-minute periods using one temporary
data directory. Recreate the application between periods. Start with 10 virtual SOL,
poll snapshot and health every four seconds, request an export and reconnect a
notification client every minute. Verify export counts and completion, no lingering
subscriber, paper-only mode and agreement between the cash account and ledger.
Use a 50 ms loop pulse and time priority admission to dequeue independently.
Concurrent builds, test workers and software rendering varied throughout. The
percentiles below use the lower order statistic and are descriptive only.

| Period | Events | CPU seconds | Priority n | Priority p95 / p99 ms | Excess wake p95 / p99 ms | Snapshot p95 / p99 ms | Health p95 / p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1,529 | 37.3 | 57 | 2.1 / 3.0 | 8.2 / 45.7 | 508 / 1,016 | 80 / 140 |
| 2 | 1,471 | 54.7 | 31 | 5.9 / 6.0 | 26.3 / 101.7 | 1,229 / 1,776 | 121 / 207 |
| 3 | 1,462 | 69.7 | 39 | 44.8 / 1,091.6 | 33.3 / 107.8 | 1,401 / 1,971 | 142 / 211 |

Across 1,808.5 seconds, all 30 exports completed, 30 reconnects closed cleanly
and shutdown took 0.30–0.45 seconds. There were no observed processing drops,
diagnostic drops or request failures. Mark quote counts were 65, 35 and 40.
Peak process RSS reached 137 MiB. The last in-run sample included about 7.5 MiB
of data and journal files. The high-water mark cannot establish memory leakage.
The last period's maximum priority wait was 1.54 seconds. Both event-loop stalls
and dashboard tails warrant attention. The small priority samples, changing inventory
and variable CPU contention prevent attribution to any one change.

### Mixed workload under contention

Extend the [mixed load](LOCAL_BASELINE.md#mixed-load) to 128 bursts, 2,000
Discovery rows, two positions and two pending orders. Use the same process with
a separate temporary database for the Sizing and Exit progression fixture, including
30 matched active pairs, another 2,000 older Policy rows and 500 synthetic closes.
Run an uncached status read in a worker approximately every 800 ms. Confirm that
authority stays unchanged and the team comparison still has exactly 30 usable pairs.
This deliberately keeps synthetic authority separate from demo decisions. The long
history occupies storage, with actual leaderboard reconstruction measured separately.

All six runs processed 15,488 events including 3,840 priority observations, made
128 measured entry and sizing quotes, fitted one model and three Challengers,
preserved cash, retained both orders and positions, and reported zero observer
skips or lost intervals. Storage closed at about 43.7 MiB. The two candidate runs
had median peak RSS of 204 MiB and median priority p95 / p99 of 22.8 / 44.2 ms.
Median snapshot p95 / p99 was 42 / 767 ms. Active status p95 was 614 ms.
Wall times differed and slower runs performed more periodic reads. Do not rank
implementations on these measurements.

## Presentation and packaging

- Inspect all six main views and season comparisons at 320, 375 and 1,280 CSS pixels.
  Exercise keyboard opening, focus return and Escape. Check expanded evidence and
  reconciliation at 360 and 1,280 using controlled data. Measure navigation bounds at
  14 widths between 320 and 1,440. Before the adjustment labels disappeared at 320
  and navigation extended up to 61 pixels past its container. The revised controls
  kept all labels and fit at every measured width. The demo heading identifies
  simulated observations.
- Open Learning with a blocked comparison chunk and verify Results still works.
  The initial JavaScript bundle fell from 500.63 to 489.10 kB, or 148.10 to
  144.54 kB compressed. Loading the comparison separately adds an on-demand request.
  The optional 567.89 kB scene still warns. Three.js dominates the mapped scene
  sources. Splitting the same load solely to avoid a warning offers no proven benefit.
- Review the [quick start](../README.md), image pin, demo isolation, five expandable
  sections and three demonstration captures with a local Markdown renderer. Verify
  the two Compose stacks in both modes and the two optional accelerator overlays.
  Configuration validation does not exercise hardware acceleration.
- Repeat installation in an empty checkout with a fresh virtual environment and
  frozen frontend lockfile. The installer completed. Automatic invocation on a newly
  provisioned environment needs separate evidence. A plain Docker build failed
  during package resolution. A temporary build using the managed proxy and a
  transient CA mount produced a non-root AMD64 image. Test it offline, restart,
  verify a native fit, inspect its exported OCI configuration and layer digests and
  compare the packaged app and assets against the checkout. The temporary adjustment
  is excluded from public files. Recheck the standard build on hosted native runners.
- Inspect release version gates, protected jobs, partial-publication recovery and
  image integrity using offline tests. The release checker also validates the image
  override in the quick start. No tag creation, registry write or hosted permission
  change is part of these checks.

## Reader timing and browser controls

One highly contended regression run returned 503 in the Champion Journey responsiveness
test. That test schedules a reader release from a 20 ms loop callback. Its safety
deadline remains 50 ms. In a separate alternating experiment the five ordinary
callbacks ran after 20–25 ms and all five reads succeeded. Deliberately occupying
the loop for 70 ms just before the callback delayed five releases past 82 ms.
All five reads returned 503 and subsequent reads recovered. This demonstrates a
sufficient cause. The original failing run did not record its exact callback times.
No lock budget, deadline, retry or assertion was changed.

For Champion Arena motion, retain all 26,784 samples and their four checks per
sample. Node strict assertions reduced the focused test from 2,415 to 337 ms.
The loaded serial run took 1,112 ms. Scoping season controls by accessible group,
using the existing group map for lookups and avoiding unchanged row renders kept
the exact profile comparison assertions. That test took 3,423 and 3,049 ms in
focused runs and 691 ms in a later serial run. These figures measure tests.
They cannot establish a user-visible speedup. Separating the equity chart helper
from component exports cleared the Fast Refresh warning.

Check graphics using `scripts/check-arena-resources.mjs`, an isolated offline
fixture with two active skills, and Chromium software rendering. Across the four
samples at 20, 60, 100 and 200 openings the unmodified script measured 875 nodes
and 205 listeners. Heap size increased from 6.96 to 7.75 MB. A second driver that
queried a stage through an element handle accumulated 47,677 nodes and 2,205
listeners by 200. Its heap snapshot traced the retained stages to DevTools console
handles. Reading the same scalar scene measurements inside the page instead
preserved 877 nodes and 205 listeners at every checkpoint. The scene used 30 draws,
3,296 triangles and zero textures. This evidence does not rule out driver-specific
GPU or long-running process growth. Preserve the renderer and its limits.

## Controls and earlier builds

Repeat [the original microbenchmark](LOCAL_BASELINE.md#reproduce-the-synthetic-performance-check)
with the source archive, Phase 3, two identical copies of Phase 4 and the working
source, then reverse the order. The original sell here is a component-rounded
primitive. Use the native mark workload separately. All ten runs produced 29,910,071
lamports, 5,400 KiB of closed storage, one model and three candidates. The original
and candidate median CPU times were 3.06 and 3.10 seconds. Identical Phase 4 code
measured 3.13 and 2.90 seconds. Corresponding training wall times were 723, 748,
674 and 606 ms. Queue throughput moved from 398,000 to 323,000 items per second
and sells from 210,000 to 173,000 per second. The unchanged sell primitive makes
these rates unsuitable as standalone evidence of a regression.

Repeat 64 mixed bursts in Phase 3, Phase 4, candidate and reverse order. Each run
processed 7,744 events with 1,920 priority reads, 64 entry and sizing quotes, no
observed repeats, skips or losses and 6,640 KiB closed storage. Medians follow.

| Build | CPU seconds | Peak MiB | Priority p95 / p99 ms | Excess wake p95 / p99 ms | Snapshot p95 / p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Phase 3 | 3.66 | 147.1 | 2.99 / 3.98 | 6.33 / 14.08 | 0.39 / 123.14 |
| Phase 4 | 3.84 | 146.9 | 2.77 / 3.12 | 6.49 / 13.43 | 1.57 / 87.55 |
| Phase 5 | 3.43 | 147.7 | 2.78 / 3.24 | 6.14 / 12.81 | 0.39 / 86.32 |

Short runs and 35–36 dashboard samples make tail comparisons fragile. Repeat the
server exercise for 90 seconds from four separate copies of the final four-position
data, in Phase 4, candidate, candidate, Phase 4 order. All four runs filled one new
buy and reconnected twice. Priority p99 was 14.33, 8.21, 2.15 and 0.17 ms.
Snapshot p99 was 414, 680, 353 and 159 ms. CPU demand from other tasks declined
during these runs and mark counts varied from 33 to 38. Both builds showed
substantial variability. The long tail in the endurance run needs operational
correlation before drawing conclusions about its cause.

### Further isolation

- **Reader tail.** In two further groups of 60 ordinary releases, the busier group
  had no deferrals. The quieter group had one. Its 20 ms callback ran after
  112.9 ms and the release thread recorded 116.4 ms. This confirms that the
  timing race is possible even without the competing browser workload. Treat
  advisory 503s separately from service or database failure.
- **Queue.** Shuffle the archived, Phase 4, current and observed queue for 16
  groups after two warm-ups. Reuse the baseline queue experiment and take thread
  CPU per item through admission, removal and completion. Medians were 2,809,
  2,867, 2,813 and 3,294 ns. The paired change from the original to the current
  unobserved queue was +27 ns with an interquartile range of −213 to +321 ns.
  Enabling the observer cost +518 ns per item with an interquartile range of
  +188 to +884 ns. The fixture repeats a single sequence pattern, so sampling
  costs may vary on real traffic. Two shuffled copies of the unchanged sell
  function, 25,000 calls each per group, measured 4.82 and 4.75 µs per call.
  Keep the queue evidence. An isolated cost at this scale does not establish a
  processing bottleneck.
- **Native quotations.** Run `tests/benchmark_investigation.py` with Phase 2,
  Phase 4 and working code, then reverse the order. The 7,680 mark calls per
  run took 256, 236 and 244 ms of measured CPU respectively. Each run processed
  7,744 events, retained the quote checksum, committed all four reports and
  recorded zero errors, losses or skips. Process CPU medians were 2.34, 2.09
  and 2.27 seconds. The candidate's individual mark totals ranged from 214 to
  273 ms, spanning both Phase 4 readings. Retain the higher process cost as
  inconclusive. The workload requests marks explicitly. No production quote
  frequency or provider traffic can be inferred.
- **Fixed read count.** Repeat the mature fixture with exactly 32 dashboard
  reads and 32 concurrent skill status reads per run. Start both after enqueueing
  each fourth burst and join the pair before continuing. Use Phase 4, working
  code twice, then Phase 4. All four runs preserved the previous invariants.
  The candidate took 8.84 CPU seconds versus 8.73, 204.8 versus 205.6 MiB peak,
  and 20.11 versus 20.14 elapsed seconds. Priority p95 / p99 was 2.59 / 3.40 ms
  versus 2.67 / 3.54 ms. Wake p95 / p99 was 7.67 / 18.24 ms versus 7.94 /
  18.44 ms. Dashboard p95 / p99 was 227 / 251 ms versus 266 / 323 ms.
  The candidate's 128 quote calls took 7.55 and 1.80 ms. The two identical
  reference reads also differed materially. Do not claim a speedup.
- **Admission and attribution.** Repeat the shuffled
  [history comparisons](LOCAL_BASELINE.md#champion-reporting-and-admission-costs).
  At 5,000 Policy trajectories the two copies of the current admission path took
  4.35 and 3.59 ms of median thread CPU, compared with 5.76 and 6.59 ms for Phase 3.
  With 5,000 further Execution rows and 1,000 pending Policy rows the current
  copies took 4.23 and 5.13 ms, reaching 11.54 and 12.34 ms under contention.
  This preparation owns the market boundary when a pending request can run.
  It is distinct from the off-lock fit and does not run on every event.
  For 1,000 four-skill opportunities, uncached all-support attribution took 10.93
  and 11.05 ms against 5.73 and 7.31 ms in Phase 3. The paired increase was
  4.17 ms. All-veto results were within control spread. The 500-trade Results
  history cost 47.23 ms cold and 1.08 ms reusing an unchanged revision.
  These remain workload risks. Do not substitute stale evidence or reuse
  authority across contexts to make them faster.
- **Learning denominators.** The controlled checkpoint experiment captured 800
  eligible Discovery outcomes. The other 200 split evenly across stale routes,
  missing fees, insufficient spendable liquidity, unsupported layouts and unavailable
  tracking. The 600 Policy outcomes overlap Discovery. Demo events establish no
  live coverage or historical cause.

## Regression checks

Run every backend test file once per pass in three concurrent, disjoint groups
with one thread for each numerical library per group. The first run passed
3,863 tests. After adding five transaction charge and partial exit cases, the
loaded run passed 3,867 with the one reader failure described above. All 21
focused checks passed. The full rerun without concurrent browser, build or
benchmark work passed 3,868 tests in about seven minutes. The test client still
uses a deprecated AnyIO alias in Starlette. Keep the warning visible pending
a compatible dependency update.

Both the serial and default parallel frontend runs passed all 578 tests in
29 files. The production build and lint checks passed with the optional scene
size warning described above. Python dependency checks and the production
frontend audit passed. The broader development dependency audit returned
findings that need separate review before release. Preserve the frozen
lockfile and rerun the suites and packaging checks after dependency changes.

## Continuous operation follow-up

All populations and traffic in this section were synthetic. No live provider or real
trading environment was involved. Keep the [operational gates](V1_10_13_PLAN.md#continuous-operation)
open. The long run used the source **before** the dashboard memory change below.

### Acceptance and controls

Before testing, require protected event and order continuity, unchanged authority,
correct fills, balanced ledgers, no diagnostic loss and no missed known eligible
checkpoint. In ordinary operation and recovery, flag priority residence p99 over
100 ms or maximum over 500 ms, excess loop wake p99 over 100 ms, dashboard p99
over 1 s or health p99 over 500 ms. Require recovery within a minute of pressure
relief. Investigate RSS growth above 20% or 32 MiB after warm-up. Investigate
matched differences above 5% and compare against identical-source repeats.
These are experimental investigation thresholds. Application deadlines are unchanged.

Use the [mixed load](LOCAL_BASELINE.md#mixed-load) with 48 bursts of 121 events,
draining each burst, every fourth burst due, 12 dashboard reads, enabled recording
and one trainer. Pace the first eight of every sixteen bursts by 120 ms. Each run
processed 5,808 events, including 1,440 priority records, and published one model.
Use independent interpreters, two logical CPUs and one numerical thread. The two
initial Phase 5 pairs used identical application code. The final pair followed the
dashboard change. The table includes both readings.

| Source | CPU seconds | Residence p99 ms | Dequeue to handler p99 ms |
| --- | ---: | ---: | ---: |
| Original v1.10.12 | 1.79 / 2.33 | 1.85 / 2.81 | 181.7 / 183.8 |
| Phase 3 | 1.76 / 1.76 | 1.65 / 2.69 | 86.8 / 181.1 |
| Phase 4 | 1.82 / 5.95 | 2.86 / 47.99 | 166.6 / 283.1 |
| Phase 5 copy | 1.60 / 3.21 | 1.89 / 4.38 | 85.2 / 289.9 |
| Phase 5 working tree | 1.81 / 1.84 | 7.48 / 5.75 | 93.1 / 191.0 |
| Revised dashboard | 1.81 / 1.80 | 6.61 / 1.92 | 114.9 / 91.6 |

Component trials on Phase 5 produced dispatch p99 of 41–93 ms for the worker alone,
45–54 with recording, 98–105 with training and 51–174 with dashboard reads. These
short runs cannot measure retention. With one logical CPU, combined dispatch p99
rose from 70–90 to 433–436 ms under three competing busy loops. Queue p99 remained
below 6 ms in all four trials. CPU competition can amplify delay after dequeue.
Control variability prevents an overall performance ranking.

### Two uninterrupted hours

Pin the application to one logical CPU. This limits scheduling without emulating
a particular host, filesystem or memory cap. Exclude unrelated builds, browsers
and regression workers. Run four 30-minute cycles with two minutes of light reads,
eight steady minutes, two minutes of bursts, seven minutes sharing the CPU with
two busy processes, a 30-second gap in synthetic reserve refreshes and recovery.
Offer a 121-event burst after the previous one drains plus 0.8 seconds in burst
mode or 3 seconds under contention. This bounds offered load and cannot establish
open-loop capacity. Poll the dashboard and health after 3 seconds, or 15 when
quiet. Export and reconnect every 60–180 seconds. Seed 720 diagnostic minutes and
2,000 Discovery histories. In the same process use separate storage and a second
broker with 2,000 older Policy histories and the Sizing and Exit progression fixture.
Feed validated synthetic native routes and assess positions on a two-second cadence.
This isolates model participation from demo training and allows both to compete
for CPU. It does not reproduce the entire live provider path.

The server processed 147,573 events in 7,200 seconds with 477 sampled process CPU
seconds, 62 complete exports, 62 reconnects, no observed worker failures, recording
drops or unhealthy responses. No subscriber remained at shutdown. One earlier,
separate pilot saw an unhealthy response. That pilot ended on an invalid harness
assumption about halving odd lamport budgets. The rerun checked exact floor rounding
and submitted integers, including 12 odd budgets. No economic change was needed.

| Stage | Samples | p95 ms | p99 ms | Maximum ms |
| --- | ---: | ---: | ---: | ---: |
| Enqueue call to insertion | 31,783 | 0.01 | 0.05 | 8.05 |
| Priority residence | 31,783 | 1.95 | 6.52 | 467.65 |
| Removal to handler | 31,783 | 73.99 | 499.54 | 1,369.25 |
| Handler including waits | 31,783 | 0.43 | 3.72 | 1,308.63 |
| Excess wake above 50 ms | 138,772 | 4.47 | 14.52 | 1,607.19 |
| Dashboard | 2,110 | 547.86 | 1,434.03 | 2,171.45 |
| Health | 2,110 | 87.69 | 113.12 | 244.31 |
| Diagnostic export | 62 | 1,781.81 | 1,853.49 | 3,070.80 |
| Position check interval | 12,732 | 2,023 | 2,279 | 2,995 |

Use lower order statistics. Do not add percentiles. Assign 30-second windows by
midpoint for approximate stage comparisons. Dashboard p99 was 554 ms steady
(606 reads), 1,851 ms under contention (490) and 531 ms in recovery (795).
At the first sample about 30 seconds after each pressure period, both queues
had drained. No dashboard response exceeded 721 ms in those four windows.
Only three priority waits exceeded 100 ms, all in one pressure window. None
overlapped a recorded full collection. The previous 1,091.6 ms p99 was the
second slowest of just 39 samples. Its precise cause remains unknown.

Of 56 excess wakes above 500 ms, 55 overlapped generation-two collection, including
all 23 above one second. To test a sufficient mechanism, restore both histories,
enqueue a held item and explicitly collect before allowing the waiting consumer
to run. Alternate 16 trials per condition. Ordinary queue waits peaked at
0.134 ms. Forced full collection took group medians of 106–124 ms alone and
376–450 ms with two competitors, with a queue maximum of 910 ms. This experiment
does not attribute the historical spike to GC. Leave runtime GC policy intact.

The demo produced one model and three Challengers. On the separate broker,
66 registrations led to 16 half-size buys and 50 capacity refusals. Exit timing
participated in 12,704 assessments. Twelve sells left four positions. Across
28 fills the largest delay from eligibility was 1.142 s with two-second polling.
Discovery yielded 63, 63, 60, 57 and 54 usable checkpoints in horizon order
from 60 through 1,200 seconds. Overlapping Policy counts were 16, 16, 16, 15
and 12. No due outcome in this fixture was lost. Pending horizons remain open.
12,732 mark quotations used 1.43 CPU seconds. On restored copies all 28 native
and seven demo receipts replayed, cash reconciled, both active skills survived
and both databases passed integrity checks. This cannot exclude adverse execution
or missed learning on a different arrival schedule.

Half-hour RSS readings were 288, 302, 309 and 321 MiB. The 33 MiB increase after
the first sample crossed the investigation threshold. Recorded files including
journals grew from 39.1 to 82.4 MiB for the demo and 22.0 to 26.5 MiB for the
separate broker. The diagnostic store ended at 1.8 MiB with 119 consecutive new
minute rows. Do not count an unrecorded final minute. Maintenance ran. Neither a
leak nor a plateau was established. The accelerated retention test above covers
different evidence. Durable trade and learning history can keep growing.

### Dashboard allocation check

The recent and positive lanes held up to 100 fully decoded feature maps until
serialization. Only two feature names are displayed. Retain full validation and
discard other values from each detached dashboard read before decoding the next.
Keep ordinary reads, saved evidence and in-memory replacements complete.

Use identical restored data, a fresh process per run, 20 uncached snapshot requests
and a GC callback counting starts. Run revised, previous, previous, revised.
On the dense demo the count decreased from 759 to 187 per run, with process CPU
from 2.26 / 2.54 seconds to 1.70 / 1.78 seconds. The before and after dashboard payloads matched with
72 saved decisions and in a separate 76-row case including newer in-memory
replacements. On the second broker collections
fell from 220 to 120 but CPU was 0.84 / 0.89 versus 0.81 / 0.89 seconds. The
allocation benefit is workload-dependent. No general queue or throughput gain
is established.

### Maintenance checks

The initial full frontend audit reported 37 development findings. Update ESLint
and typescript-eslint within their existing major versions and take maintenance
patches of Vite and Vitest. Refresh affected indirect dependencies in the lockfile.
A later audit also flagged two semver branches. Resolve both in range at 6.3.2
and 7.8.6. Clean and existing frozen installations, full and production frontend
audits and the Python project audit passed at recheck. No audit filters, package
overrides or release thresholds changed. Recheck advisory data before release.

### Short recovery and fixed arrivals

A fresh 240-second run per version used 53 bursts and 68 dashboard reads each.
Both preserved three native buys, three paired one-minute outcomes, complete
exports and ledger equality. The revised run had 578 collections versus 1,280,
but used 16.96 versus 15.46 sampled CPU seconds. Dispatch p99 was 357 versus
81 ms (1,592 versus 1,620 priority samples). Dashboard p99 was 520 versus
936 ms. Demo totals differed (7,020 versus 7,029 events). Concurrent producers
used the same synthetic generator and delivered different trade amounts and
directions. One of two demo entries failed its high-risk integrity recheck in
the revised run. Both filled previously. Do not infer identical execution from
these unmatched streams or override the rejection.

For a separate fixed-clock control, precreate 96 markets and mark every fourth
market due. Schedule 120 synthetic trades every 125 ms independently of drain.
Use 12 dashboard calls, one trainer, two held positions and two pending orders.
Check planned offer time, actual call, insertion, removal and handler start on
one clock. Each run has 96 scheduled batches and 2,880 priority events. Exclude
generation of the templates. Assign synthetic observation times from the original
schedule, including when the application falls behind. In the separate stale-input
control, retaining template creation timestamps produced no model before the end
of the load. Do not treat stale input as current learning evidence.

Sharing one CPU with two competitors during seconds 3–9, the first two loaded
pairs gave queue p99 of 77 / 87 ms before and 249 / 361 ms after. Scheduled
arrival to handler p99 was 441 / 444 and 476 / 711 ms respectively. In four
further instrumented pairs the median of those end-to-handler p99 values was
380 ms before and 233 ms after. Queue p99 medians were 18 and 105 ms. The full
collection moved from the first second into the contention interval in all
four revised traces. Both dashboard-disabled controls also stalled during full
collections. Their queue p99 was 96 and 315 ms. A faster snapshot can change
when allocation pressure coincides with market activity.

With competition instead during the first three seconds, three matched pairs
gave median queue p99 of 284 ms before and 27 ms after. Scheduled arrival to
handler p99 medians were 528 and 343 ms. Compare versions within a window only.
All 22 trials using scheduled observation times processed 11,520 trades plus
96 creates, drained within 19 ms of the final submission, retained ledger
equality and published one model by drain. The inventory is on separate mints.
These checks establish sensitivity to load timing. They cannot demonstrate
unchanged execution under pressure or justify changing queue sizes, freshness,
GC settings or trainer safeguards. Require longer fixed-rate trials over multiple
collection and cleanup cycles on the final source.

### Verification after maintenance

All 192 backend files passed in three disjoint groups (3,869 tests), including
the unchanged independent SDK digest. The historical test-client deprecation
remains. Serial and parallel frontend passes each ran 578 tests. The production
build still warns about the optional 568 kB scene. Browser checks covered 14
widths, keyboard navigation, the deferred comparison and its loading failure.
The restricted reader, stopped backup, interrupted retry and original rollback
rehearsals passed again. The standard local container build could not resolve
the package registry. An isolated AMD64 build using transient proxy trust passed
startup, restart, archived runtime verification and comparison of all 11 static
assets. Its source identifier was a local content fingerprint. It is ineligible
for release. Require the ordinary hosted builds from the approved commit.

## Operational acceptance

All measurements below use disposable synthetic data and the same application
code as the final dashboard change. The [earlier thresholds](#acceptance-and-controls)
apply. Also investigate ordinary scheduled-to-completion p99 above one second.
Require complete protected handling, capture of known eligible checkpoints,
unchanged authority and risk checks, balanced settlements and no unexplained
recording loss or external demand. Investigate sustained growth with a fixed
population. Separate genuine new evidence and allocator reuse from leaks.

### Matched input checks

Run the [fixed arrival replay](LOCAL_BASELINE.md#fixed-arrival-replay) twice per
condition, reversing source order on the second pass. Reverse the initial order
again under contention. Share a single logical CPU with two busy processes in
the pressure condition. Each cell gives the two individual results.

| Source | Ordinary CPU seconds | Ordinary total p99 ms | Contended total p99 ms |
| --- | ---: | ---: | ---: |
| Original v1.10.12 | 2.95 / 2.45 | 273 / 139 | 361 / 410 |
| Phase 5 | 2.53 / 2.59 | 177 / 147 | 399 / 381 |
| Phase 5F | 2.60 / 2.88 | 132 / 135 | 417 / 314 |
| Unchanged runtime control | 2.60 / 2.67 | 143 / 152 | 396 / 356 |

All 16 runs met the same work and conservation checks. Variation between
identical copies prevents a speed ranking. Limit the original comparison to
common demo work. Native economic contracts differ.

Separately use four validated routes from the refresh fixtures, alternating
PumpSwap and Pump. Freeze account bytes, slot order, decision times, features
and the four-role lineup. Reassess one pending buy with severe integrity risk.
Replay the same observations through the 1,800-second exit and settlement,
adding the same delay to handling without updating observation times. On all
three later sources, delays of 0, 0.717, 1.551, 3.464 and 20 seconds produced
one rejection, three buys, three sells and a **net loss of 3,889,365 lamports**.
All five horizons in both lanes matched. At 20.001 and 91 seconds the stale
inputs yielded no fills and no usable labels. This checks the freshness boundary
for a fixed book. Different market paths can change results inside the window.

### Four-hour confirmation

Run eight 30-minute cycles with one CPU, normal GC and no unrelated workloads.
Follow the [earlier mix](#continuous-operation-follow-up) with 4,950 completed
Discovery observations, 300 historical closes, 720 diagnostic minutes and a
separate native broker on the same loop. Give the broker 2,000 historical load
rows excluded from qualification. Start with fitted candidates as fixtures.
Require 90 prior observations, 45 later proof cases per role, ordinary permission
and governance checks, and 50 combined cases. Assert candidate creation precedes
proof, outcomes precede activation and activation precedes measured decisions.
An earlier run used inconsistent fixture clocks and is excluded from authority
claims. No result here demonstrates organically earned qualification.

Each cycle includes light and ordinary activity, 50 packs at 200 ms spacing,
110 at one second and 140 at three seconds with two busy competitors. Each
pack has a create followed by 120 trades. Scheduled times stay fixed even when
the producer waits for create processing. Pause native reserve observations for
30 seconds, then resume and add 12 completed training rows in recovery. Poll
the dashboard every three seconds outside light load. Check exports, subscriber
reconnection, jobs, gaps and resources every cycle.

The confirmation ran 14,400 seconds continuously. At the final sampling boundary
326,801 events had entered and 326,800 had completed. The queue then joined.
All 72,460 protected events were correlated through handler completion without
rejection. The last ordinary event lacks a separate post-drain counter.
Below, classify 30-second samples by midpoint. Producer time begins at the
scheduled instant for injected packs and the enqueue call for spontaneous events.
The latter have no independent pre-call measurement.

| Window | Protected n | Queue p95 / p99 ms | Total p95 / p99 ms | Total max ms | Snapshot n / p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ordinary and settled recovery | 1,341 | 4.5 / 5.4 | 206 / 216 | 236 | 2,773 / 597 |
| Burst | 37,330 | 4.1 / 5.8 | 133 / 405 | 683 | 301 / 765 |
| Forced contention | 33,789 | 12.4 / 22.4 | 668 / 1,337 | 2,322 | 980 / 1,647 |
| First minute after relief | 0 | — | — | — | 151 / 361 |

The slowest total included 2,270 ms of producer delay. All ten queue waits
above 100 ms overlapped snapshot generation under contention. The worst was
855 ms. In a separate restored history with 350 additional markets, send three
protected trades 350 ms apart, alternating eight trials per condition with and
without a concurrent uncached refresh. Under contention the median of per-trial
queue maxima rose from 0.16 to 233 ms. The snapshot owns the event lock while
a worker builds a consistent view. A waiting handler can delay later dequeues.
This proves a mechanism, without identifying every historical cause.

All 37 excess loop wakes above 500 ms overlapped major collection. The worst
was 4.17 seconds under contention. Ordinary wake p99 was 10.2 ms across 187,936
samples. There was no queued backlog at either 30-second recovery sample in any
cycle. Check the first new protected event separately when evaluating live
recovery. Health p99 was 106 ms across 4,205 requests. All 125 exports and
reconnections completed. The recorder saved 238 contiguous intervals covering
14,389 seconds, with 16 deferrals and no reported drops. Keep the final partial
tail outside recorded coverage.

Of 129 native decisions, 98 hit capacity. Entry and Manipulation supported
31 buys, Sizing halved their budgets and Exit participated in 25,235 assessments.
The 27 sells used the hard time exit. Four positions remained. All 615 due
Discovery and 143 due Policy checkpoints were usable. An additional 30 and 12
had future deadlines. These denominators overlap. Demo traffic could not supply
native proof. On restored copies, all 58 native and 616 demo receipts replayed,
cash matched each ledger and all three SQLite integrity checks passed.

### Memory and storage

Median RSS over the final five minutes of successive cycles was 427, 454, 476,
496, 514, 518, 522 and 527 MiB. Peak RSS reached 539 MiB for the combined process.
The increase crossed the investigation threshold. Nine fits used six different
workers before reusing threads. Every private job and workspace was released.
The database payload for nine models, 27 candidates and statistical artifacts
was about 0.56 MiB. This measures stored bytes only. Decision decoding, Policy
identity checks and the in-process dashboard client all triggered full collections.
The triggering allocation alone cannot identify everything being scanned.

In fresh processes rotate 24 sequential publications across one or six persistent
workers. Maintain 5,000 completed observations, add 12 per half-hour of simulated
time and request one further fit without new evidence after each publication.
Both retained 24 models and 72 artifacts and skipped all unchanged requests.
Over publications 9–24 RSS ranged from 268–270 and 431–432 MiB respectively.
At the end the allocator reported 30 and 191 MiB free in its arenas. In a
separate aging trial 180 expired markets released their trade and decision
objects while RSS stayed flat. No production collector or allocator changes
were needed. Worker reuse explains substantial high-water retention. Growing
populations and different host allocators preclude a universal memory bound.

The combined data directories grew from about 80 to 218 MiB including journals.
The four hours precede the default six-hour raw trade cutoff. On a copy from
the first four-hour trial, advance maintenance to seven then 25 hours. Allow
normal bounded passes back to back. After 1,450 and 80 passes respectively,
72,485 trades and 3,978 non-entry decisions had expired. Live database pages
fell from 172 to 61 MiB. SQLite retained reusable space. Protected evidence,
models, fills and ledger checks survived. This accelerated test omits the
scheduler's waits and cannot establish sustained cleanup capacity. Verify
headroom, actual worker reuse, traffic, retention and eligible outcomes after
an approved deployment.
