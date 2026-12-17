# Stable release workflow

[CI](../.github/workflows/ci.yml) verifies pushes and pull requests with the existing
`backend`, `frontend` and `container` checks. The [release workflow](../.github/workflows/release.yml)
is separate. It has no deployment step. Publishing a release never updates an installation.

## Prerequisites for maintainers

- Preserve protected main, required reviews and checks, and protected `v*` tags. Only the
  designated tag creator may create a tag. Disallow edits, force updates and deletion.
  Restrict workflow changes to reviewed commits. Require the exact main push CI even for an
  actor with bypass rights.
- Protect the `dockerhub-release` environment with mandatory review and no administrative
  bypass. Allow only protected release tags. Check self-review rules against the available
  reviewers. Ensure native GitHub-hosted Linux AMD64 and ARM64 runners are available.
- Configure the environment variable `DOCKERHUB_OIDC_CONNECTIONID` with the connection ID
  only. Configure Docker Hub's GitHub issuer, audience and exact repository/environment subject
  using the effective GitHub subject format, including immutable IDs where applicable. Restrict
  push permission to `nicxx2/signal-arcade`. Never use a wildcard subject or a password fallback.
  Organisation status alone cannot establish entitlement, trust, login or push rights.
- Confirm the repository has immutable numeric tags matching `^[0-9]+\.[0-9]+\.[0-9]+$`,
  mutable `latest`, a known previous stable multi-platform index and an existing stable GitHub
  release. Verify that only this workflow can promote `latest` during a release. The registry
  does not provide an atomic compare-and-swap operation for tags. Workflow concurrency cannot
  exclude an unrelated external writer. Stop if immutability or exclusive publication is uncertain.
- Verify Actions can read CI runs and the final job can publish GitHub Releases. Native builds,
  PRs and ordinary checks never receive registry credentials. The two protected jobs can request
  OIDC tokens. The final job receives GitHub contents write access without Docker credentials.
  Keep environment settings and deployment details outside the project.

## Operator steps

1. Review the version, installation example, screenshots, changelog, public release text and
   cumulative diff. Keep both development install examples on the published image.
   Merge through the normal protected PR process. Wait for the new
   main commit's push CI. Keep main stable until verification is complete.
2. In Actions, run **Stable release** on **main**. Check the exact commit, version, proposed
   release notes and both native smoke results. This rehearsal has no publishing steps. A new
   main commit invalidates the rehearsal. For an `Unreleased` candidate, the preceding
   dated version and both installation pins must match GitHub's latest stable release.
   This check cannot prove registry availability. Confirm the published digest separately.
   A tag rejects an undated entry. At the separately approved publication handoff,
   finalise the date, heading, badge and release text. Keep both installation pins and
   the Docker Hub example on the preceding published version under
   the [version contract](../tests/test_version.py). Review and merge those changes through
   the same protections. Repeat CI and the main rehearsal on that exact final commit.
3. Recheck that exact main commit and its CI immediately before creating the protected tag.
   Use an authorised tag-only client to create `vX.Y.Z` at that SHA. This is the one manual
   write before the workflow. Do not publish a release through the GitHub release editor to
   create a tag. A protected tag creation rule may exclude Actions even with contents write
   permission. Confirm the tag event started **Stable release**. If no run exists, use **Run
   workflow** on the exact protected tag through an eligible client. A tag produced by
   `GITHUB_TOKEN` ordinarily does not trigger a push workflow. Avoid duplicate dispatches.
4. Review the **tag run's** notes, SHA, two platform digests and index in Actions. The tag
   run builds each image once. The rehearsal is independent and cannot supply publishable
   artifacts. Approve **Docker Hub login only**. This verifies login without a push. Confirm
   that the separate publication approval is pending before proceeding.
5. Approve **verified images and GitHub release** only for those exact artifacts. This
   authorises the numeric tag, promotion of the same verified digest to `latest` and the
   subsequent GitHub Release. Check the final summary against the reviewed SHA, tag,
   platform digests, index and release URL. Review both registries independently. Stop on
   any inconsistency. Deployment still requires its own separate procedure and approval.

The operator can review Actions summaries and approve protected jobs in a mobile browser.
Availability of a protected tag-only interface depends on the authorised client and identity.
A GitHub Release draft, a new broad token or reduced tag protection is not a substitute.

## Approval boundary

Login and publication are sequential jobs in **the same** protected environment.
Both request OIDC and can receive the same image scope. The login job contains no
push command. Job names and dependencies alone cannot enforce two independent
approvals or different permissions. Verify actual reviewer prompts, subjects and
eligible refs in Actions. Treat approval as potentially authorising the full image
scope. Stop if the required review cannot be enforced. Independently enforced
separation needs separately protected environments and appropriately scoped trust
before use. Keep tag creation manual where required.

## Publishing the overview and installation pins

