# Signal Arcade v1.11.0 candidate validation

This feature release is **Unreleased**. The first candidate used the working version
v1.10.13. Retain the [earlier validation](V1_10_13_VALIDATION.md) and
[consolidated checklist](V1_10_13_PLAN.md) as the baseline for these additional checks.
The [changelog](../CHANGELOG.md) supplies the draft release text.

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
