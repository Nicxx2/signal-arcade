# Upgrades and recovery

Keep the existing project name, volume names and mount paths. Save the exact previous
image tag and digest, configuration, permissions and any private overrides securely.
Prepare the upgrade from Settings and wait for **Ready**. Stop the service and confirm
that no process is writing to its storage. Preserve the entire data directory, including
SQLite side files, audit history and the separate diagnostics directory. Preserve model
storage separately. Keep backup copies private and verify them before replacing a build.

For a recovery rehearsal, restore a copy into an isolated location with the matching
build and no connection to external services. Check file permissions, SQLite integrity,
settings, ledger and cash, positions, queued orders, receipt replay, learning and Champion
history and diagnostic time ranges. Never open the only backup directly. If an upgrade
is interrupted, preserve the interrupted volume before retrying with the same build.
If validation fails, stop and investigate. For rollback, restore the previous image
and its matching pre-upgrade data together. Keep the newer data separate.

## From v1.10.12 to v1.11.0

Test a copy first. Use the published image from the [installation guide](../README.md)
until the new numeric image and its multi-platform digest have been verified.
Observed PumpSwap side restrictions are stored independently of pool prices.
Older installations may have no such record. Monitor fresh configuration evidence.
An outcome pending a failed save can survive a restart only if it reached disk.
Schema 16 stays in use. New receipt and proof formats still
require a compatible reader. Treat a rollback as a restore even across this schema.

**Keep the market source consistent.** Check **Settings → Market source** before
upgrading. A saved selection takes precedence over the stack. Without one, replacing
the YAML can change the feed in the current season. If you replace the stack file,
set `SIGNAL_ARCADE_DEMO_MODE` explicitly to match your existing source before
recreation (`false` for Solana mainnet or `true` for Synthetic demo). For a deliberate
switch, use **Settings → Market source** separately. This archives the season,
cancels unfilled orders and returns to bankroll setup.

1. Record the current engine state, season, cash, positions, queued orders, settings,
   Champion versions and last diagnostic interval. Allow room for the backup, a
   restoration test and continued database growth.
2. Select **Settings → Maintenance & updates → Prepare for upgrade**. Preparation
   finishes the current atomic action and cancels unfilled orders. Record those
   cancellations. Wait for **Ready**, then stop the stack. If preparation was
   interrupted, inspect the recovered maintenance status and cancellations before
   trying again. A running engine can resume after restart.
3. With all writers stopped, snapshot or archive **both complete volumes** and the
   matching configuration. Preserve numeric ownership, modes and SQLite journals.
   Verify checksums and test an isolated restore. A bind mount must be writable by
   the image's non-root user. Never grant broad write access to solve a mount error.