The [README](../README.md#complete-compose-file) and [Docker Hub overview](../DOCKERHUB.md)
share one compact installation example. Run `python -m scripts.release_overview --compose`
to check both documents and the proposed release overview against the
[image stack](../compose.image.yaml). The example pins the published image, binds to
loopback and uses Solana mainnet observations with simulated orders. The check also
verifies that setting `SIGNAL_ARCADE_DEMO_MODE=true` changes only the market source.
Only explicitly reviewed mappings can fall back to built-in application defaults.
The backend tests compare those defaults with the actual Settings class in a clean
environment. Run `python -m pytest tests/test_release_automation.py tests/test_version.py`
as well. Review any default change against **both** the installed and proposed images.

Keep one complete YAML block in each document. Use text blocks for optional fragments.
Check the screenshot URLs and GitHub section links after merging and before updating
Docker Hub. Keep version-specific image folders outside the generator's `/v<version>`
link substitution. The release summary comes from the first changelog paragraph.

1. Review the **overview** artifact from the exact tag run. It contains the full
   Markdown, short description, version and source SHA, and SHA-256 manifest.
   Check the Actions artifact digest and run `sha256sum -c SHA256SUMS` inside it.
   Limits apply to both characters and UTF-8 bytes, including newlines. The short
   text permits 100 and the full overview 25,000. Never cut the YAML to fit.
2. Wait for successful numeric image, latest and GitHub Release verification.
   From the exact reviewed tag checkout, use GitHub CLI with read access and
   skopeo. Run `python -m scripts.release_overview --check-published --compose --revision "$(git rev-parse HEAD)" --compare-copy /path/to/overview`.
   Confirm the tag, latest release, index digest, manifests and architectures.
   Stop on stale, unavailable or conflicting evidence. Coordinate with other
   maintainers to exclude concurrent updates.
3. Repository information editing needs separate permission. Image OIDC grants
   give no assurance of it. There is no metadata writer in this workflow.
   With separate approval, open Docker Hub in a mobile browser. Check the existing
   overview for newer edits. Paste the approved short text and entire Markdown.
   Use **Preview**, inspect the complete YAML and links, recheck current versions
   and then choose **Update**. Retrieve the two saved fields independently, save
   their exact UTF-8 contents as `short.txt` and `DOCKERHUB.md` in a fresh directory
   and repeat the check using that directory. Investigate any difference.
4. In a separate reviewed documentation PR, advance the README published sentence,
   environment example, resolved image line and full Compose pin together. Copy the verified overview.
   CI checks a pin equal to the dated source against public release and registry
   evidence. Preserve the immutable release commit and tags. If metadata fails,
   repeat only this procedure from the tag. Regenerate an expired artifact using
   `--output` with a fresh directory and the same revision. Never republish an image
   to fix documentation. Recheck for a newer release immediately before any edit.

## Verification and recovery

The native jobs exercise the production Dockerfile on each architecture. They check the
runtime user, native libraries, frontend assets, health, paper-only demo trades and restart
using isolated storage without external networking. The exporter checks the tested config
digest and each uncompressed layer digest, retaining the Docker health check. Compression is
deterministic. Only two runnable manifests enter the index. Buildx attestations are disabled
for this export. The prior-index check recognises separate attestation descriptors.

The tag run stores immutable platform artifacts for seven days. The prepare and publish jobs
independently assemble the same digest, verifying sizes, hashes, architecture, version, revision,
source and runtime metadata. Publication copies the index with all manifests and preserved
digests. The public verification job repeats the digest and platform checks before creating the
GitHub Release from the dated changelog entry. No step runs a downloaded image with credentials.

| Failure | Safe response |
| --- | --- |
| Missing CI, wrong ref, changed main, unavailable native runner | Stop. Resolve the cause and repeat verification. Never move a tag. |
| Login or permission failure | Inspect trust, environment review and repository scope privately. No password fallback. |
| Registry error or uncertain tag status | Stop. Only a definite missing manifest permits first publication. Inspect the registry before retrying. |
| Interrupted copy or numeric tag exists | Use **Re-run failed jobs** in the same tag run. Reuse its tested artifacts. An identical verified numeric digest can resume. A differing digest stops the release. |
| Promotion interrupted | Verify the numeric index, current latest index and its numeric sibling. Only a strictly newer numeric version may move latest. A changed or unknown latest stops promotion. |
| GitHub publication or verification interrupted | Repeat the failed job with the same tag and artifacts. An existing release must match its tag, notes, commit evidence, digest and latest status. Never edit a conflicting release automatically. |
| Artifacts expired, wrong immutable content, changed main or newer publication | Stop and reconcile privately. Preserve history. A newly reviewed version may be necessary. Never rebuild a partial release and assume equivalence. |

For local checks run `python -m pytest tests/test_release_automation.py`, ShellCheck on
`scripts/smoke-image.sh` and actionlint on both workflows. The tests simulate failures without
publishing. Hosted permissions, approval sequencing, native builds, OIDC and actual remote
publication need separate evidence from eligible runs.
