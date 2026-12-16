# Local AI and accelerators

The bundled Ollama service is not published to the host or LAN. The default `qwen3.5:2b` model is
CPU-friendly, but no model is downloaded automatically. Signal Arcade remains fully functional
without Ollama.

- **Off** — automatic reviews and Coach research are paused. A requested decision explanation
  may still use the installed local model without altering the saved decision.
- **Shadow** — Decision Reviews are advisory and have no direct trading influence. Coach research
  has a separate path through Challenger tournaments.
- **Qualified Coach** — direct Coach control remains a future stage. It is separate from the
  research-to-Challenger contribution path already available in this release.
- **Live Critic** — remains a future stage and cannot be enabled in this release.

The Decision Reviews tab labels a saved legacy **Guarded critic** mode separately.
This mode may veto an entry after its own proof checks. Switching to Shadow removes
those legacy vetoes. The interface does not enable legacy Guarded mode.

The AI Coach Room is a separate research workflow and can be paused without disabling saved Shadow
decision reviews. It runs only when trading work is quiet, including during freshly verified
adaptive holds with enough time before the hard exit. An old hold label or a waiting exit cannot
grant that opportunity. Deterministic code creates a small
allowlist across Entry, Manipulation, Sizing and Exit. The model may select one candidate or none.
Historical evidence can reject or propose an idea, but only exact-cohort outcomes recorded after
that proposal can support it. The proof clock survives pruning and restart, while incompatible
Baseline, feature-schema, personality, provider/fee or active-Challenger contexts never mix.

A bounded study needs at least 60 usable forward outcomes, at least 70% executable coverage, two
independent seasons with at least ten usable outcomes each, and a confidence-adjusted improvement
above one percentage point. It closes honestly as rejected or inconclusive instead of collecting
forever. A supported idea still has zero direct authority. **Allow when ready** can be enabled
before any idea qualifies. Permission persists across restarts without resuming paused research
or learning. Local AI Off pauses new handoffs. Pausing research alone still allows already-proved
ideas to proceed when contribution permission is on. Turning contribution off stops new handoffs,
while existing contenders and Champions retain their normal rules. An idea waits for an existing
Champion in the matching skill, becomes a new contender, and must win a fresh common-forward
tournament before the Challenger can promote it. Active support still requires the separate
**Allow when qualified** permission in Learning → Challenger and current activation proof.

<details>
<summary><strong>⚡ Optional GPU acceleration</strong></summary>

CPU inference is the portable default. Docker must grant GPU access. Changing an
environment label alone cannot grant access.

Save the matching overlay beside your Compose file.

- [NVIDIA overlay](../compose.nvidia.yaml) — Linux or Docker Desktop/WSL2 with supported NVIDIA drivers/toolkit.
- [AMD ROCm overlay](../compose.amd.yaml) — supported AMD GPUs on Linux.

Start the stack with both files for your platform.

```bash
# NVIDIA
docker compose -f compose.image.yaml -f compose.nvidia.yaml up -d

# AMD ROCm on Linux
docker compose -f compose.image.yaml -f compose.amd.yaml up -d
```

Settings reports runtime availability, the configured accelerator and actual CPU, GPU or hybrid
inference based on Ollama's loaded-model VRAM use. Models and learning data are preserved when
switching compute modes. macOS Docker and unsupported integrated GPUs remain CPU-only.

</details>
