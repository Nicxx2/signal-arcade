# 🧠 Signal Arcade v1.11.0 — development candidate

**A local-first Solana paper-trading lab where every decision leaves evidence.**

Watch Pump and PumpSwap markets, explore why a trade was accepted or skipped, and follow
the result after simulated costs. Try the synthetic market with no provider key or local
AI model. Compare forecasts with what happened next, including the losses.

[![Development version](https://img.shields.io/badge/version-v1.11.0--dev-7568ff)](CHANGELOG.md)
[![Paper only](https://img.shields.io/badge/mode-paper%20only-20c997)](https://github.com/Nicxx2/signal-arcade)
[![Docker image](https://img.shields.io/badge/docker-nicxx2%2Fsignal--arcade-2496ed?logo=docker&logoColor=white)](https://hub.docker.com/r/nicxx2/signal-arcade)
[![License](https://img.shields.io/badge/license-MIT-a78bfa)](https://github.com/Nicxx2/signal-arcade/blob/main/LICENSE)

> **Paper only.** No wallet, signing or real orders. Never enter a seed phrase.
> Simulated returns cannot predict profitability. Keep the dashboard private and use
> HTTPS for remote access. **Back up the complete stopped data volume before upgrading.**

## 🐳 Quick start

This guide installs the published **v1.10.12** image. For a single copyable stack, see the
[Docker Hub example](DOCKERHUB.md). With Docker Compose v2, save
[compose.image.yaml](compose.image.yaml) in a new folder. Beside it, create a
private `.env` file. Replace the password placeholder before starting. This example
binds to your own computer and uses synthetic data.

```dotenv
SIGNAL_ARCADE_ADMIN_PASSWORD=replace-with-a-long-unique-password
SIGNAL_ARCADE_HOST_IP=127.0.0.1
SIGNAL_ARCADE_IMAGE=nicxx2/signal-arcade:1.10.12
SIGNAL_ARCADE_DEMO_MODE=true
```

```sh
docker compose -f compose.image.yaml config --quiet
docker compose -f compose.image.yaml up -d
```

Open [the dashboard](http://localhost:8765). Enter any username and your configured
password. In **Arena**, choose a virtual bankroll and risk profile, then press
**Start paper engine**. Use **Decisions** to inspect the first few opportunities.

<details>
<summary>Image selection, optional services and switching markets</summary>

The Compose service resolves to the following pinned image. Without the override the
image stack tracks `latest` and its default port binding allows network access.

```yaml
image: nicxx2/signal-arcade:1.10.12
```

The stack includes a private Ollama service. Model downloads are optional. **Settings →
Market source** switches between the synthetic demo and Solana mainnet observations.
Changing source stops the engine and returns to bankroll setup. Demo observations
cannot qualify live-paper models. Both sources use simulated execution.

Mainnet observation uses public endpoints by default. Configure optional providers
under **Settings → Data providers** through localhost or HTTPS. Review the
[provider limits](docs/PROVIDER_MATRIX.md) and check billing with the provider.
Keep provider secrets, backups and diagnostic exports outside the checkout.

</details>

## 🎯 Follow a decision

- **Arena** tracks cash, executable equity, exposure and drawdown as a season unfolds.
- **Decisions and Replay** show the original inputs, safety checks and paper receipts.
- **Learning Lab** tracks evidence for Entry, Manipulation, Sizing and Exit. Baseline
  keeps control until a skill earns permission and meets its proof requirements.
- **Results** compares seasons with matching settings. A smaller loss than Baseline
  is still a loss.

![Synthetic Arena with a falling equity chart and a warning that one position lacks a fresh executable mark](docs/screenshots/demo/arena.png)

*Isolated synthetic demo from the working source. The warning explains why the latest
indication exceeds executable equity. An unavailable mark can deepen drawdown without
a sale.*

<details>
<summary>Explore Learning Lab on mobile and the season cost breakdown</summary>

These captures use the same isolated synthetic demo. The working source includes
comparison and reconciliation views beyond the published image.

<img src="docs/screenshots/demo/learning-mobile.png" width="320" alt="Mobile Learning Lab separating Baseline, Challenger and the optional AI Coach in demo mode">

*The demo keeps its observations separate from live-paper evidence.*

![Expanded synthetic season showing receipt reconciliation, trading charges and unavailable inventory](docs/screenshots/demo/results.png)

*The season breakdown separates closed results from unavailable inventory and shows
costs already included in the paper account.*

</details>

## ⚠️ Understand the limits

- V1 models native-SOL Pump curves and wrapped-SOL PumpSwap pools. USDC is a
  portfolio accounting option only. USDC-quoted pools and unreviewed or
  transfer-affecting token extensions block execution.
- Real markets can have worse latency, transaction failures, price impact and MEV.
  Providers can miss events. A missing outcome carries no evidence of a win or loss.
- Under pressure, market events can expire and diagnostics or retention can lag.
  Monitor disk space. Durable trades and learning proof can continue to grow after
  routine cleanup. See [runtime limits](docs/V1_11_0_VALIDATION.md#operating-limits).

## Updating

Choose **Settings → Maintenance & updates → Prepare for upgrade** and wait for **Ready**.
Preparation cancels unfilled orders. Stop the stack and verify backups of both volumes.
Keep your configuration and Compose project name. Change the image pin only to a
published release. Use the same Compose file and folder throughout.

```sh
docker compose -f compose.image.yaml stop
# Back up and verify the stopped volumes before changing the image pin.
docker compose -f compose.image.yaml pull
docker compose -f compose.image.yaml up -d
```

Verify health, settings, positions, cancellations, learning and receipt continuity.
Rollback requires the matching image and pre-upgrade data. **Never copy just a running
SQLite file or discard volumes during an update.** Read the
[upgrade and recovery guide](docs/UPGRADES.md) first.

## 🛠️ Build from source

<details>
<summary><strong>Docker source build</strong></summary>

```bash
git clone https://github.com/Nicxx2/signal-arcade.git
cd signal-arcade
cp .env.example .env
# Set a unique SIGNAL_ARCADE_ADMIN_PASSWORD in .env.
# For a local demo set SIGNAL_ARCADE_HOST_IP=127.0.0.1 and SIGNAL_ARCADE_DEMO_MODE=true.
docker compose up --build -d
```

The repository's `compose.yaml` builds locally. The quick start uses the published image.

</details>

<details>
<summary><strong>Native development setup</strong></summary>

Use Python 3.12+, Node.js 24+ and the pinned pnpm 11 release.

```bash
corepack enable
pnpm install --frozen-lockfile
pnpm --filter signal-arcade-web build

python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
python -m pip install -e ".[dev]"

cp .env.example .env
# Set a unique admin password and SIGNAL_ARCADE_DEMO_MODE=true in .env.
signal-arcade
```

Open `http://127.0.0.1:8765`.

</details>

## ✅ Verification

<details>
<summary>Run local checks with the development dependencies installed</summary>

```bash
python -m pytest
python -m ruff check backend tests
python -m ruff format --check backend tests
mypy backend/signal_arcade
pip-audit .
pnpm --filter signal-arcade-web lint
pnpm --filter signal-arcade-web test
pnpm --filter signal-arcade-web build
```

See the [local workload guide](docs/LOCAL_BASELINE.md) for controlled comparisons.

</details>

## 📚 Learn more

| Topic | Guides |
| --- | --- |
| System | [Architecture](docs/ARCHITECTURE.md) · [Decision model](docs/DECISION_MODEL.md) · [Paper execution](docs/PAPER_EXECUTION.md) |
| Research | [Learning and Champions](docs/LEARNING.md) · [Local AI and accelerators](docs/LOCAL_AI.md) |
| Operations | [Diagnostics](docs/DIAGNOSTICS_HISTORY.md) · [Read-only investigation from source](docs/INVESTIGATION.md) · [Recovery](docs/UPGRADES.md) |

**In this candidate** · Updated Pump and PumpSwap support, clearer Champion evidence
and fee-inclusive results. See the [changelog](CHANGELOG.md) for upgrade notes.

## 🤝 Community

Read the [contribution guide](CONTRIBUTING.md) and [security policy](SECURITY.md)
before sharing a report. Use synthetic examples and keep private data out of issues.
If you find Signal Arcade useful, consider starring the project.

[MIT License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
