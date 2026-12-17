# Local regression baseline

Use a clean checkout, disposable storage and no application credentials. Follow the
[development instructions](../README.md) with Python 3.12, Node.js 24 and the pnpm version
in `package.json`. Check the revision and the working tree first. Keep setup separate from
starting the application. Neither the regression suites nor the benchmark need a running service.

## Verify the installation

A saved setup command does not prove that the current checkout contains its outputs.
Check the interpreter, `python -m pip check`, `corepack pnpm --version` and the built
`frontend/dist/index.html`. If dependencies are missing, use the README install steps in the
current checkout. Use a fresh virtual environment, a frozen pnpm lockfile and a writable cache.
Record Python package versions when comparing environments. Python transitive dependencies
can still change between installs.

Run the complete [README verification](../README.md#build-and-contribute) and the additional
[CI checks](../.github/workflows/ci.yml) for production dependencies and packaging.
Record failures and warnings before retrying. For timing investigations, record the
parameter IDs and exercise the same cases across clock origins. For example, an elapsed
interval computed by subtracting a fractional start from its rounded deadline can fall on
either side of an inclusive comparison at a power-of-two change in clock resolution.

## Reproduce the synthetic performance check

On Linux, use the virtual environment prepared above. Use the same interpreter, dependencies,
hardware, storage, machine load and thread limits throughout. Start each trial in a fresh process
from the checkout under test. The benchmark opens a temporary database and removes it on exit.

```sh
env -i HOME="$HOME" PATH="$PATH" PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  .venv/bin/python -B tests/benchmark_baseline.py
```

For a reference predating the benchmark, copy only the same driver into the reference's
disposable `tests/` directory. When sharing an interpreter between checkouts, set
`PYTHONPATH` inside the clean environment to that checkout's absolute `backend` and `tests`
directories and verify the imported package location. Keep every result. Run reference,
candidate, candidate, reference, then the reverse order. Compare per-run medians and ranges.
Separate warm-up, concurrent-load and quiet trials.

| Metric | Work measured |
| --- | --- |
| Refreshes and sells per second | 3,000 same-slot validations of a historical synthetic PumpSwap route and 100,000 component-rounded sells |
| Queue operations | 1,000 bursts of 100 candidates followed by a held-position item. Throughput counts items enqueued and drained. Held p95 and p99 measure priority enqueue through dequeue in microseconds |
| SQLite writes per second | 5,000 distinct records in batches of 50. A repeated batch must add zero records |
| Training milliseconds | Prepare, fit and publish one job from 400 synthetic observations. Excludes fixture construction |
| Resource use | Process CPU seconds after imports, process peak resident MiB, closed database directory KiB |

For the v1.10.12 fixture expect 29,910,071 net lamports, one learning model and three
challenger artifacts. Require identical economics, publication counts, complete queue drainage,
priority ordering and persisted counts before comparing speed. Investigate median shifts above
5% in either direction. A noisy result is inconclusive. Keep absolute tail latencies visible.

This check isolates short operations. Queue timing excludes worker scheduling, processing,
persistence and network delay. Use the pressure, burst, checkpoint, receipt and restart tests
for behavioural coverage. A release assessment involving scheduling, retention or capacity
also needs a matched, sustained mixed workload with mature evidence, measured expiry and
shedding, equivalent completed fits, proof delivery, ledger checks and recovery.
See [previous comparison limits](V1_10_12_VALIDATION.md).

## Investigation overhead

Run `tests/benchmark_investigation.py` with the same clean Linux command and
thread controls as above. For a comparison with the native quotation implementation
before investigation counters, supply the identical driver to both checkouts. Point
`PYTHONPATH` at each checkout's backend and tests. Verify the import paths and run
in mirrored order. Keep results under contention separate from quiet comparisons.

The fixture prepares a 400-row synthetic fit, one model and three artifacts.
The timed section starts only the local event worker. It offers 64 bursts of one
creation and 120 demo trades, with a 150 ms pacing target after each creation and
a dashboard view every fourth burst. It adds 120 identical native sell quotations
per burst for controlled valuation demand. The 10 ms event-loop probe measures
excess wake delay. Peak RSS includes setup. Closed storage includes the diagnostic
store. The final manual collection and storage check run outside the timed section.

Require 7,744 processed events, no drops, drained queue, exact quote checksum,
balanced cash and all four publication reports before comparing performance.
Inspect skips, omissions, errors and timing tails. The driver deliberately separates
model fitting from market traffic and uses no provider. It cannot establish long-term
retention, production quote frequency, training fairness or critical latency during a
live burst. Pair it with the pressure, checkpoint, priority, cancellation and retention
tests. Repeat under sustained representative workloads before release.

### Development comparison with native pricing

Four quiet runs per build in mirrored order, with no competing test suites, produced
the following medians. These short Linux measurements are useful for choosing the
next investigation. Scheduling varied even on the same host.

| Metric | Before the observer | With the observer |
| --- | ---: | ---: |
| Process CPU seconds | 3.05 | 3.34 |
| Elapsed seconds | 12.97 | 12.74 |
| Peak RSS in MiB | 149.45 | 152.40 |
| Closed storage in KiB | 4,848 | 4,848 |
| Excess wake delay p95 in ms | 13.21 | 15.78 |
| Slowest dashboard request per run in ms | 212.62 | 277.53 |

CPU ranged from 2.85 to 4.65 seconds before and 2.92 to 3.64 seconds after.
All runs preserved the workload invariants. The paired CPU and wake-delay shifts
warrant further testing. Cached responses and occasional slow refreshes make small
dashboard samples particularly sensitive to timing. No throughput gain is established.

To isolate the hot paths, alternate the original, observer-disabled and observed
implementations on the same thread, shuffling their order within each group. Use
120 identical fresh sell marks per sample or 500 enqueue, dequeue and completion
cycles at priority zero. Across 80 groups the median paired additions were about
27 µs per mark and 5 µs per priority cycle. With the observer off both paired
differences were below 1 µs in magnitude. The queue cycle excludes worker dispatch
and persistence. A representative arrival rate is needed to estimate actual exposure.

For a separate storage check, advance the optional cadence by 60 seconds per
collection, activate all seven observer lanes, and request a training report and
four proof reports every tenth interval. Over 240 collections the additional 56
events increased closed diagnostics storage from 452 to 472 KiB. All 96 proof
reports survived in each run. This exercises the admission schedule and storage
format. It cannot predict retention days across the full mix of real event sizes.

## Checkpoint capture and concurrent learning

Run `tests/benchmark_checkpoints.py` and `tests/benchmark_learning.py` separately using
the clean command and thread settings above. Both use temporary storage. For each
comparison use the same drivers against both implementations and alternate the order.
Keep the reference copy outside the working tree. Verify imported paths before timing.

### Fixed opportunities

The first driver exercises four groups of 50 synthetic markets across all five horizons.
Each group has 20 routes with enough time for another heartbeat, 20 exactly at their
freshness limit, and ten unavailable routes. Three quarters of the available routes also
have a Policy trajectory. The first cache pass is 40 seconds after each horizon. Repeat
every five seconds through the inclusive deadline, then expire one second later.
An independent call to the same pricing implementation checks the available exits. It
does not feed the scheduler. Read the resulting checkpoints back from SQLite and check
the route event, exact exit value, freshness and original window. Use the independent
protocol vectors for arithmetic verification.

| Persisted clocks | Enrolled | Executable at first pass | Previous capture | Deadline-aware capture |
| --- | ---: | ---: | ---: | ---: |
| Discovery | 1,000 | 800 | 400 | 800 |
| Policy | 600 | 600 | 300 | 600 |

Two runs per build agreed on every count. The lanes overlap. The 300 additional Policy
checkpoints belong to the same markets and horizons as 300 of the 400 additional
Discovery checkpoints. The other 200 Discovery exclusions remained evenly divided among
stale routes, missing fees, insufficient spendable liquidity, unsupported layouts and
missing state. All 1,600 clocks remained in the denominator. The test deliberately
clusters deadlines. Its recovery rate cannot be extrapolated to other traffic.

The two builds executed 4,300 and 7,800 observed quotes respectively, including 2,800
and 5,600 size-trial exits. The 800 independent probes are outside those counters.
Compare equal-work timings separately. This fixture intentionally does more useful work
as coverage rises and tests no provider acquisition. It uses synthetic legacy reserves.
The native route boundary tests in `tests/test_learning_opportunities.py` cover Pump and
PumpSwap separately at all five horizons.

### Mixed load

The second driver preloads 400 primary outcomes, two open paper positions and two
pending orders. It runs the market worker and trainer together with dashboard reads
and an event-loop probe. Eight paced bursts alternate with eight unpaced bursts,
across 64 markets. A due clock on every fourth market gives 1,920 priority arrivals.
Time each stage independently of the observer. For the same `urgent` sample count,
`admission` measures the enqueue call up to insertion, including any capacity wait.
The original `p95_ms` and `p99_ms` measure only queue residence. `dispatch` covers
removal through the call to the persisted event handler, including batching,
persistence and work ahead in the batch. The handler itself may then wait for the
market lock. These percentiles cannot be added to estimate end-to-end delay. The
producer offers events sequentially with distinct identifiers. A stalled producer
before the call needs its own observation clock.

The protected inventory and orders stay on separate mints. The benchmark checks conservation
under unrelated traffic. Use the order, watchdog and paper execution suites for active
fills and exits.

Require 7,744 processed events, queue drainage, unchanged cash reconciled to the ledger,
one model and three candidates, no recording losses and no learning labels from demo
traffic. Check observer skips separately. Compare the same completed work, CPU time,
peak RSS, closed storage, priority p95/p99, wake p95 and dashboard p95/maximum. Snapshot
requests include cache hits. Short runs have few cache misses, so p95 can move sharply
with request count. Keep quiet and contended results separate. A short mixed run cannot
establish continuous operating capacity, profitable trading or production recovery.

The final local comparison used two trials per build in each condition. The quiet
sequence ran reference, candidate, candidate, reference. Reverse that sequence for
the contended check with three backend test groups sharing the machine. The test
groups exercise different work as they progress. They do not impose constant load.

| Median per run | Quiet reference | Quiet candidate | Contended reference | Contended candidate |
| --- | ---: | ---: | ---: | ---: |
| CPU seconds | 8.48 | 7.54 | 13.60 | 14.61 |
| Peak RSS in MiB | 154.0 | 151.9 | 151.6 | 155.5 |
| Priority p95 in ms | 21.65 | 5.89 | 16.94 | 23.57 |
| Priority p99 in ms | 25.31 | 6.92 | 32.43 | 34.60 |
| Excess wake p95 in ms | 17.77 | 14.33 | 26.70 | 27.95 |
| Dashboard p95 in ms | 13.75 | 14.20 | 35.32 | 15.66 |
| Slowest dashboard read in ms | 432 | 521 | 806 | 640 |

All runs ended at 6,640 KiB of closed storage, with no observed skips or losses.
The timed portion recorded 16 entry and 48 size quotes, with zero repeat signatures.
The positions were quiet. The deliberately repeated mark test exercises a different
cost profile. Results changed direction with competing work. Earlier trials also
showed high variability. Keep performance acceptance open pending longer controlled
trials with active inventory and representative quotation rates.

### Fixed arrival replay

Run the following separately from other tests and builds, with one logical CPU for
each comparison. Use the same copies of both benchmark drivers on earlier revisions
and import the application and test helpers from the revision being measured.

```sh
env -i HOME="$HOME" PATH="$PATH" PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  PYTHONPATH="$PWD/backend:$PWD/tests" .venv/bin/python -B tests/benchmark_replay.py
```

The driver generates the entire demo stream before starting concurrent work. It
checks a fixed SHA-256 over canonical event JSON in submission order, including
timestamps, identity, side, quantities and reserves. A changed digest requires
reviewing the inputs and starting a new comparison. Never pool unmatched tapes.

Preload the same history, inventory and pending orders as the mixed load. Process
96 creates first. Offer each market's 120 trades on a fixed 125 ms schedule with
no intermediate drain. Launch one trainer and schedule 12 dashboard reads one
second apart. The application clock advances with elapsed time. Require 11,616
processed events, 2,880 completed priority trades, the final event on each
market, one model, three Challengers, unchanged cash and zero demo-derived labels.
Compare producer delay, admission, residence, dispatch and handler time with the
directly measured scheduled-to-completion distribution. The demo has no native
execution authority. See the [separate native controls](PHASE_5_VERIFICATION.md#operational-acceptance).

### Training cost controls

Measure readiness separately from the cost of fitting. In a disposable training
fixture, fit 100 Discovery rows and 1,000 compatible Policy trajectories with all
three Balanced horizons resolved. Hold the model, Policy artifacts and newest
resolution time fixed. Measure a coalesced request with no new clocks at 100, 1,000
and 5,000 retained Policy rows by adding or removing only older history. Require
no new job, authority change, feature selection or training copy when the terminal
clocks alone rule out work. Use per-thread CPU time and shuffle the implementations
within each group. Include a repeated identical implementation.

The table gives median milliseconds over 30 measured groups following four warm-ups.

| Retained Policy trajectories | Discovery-only readiness | Full Policy selection first | Terminal clocks first | Identical repeat |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 0.13 | 0.54 | 0.17 | 0.17 |
| 1,000 | 0.18 | 6.90 | 1.01 | 0.80 |
| 5,000 | 0.49 | 50.21 | 21.79 | 21.63 |

Discovery-only readiness misses independent work. The clock check still scales
with retained evidence and runs under the market boundary during trainer admission.
The 5,000-row cost remains significant. This synthetic history uses distinct row
identities and entry times with shared fixture features. Recheck mixed contexts,
clock ties, memory pressure and lock waits before extrapolating.

For fit cost, reuse a frozen 400-observation input in fresh private workspaces. In
30 paired groups after two warm-ups the reference and candidate median fit CPU times
were 131.46 and 134.21 ms. The median paired difference of 1.57 ms was within the
1.78 ms identical-code difference. Payload digests, counts and qualification agreed.
Separate-process cold fits were more variable. Neither measurement establishes a
training throughput gain.

## Champion reporting and admission costs

Keep these three workloads separate. These are local synthetic observations. The retained
counts are fixture sizes and the timings depend on machine load.

**Admission.** Repeat the training cost control above with two copies of each implementation.
Use the same Policy rows, then append 5,000 terminal Execution rows with empty checkpoints
and finally another 1,000 pending Policy rows with no checkpoints. These are stress cases,
not estimates of the typical pending backlog. Check that no job is admitted. The candidate
reads both terminal clocks in a single pass and still validates exact membership when due.
It does not retain a cross-request clock cache.

| Rows in memory | Phase 3 median ms | Repeat | Single pass median ms | Repeat |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 0.17 | 0.19 | 0.16 | 0.18 |
| 1,000 | 1.87 | 1.67 | 0.92 | 1.34 |
| 5,000 | 8.82 | 8.51 | 6.21 | 7.22 |
| 10,000 | 25.90 | 26.43 | 16.33 | 15.29 |
| 11,000 | 31.68 | 33.06 | 19.87 | 19.05 |

An earlier 5,000-row run using string fixture status values measured 26.23 and 17.17 ms.
The table uses native enums throughout. The earlier Phase 3 figure of 21.79 ms was from
another run. Absolute times vary too much to subtract across runs. Readiness is checked
on trainer admission, including retries. Admission still holds the market boundary.
A no-op request does less work than selection and copying when a new fit is due.

**Attribution.** Use the four-role population in `tests/test_champion_impact.py` at 60 and
1,000 distinct mints. Freeze all Entry and Manipulation receipts at support, then repeat
with all Entry receipts vetoing. Use the fixture's half-size and early Exit. Give each
checkpoint and its trials identical event IDs, route snapshots and two-second-old reserve
clocks. Use one-second-old entry evidence, a 20-second freshness limit and a 600-second
normal hold. Require the same usable counts and paired means for these intact cases.
Shuffle two copies of each implementation within each group. Measure per-thread CPU
for 30 groups after four warmups.

| Opportunities | Entry | Phase 3 ms | Phase 4 ms | Median paired change in ms |
| ---: | --- | ---: | ---: | ---: |
| 60 | Support | 4.51 | 7.66 | +4.22 |
| 60 | Veto | 1.95 | 3.17 | +1.10 |
| 1,000 | Support | 8.47 | 14.63 | +6.83 |
| 1,000 | Veto | 23.64 | 19.35 | −3.03 |

The extra identity, chronology and route checks and the breakdowns cost CPU on uncached
reads. A veto can skip downstream valuation, but the search for reached cases can still
traverse the entire bounded window. In the 1,000-row veto test, identical copies of the
candidate differed by 3.23 ms. Treat that apparent speedup as inconclusive. In separate
processes the compact all-support report with fixture defaults grew from 2,492 to 5,857
bytes. The report shares Policy selection with status and does not generate fresh quotes,
fit models or write paired examples to the database.

**Results and mixed load.** Use 500 synthetic trades from the long-season fixture with
profit cycling from −2 through +2. Verify 1,000 fills, 500 closes, zero aggregate net and
5,000 fee units. This timing fixture cannot validate fee arithmetic. Use the native receipt
regressions for that. With two fresh processes per implementation, median CPU per complete
Results history read was 101.75 and 89.09 ms, respectively. Reusing the same revision
took 0.67 and 0.66 ms. The cold ranges overlapped. Keep long-season costs open.

Repeat the mixed load above in reference, candidate, candidate, reference order.
All runs drained the queue, preserved cash, recorded 64 quotes and no losses or observer
skips, and closed at 6,640 KiB. Medians for Phase 3 and Phase 4 were 6.19 and 6.03 CPU
seconds, 156.9 and 153.1 MiB peak RSS, 4.72 and 3.34 ms priority p95, 6.42 and 4.08 ms
p99, 11.38 and 12.84 ms excess wake p95 and 2.83 and 1.78 ms dashboard p95. Maximum
dashboard reads were about 371 ms in both groups. An identical-code control alone moved
CPU from 8.52 to 5.60 seconds and priority p99 from 12.94 to 4.43 ms. The mixed load has
no mature active lineup. It establishes neither a throughput gain nor sustained latency
under simultaneous Champion evaluation and market pressure.
