# Earlier v1.10.13 development candidate

This historical verification preceded the [v1.11.0 corrections](V1_11_0_VALIDATION.md).
The development candidate was based on v1.10.12. The
[previous validation record](V1_10_12_VALIDATION.md) applies to that release.
Keep installation examples on the published image. The first
[changelog entry](../CHANGELOG.md) supplies the proposed GitHub Release text.
The workflow adds the reviewed source commit and verified image index at publication.

## Local checks

Start with a clean copy including the lockfile, fixtures and scripts. Follow the
[installation and verification steps](../README.md#build-and-contribute). Run the frontend
suite again with `--maxWorkers=1`. Include the full dependency audit, version tests,
workflow checks and [release failure tests](RELEASE_AUTOMATION.md). Check the
candidate version in the package, health response, dashboard and image label.
A main rehearsal may check the draft. A protected tag must reject it.

- **Markets.** Compare current and historical layouts against the
  [independent vectors](PUMP_COMPATIBILITY.md). The reference includes 23,590 cases,
  4,980 completion crossings and 12 sells with insufficient cover. Preserve rejection
  of unsupported routes, stale evidence and unfunded exits.
- **Decisions.** Repeat the [fixed arrival workload](LOCAL_BASELINE.md#fixed-arrival-replay).
  Require the same payload digest, counts, balances, holdings, queued orders and
  publications. Review any persistent change in handling time or memory under
  matched conditions. Include training, activation, suspension and restart tests.
- **Recovery.** Use disposable v1.10.12 data. Rehearse [maintenance and rollback](UPGRADES.md)
  with the matching backup. Separately test eligible restored orders, interrupted
  startup, duplicate settlement protection, legacy receipts and incompatible proof.
- **Investigation.** Exercise the [restricted reader](INVESTIGATION.md) over trusted
  HTTPS with isolated credentials. Check that unauthorised actions fail. Verify
  overlapping history, missing completion records, account reconciliation and
  Champion evidence. A synthetic demo cannot earn live-paper authority.
- **Presentation.** Check mobile and desktop navigation, keyboard focus, comparison
  loading failures, cost details and all synthetic screenshots. Check the contents
  of the clean build context, generated assets and image layers.

## Operating limits

The [four-hour experiment](PHASE_5_VERIFICATION.md#operational-acceptance) used the
same processing code before candidate version alignment. It exercised synthetic
markets and deliberately severe CPU contention. All 72,460 protected events in the
confirmation run completed. Under forced pressure, total latency reached 2.32 seconds.
Queue residence alone missed substantial producer delay. Memory use rose as training
workers warmed up and history accumulated. Short fixed-population tests showed
allocator reuse. The mixed workload did not establish a long-term memory ceiling.

Monitor resource headroom, full collections, advisory read deferrals, diagnostic gaps
and disk growth across complete retention cycles. Routine cleanup preserves durable
learning evidence and receipts. More timely processing cannot recover missing market
data. Confirm fresh, eligible reserve updates, live-paper coverage and actual returns
separately after deployment. See the [remaining checks](V1_10_13_PLAN.md).