4. **Compose** — use the same project, folder, files and overrides. Change only the
   published image pin. For the [quick start](../README.md#quick-start) saved as
   `compose.yaml`, run `docker compose config --quiet`, `docker compose pull` and
   `docker compose up -d`. If you installed with `-f compose.image.yaml` or other
   file options, keep those options after `docker compose` in all three commands.
   **Portainer** — edit the existing stack's image variable or pinned service image,
   retain the same data and model mounts and protected settings, then update the stack.
   Avoid removing volumes or creating a second writer. If the stack comes from Git,
   follow its managed update process.
5. Check the market source, running version and digest, database health, maintenance status,
   previous run preference and recorded state. Reconcile receipts, cancellations and
   any new activity. Check diagnostic history across the restart and review current
   qualification. If checks fail, stop the stack, preserve the failed state and
   restore the verified pre-upgrade volumes and configuration with the matching image.

## Continuity across versions

Review [orders and receipts across upgrades](PAPER_EXECUTION.md#orders-and-receipts-across-upgrades).
Record the engine state and pending reservations before shutdown. Existing cancellation,
expiry and maintenance rules still apply. A restored order that remains eligible uses
fresh inputs at execution. Historical fills keep their original calculation rules.
A saved Champion may remain visible without authority when the economic contract
changes. Check the [qualification evidence](LEARNING.md#reading-the-evidence) before
interpreting the change in participation.

After restart, new learning rows wait for five minutes of uninterrupted provider history.
Those rows then need their own five-minute outcomes before they can advance the retraining
counter. Retained pending evidence may progress sooner. A running trainer can therefore be
correctly waiting for evidence. Check outcome progress and diagnostic timestamps
before expecting a new model. See [learning continuity](LEARNING.md#training-and-validation).

Upgrading an existing v1.9.2 or earlier v1.10.x installation to v1.10.12 preserves the bankroll, open
positions, pending-order accounting, seasons, settings, learning evidence and Champion history in
the same data volume. For an upgrade from v1.10.6 or v1.10.7, Baseline stays on v1.5, existing learning
records remain available and no new paper season is required. Evidence selection enforces the
current contract and durable identity rules. Restarts revalidate current activation receipts.
Older artifacts remain available for audit but cannot gain authority under a different feature schema.

**v1.10.12 retains schema 16.** Upgrading from published v1.10.7 through v1.10.11 adds no
evidence migration or reset. Contextual Exit timing introduced in v1.10.9 uses optional
position and order JSON.
Existing positions use Baseline timing when a contextual Champion has no original saved plan.
The existing fixed timing family remains available.
An ongoing Entry/Manipulation comparison crossing v1.10.10's scoring correction starts a
partial replay. Completed histories stay unchanged. Collection diagnostic counters begin a new
scope on restart without reconstructing older attempts or changing retained learning evidence.
The earlier v1.10.7 migration adds compact Policy identity records and fill indexes.
Retained evidence backfills known identities. Already deleted pre-upgrade history cannot be
reconstructed. The identity ledger remains after larger evidence payloads expire and uses the main
data volume, separately from diagnostics. Its memory cache follows the retained evidence window.
The compact durable ledger grows with unique proof identities. Existing native Manipulation, Sizing
and Exit activation receipts remain subject to their normal context and health checks. Native Entry
needs the corrected ranking-validation contract. Coach crowns need a fresh activation receipt under
the corrected lifecycle.
The bounded per-season strategy-use sidecar preserves existing scores. Earlier participation is
labelled unknown or partial where no receipt exists.
Automatic Champion support defaults to disabled for installations without saved permission.
An existing saved preference is preserved. Browser graphics preferences stay local to each device.

If an older upgrade detects impossible retained fill timestamps, it preserves and labels that
season, stops the paper engine, excludes the result from ranking and learning, and asks for a clean
new season. Routine cleanup never deletes fills, ledger entries, seasons or learning proof merely to satisfy a storage target.

**Back up before upgrading.** Migrations are forward-only. Keep a consistent SQLite backup or a
snapshot of the complete stopped data volume. Schema-15 images, including v1.10.6 and earlier local
v1.10.7 builds, cannot open schema 16. Rollback requires restoring the matching pre-upgrade data and
image together. Published v1.10.4/v1.10.5 images use schema 14 and cannot open schema 15.
A v1.10.3 image also cannot open schema 14. Never copy only a running SQLite database file while
leaving its WAL behind.

v1.10.12 and published v1.10.7 through v1.10.11 use schema 16. Rollback also requires
compatible learning records. Once a changed Learning requirement has created versioned policy
records, use only a build that understands their saved proof and authority contracts. Returning
the setting to 70% does not remove that history. A compatible coverage-policy-aware build can
retain the current data volume. See [coverage transition rules](LEARNING.md#configurable-skill-coverage-v11011).
After 55% has been saved or recorded in proof, the rollback build must also understand 55%.
Earlier builds accepting only 70/65/60 reject those records. Switching the setting back does not
make their historical proof compatible. Do not rewrite saved proof to work around this restriction.
To return to an image predating those contracts, preserve the current data separately and restore
the matching pre-feature data and image together. Restoring an older backup loses newer evidence
from the active app. Reserve this operation for recovery.

Returning to v1.10.10 restores its probe-retention behaviour and omits the new
diagnostic detail. Builds before it lack the new Coach forward-study fields
and restore the old Entry tie scoring. v1.10.9 restores its unsupported-veto scoring defect,
and releases before v1.10.9 do not implement contextual Exit plans. The versioned contextual
activation receipt cannot restore that authority on v1.10.8. Existing Baseline safeguards remain.
Take a consistent backup before rollback and verify support and position state after changing
builds. Old builds may discard unknown optional plan fields when rewriting positions. Upgrading
again cannot reconstruct those choices.
