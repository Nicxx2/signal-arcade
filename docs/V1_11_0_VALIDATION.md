# Signal Arcade v1.11.0 release validation

The first candidate used the working version v1.10.13. The
[earlier validation](V1_10_13_VALIDATION.md) and [consolidated checklist](V1_10_13_PLAN.md)
provide the baseline for these additional checks. The [changelog](../CHANGELOG.md)
supplies the GitHub Release notes.

## Corrective checks

- Exercise Discovery and Policy at every horizon through normal observation and
  expiry. Fail before commit and after commit without acknowledgement. Repeat and
  cancel saves. Check point-in-time quotes, trial sizes, eligibility, durable rows,
  counters and restart behaviour. A crash can lose an uncommitted in-memory sample.
- At equal entry costs, 59 returns of −90% and one of +6,000% give +11.50%.
  A universal veto earns 0% and contributes −11.50 percentage points. Check the
  interval and the unresolved denominator. Keep training labels bounded. Verify
  the [proof requirements](LEARNING.md) for sizing, exit and joint decisions.
- Test PumpSwap sides across ordinary trades, maintenance, migration, multiple
  pools and restart. Recheck historical layouts, the 17-byte Global extension,
  exact funding, synthetic completion and independent receipt arithmetic.
- Run the full verification in the [README](../README.md), repeat frontend tests
  serially and compare the fixed-arrival and checkpoint benchmarks. Include
  [upgrade recovery](UPGRADES.md), [restricted reads](INVESTIGATION.md),
  browser checks and a clean source export containing all reviewed files.
- Validate both complete stacks with `python -m scripts.release_overview --compose`.
  Rehearse missing, conflicting and partial publications offline. Keep the published
  image in all installation instructions until a separately reviewed documentation update.

## Timing boundaries

Use a controlled monotonic clock and `math.nextafter` to check the readings
immediately before, at and after each deadline. After lag, a drained queue
can admit learning at five seconds of quiet. Check origins 3.002 and 0.121.
Training jobs expire strictly after 120 seconds from their original start.
Check origins 150.004 and 1.064, including time spent waiting for the lock,
collecting diagnostics and handing off to the worker. Keep all other guards.
Only the displayed publication backlog age is rounded to six decimal places.

### Maintenance observations

Controlled clocks also showed that subtracting fractional readings can
defer the following actions at exact equality. These paths are unchanged.

| Action | Interval | Example clock origin in seconds |
| --- | ---: | ---: |
| Yield between events in a batch | 25 ms | 0.018 |
| Release the storage maintenance deferral during reserve work | 8 s | 0.001 |
| Report a storage history pass | 60 s | 4.002 |
| Refresh the dashboard snapshot normally or under pressure | 5 s or 12 s | 3.002 or 4.004 |

In the two-event test, both events completed and the waiting callback ran
after the second event. These probes establish ordering at a constructed
boundary. Measure actual wait times, missed work and recovery under load
before deciding whether any of these paths needs a change.

## Operating limits

The [earlier endurance run](PHASE_5_VERIFICATION.md#operational-acceptance)
predates these corrections. It remains evidence about that workload. Short,
fixed-input replays can check consistency and pressure recovery but cannot establish
multi-week capacity. Monitor total event latency, worker memory, disk growth,
cleanup, deferred dashboard reads, failed saves and gaps in retained diagnostics.

## Remaining gates

- [ ] Verify reviewed commits, protected CI, mobile approvals, clean native builds
  on both architectures, artifact retention and recovery in hosted Actions.
- [ ] Confirm OIDC scope, publication eligibility, tag immutability and approval
  separation. Follow [release and metadata checks](RELEASE_AUTOMATION.md).
  Verify public image, release and overview separately after authorisation.
- [ ] For an approved deployment, verify backups, ownership, restart continuity,
  reader permissions, protected HTTPS retrieval and export completeness.
- [ ] Confirm fresh, eligible observations and applied reserves, then compare
  compatible coverage, skill participation, absolute net results and operating
  limits over representative live-paper periods. No profitability is assumed.
