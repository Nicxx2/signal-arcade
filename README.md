# 🧠 Signal Arcade v1.11.0

**A local-first Solana paper-trading lab.** Follow a Pump or PumpSwap signal from the first market observation to a decision, a simulated fill and its cost in your portfolio. See what the engine skipped, what it learned and where the evidence ran out.

[![Source version](https://img.shields.io/badge/version-v1.11.0-7568ff)](CHANGELOG.md)
[![Paper only](https://img.shields.io/badge/mode-paper%20only-20c997)](#market-coverage)
[![Docker image](https://img.shields.io/badge/docker-nicxx2%2Fsignal--arcade-2496ed?logo=docker&logoColor=white)](https://hub.docker.com/r/nicxx2/signal-arcade)
[![License](https://img.shields.io/badge/license-MIT-a78bfa)](LICENSE)

**[Install with Docker](#quick-start)** · **[Docker Hub](https://hub.docker.com/r/nicxx2/signal-arcade)** · [Copy YAML](#complete-compose-file) · [Portainer](#portainer) · [Guided tour](#guided-tour) · [Mobile gallery](#on-your-phone) · [Options](#optional-settings) · [Upgrades](#updates-and-recovery)

> **Paper only.** No wallet, signing or real orders. Never enter a seed phrase. Simulated results cannot predict profitability. Keep the dashboard private and use HTTPS for remote access.

![Synthetic Arena with a 10 SOL starting balance, a falling equity chart and a warning that one position lacks a fresh executable mark](docs/screenshots/demo-v1.11.0/arena.png)

**Why did equity fall without a sale?** In this synthetic season, one holding lost its fresh exit quote. Arena shows 9.700 SOL in cash and counts no executable value for that holding. Its last indication is still visible. [Follow the receipt](#where-did-the-money-go) to see what the position cost.

*All screenshots show the v1.11.0 interface with isolated synthetic data, captured at different times. Champion Arena uses a labelled test scenario. The published image below can look different.*

**New in the v1.11.0 source** · Updated Pump and PumpSwap quotes, retries for unsaved learning outcomes, clearer Champion comparisons and a restricted diagnostic reader. [Changes and compatibility](CHANGELOG.md)

## Quick start

This guide installs the published **v1.11.0** image. Use Docker Engine with Compose v2 or Portainer on Docker Standalone, on Linux AMD64 or ARM64. Allow space for persistent data, backups and any models you choose to download.

**Set just one variable, `SIGNAL_ARCADE_ADMIN_PASSWORD`.** New installations use public Solana mainnet data. **All trades are simulated.** The dashboard listens on the Docker host's loopback interface. Ollama is optional. No RPC key, model download or wallet is needed.

Want synthetic data instead? Set `SIGNAL_ARCADE_DEMO_MODE=true` in `.env` or set the variable to `true` in Portainer before the first start.

The password reference in the YAML must stay as written. [Optional settings and examples](#optional-settings) can wait until after your first run.

**Already running Signal Arcade?** [Back up the stopped volumes](#updates-and-recovery) and update the image in your existing stack. Keep the same market source and storage names. Copying a new example over an older stack can change the feed mid-season.

### Docker Compose

1. Create a new, private folder. Copy the [complete stack](#complete-compose-file) below into `compose.yaml`.
2. In the same folder, create a private `.env` with just the following line. Replace the placeholder with a long, unique password. Keep the single quotes so Compose treats special characters such as `$` literally. Keep the file out of Git.

```dotenv
SIGNAL_ARCADE_ADMIN_PASSWORD='replace-with-a-long-random-password'
```

3. From that folder, validate and start the services.

```sh
docker compose config --quiet
docker compose up -d
docker compose ps
```

To start only the paper lab, use `docker compose up -d signal-arcade` instead of bringing up the whole stack. You can start `ollama` later.

### Portainer

1. In a **Docker Standalone** environment, choose **Stacks → Add stack → Web editor**. Name the stack `signal-arcade`.
2. Paste the entire YAML below, including the final `volumes` section. Add `SIGNAL_ARCADE_ADMIN_PASSWORD` under **Environment variables**. Enter the password value directly, without the `.env` quotes.
3. Choose **Deploy the stack**. Check that the application is running. Keep the stack name for future updates.

### Complete Compose file

<details>
<summary><strong>Copy the complete YAML for Compose or Portainer</strong> · app, local AI companion and both volumes</summary>

```yaml
services:
  signal-arcade:
    image: ${SIGNAL_ARCADE_IMAGE:-nicxx2/signal-arcade:1.11.0}
    pull_policy: always
    restart: unless-stopped
    stop_grace_period: 45s
    init: true
    environment:
      SIGNAL_ARCADE_ADMIN_PASSWORD: ${SIGNAL_ARCADE_ADMIN_PASSWORD:?Set a long admin password in the stack environment}
      SIGNAL_ARCADE_DEMO_MODE: ${SIGNAL_ARCADE_DEMO_MODE:-false}
      SIGNAL_ARCADE_OLLAMA_URL: ${SIGNAL_ARCADE_OLLAMA_URL:-http://ollama:11434}
      SIGNAL_ARCADE_OLLAMA_ACCELERATOR: ${SIGNAL_ARCADE_OLLAMA_ACCELERATOR:-cpu}
    extra_hosts:
      - "host.docker.internal:host-gateway"
    ports:
      - "${SIGNAL_ARCADE_HOST_IP:-127.0.0.1}:${SIGNAL_ARCADE_HOST_PORT:-8765}:8765"
    volumes:
      - "${SIGNAL_ARCADE_DATA_SOURCE:-signal-arcade-data}:/data"
    read_only: true
    tmpfs:
      - /tmp:size=256m,noexec,nosuid
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"

  ollama:
    image: ollama/ollama:${SIGNAL_ARCADE_OLLAMA_VERSION:-0.33.1}
    pull_policy: always
    restart: unless-stopped
    init: true
    environment:
      OLLAMA_HOST: 0.0.0.0:11434
      OLLAMA_NO_CLOUD: "1"
      OLLAMA_CONTEXT_LENGTH: ${SIGNAL_ARCADE_OLLAMA_CONTEXT_LENGTH:-2048}
      OLLAMA_KEEP_ALIVE: ${SIGNAL_ARCADE_OLLAMA_KEEP_ALIVE:-10m}
      OLLAMA_MAX_LOADED_MODELS: "1"
      OLLAMA_NUM_PARALLEL: "1"
      OLLAMA_MAX_QUEUE: ${SIGNAL_ARCADE_OLLAMA_MAX_QUEUE:-4}
      LLAMA_ARG_CACHE_RAM: ${SIGNAL_ARCADE_OLLAMA_PROMPT_CACHE_MB:-512}
      CUDA_VISIBLE_DEVICES: "-1"
      ROCR_VISIBLE_DEVICES: "-1"
    expose:
      - "11434"
    volumes:
      - "${SIGNAL_ARCADE_MODEL_SOURCE:-signal-arcade-models}:/root/.ollama"
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    healthcheck:
      test: ["CMD", "ollama", "list"]
      interval: 30s
      timeout: 10s
      start_period: 20s
      retries: 5
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"

volumes:
  signal-arcade-data:
  signal-arcade-models:
```

</details>

### Start your first season

Open [localhost:8765](http://localhost:8765) **on the Docker host**. Enter any username and your configured password. On a phone, `localhost` points to the phone. For a remote server, use a private HTTPS endpoint that reaches the host's loopback port and supports WebSockets. Avoid exposing port 8765 publicly.

Check **Settings → Market source** before creating a bankroll. In **Arena**, choose SOL or USDC, a virtual balance and a risk profile. Select **Create paper bankroll**, then **Start**. The first run may take a little time to populate. Open **Decisions** even if there are no fills.

<details>
<summary>First-run screen and connection checks</summary>

![v1.11.0 demo setup with SOL and USDC choices, risk profiles and a virtual starting balance](docs/screenshots/demo-v1.11.0/setup.png)

- **No page?** Check `docker compose ps` and open the URL on the Docker host. If you have changed `SIGNAL_ARCADE_HOST_PORT`, use that port.
- **No trades?** Check the engine state and market source. A valid decision can be to wait. Inspect **Passed for now** before changing settings.
- **AI unavailable?** The lab can run without a model. Start the optional service and review **Settings → Local AI models** if you want to use it.

</details>

## Guided tour

### What stopped a promising signal?

Open **Decisions → Passed for now → Details**. In the example below, DEMO6 scored 81 and showed strong buy demand. A market integrity check still prevented entry. The score ranks signals. It cannot grant an order permission to execute.

![Decision Journal showing DEMO6, its score, supporting evidence and the integrity gate that prevented entry](docs/screenshots/demo-v1.11.0/decisions.png)

<details>
<summary>See the market radar and the saved explanation</summary>

**Arena** puts positions beside recent decisions. Compare a token on the radar with the action the engine took.

![Synthetic market radar with a decision feed and position status](docs/screenshots/demo-v1.11.0/positions.png)

**Explain** opens the evidence available at decision time. A later price move cannot change that saved explanation. **Pause view** freezes the journal display while the engine continues running.

![Explanation panel breaking down DEMO6 opportunity, risk, execution and confidence](docs/screenshots/demo-v1.11.0/explain.png)

</details>

### Where did the money go?

**Replay** shows the entry, fees and observed delay. In this example, 0.29627 SOL went into the simulated purchase and 0.00373 SOL went to charges. The cash outflow was **0.300 SOL in total**. Subtracting the fees again would overstate the loss.

![Replay showing a synthetic buy, its 0.300 SOL net outflow, fees, price impact and latency](docs/screenshots/demo-v1.11.0/replay.png)

<details>
<summary><strong>Results</strong> · reconcile the open trade and the season drawdown</summary>

**Trades → Latest** includes open positions. A dormant position can have a last-known value with no fresh executable quote. Here, realised P/L is still zero.

![Results showing an open dormant position, no closed trades and the fees already charged](docs/screenshots/demo-v1.11.0/results.png)

**Seasons → Equity, costs and drawdown** separates cash, executable inventory, unavailable marks and closed results. An account total can balance even when a fee split needs separate receipt verification.

![Expanded season showing 10 SOL at the start, 9.700 SOL in cash and a missing inventory mark](docs/screenshots/demo-v1.11.0/seasons.png)

To compare seasons, match the currency, opening balance, risk profile and accounting rules. A fresh season resets its paper bankroll while retained learning continues. [How paper fills work](docs/PAPER_EXECUTION.md)

</details>

### What earns a Champion a say?

**Learning Lab** separates the deterministic Baseline, statistical Challengers and optional local AI. Demo observations stay separate from live-paper training. On a supported market feed, the lab records decisions before their outcomes are known.

![Learning Lab showing Baseline in control, Challenger collecting and the local AI lab switched off](docs/screenshots/demo-v1.11.0/learning.png)

| Skill | Question to ask |
| --- | --- |
| Entry | Did skipping an entry prevent a loss or miss a winner? |
| Manipulation | Did the warning help on comparable opportunities? |
| Sizing | What changed after adjusting the amount at risk? |
| Exit | Did the timing change improve proceeds after costs? |

**Champion Arena** shows which models are being compared and whether fresh evidence is arriving. Training, qualification, promotion and permission to influence a decision are separate steps. Baseline covers decisions where support is unavailable.

![Champion Arena in Demo with two synthetic Entry contenders and comparison paused](docs/screenshots/demo-v1.11.0/champions.png)

*The running UI uses the project's synthetic Champion test fixture for this matchup. Comparison is paused. These characters illustrate the interface and provide no performance evidence.*

<details>
<summary>Read the skill gates and judge the comparison</summary>

![Challenger skill cards for Entry, Manipulation, Sizing and Exit with separate readiness and proof controls](docs/screenshots/demo-v1.11.0/skills.png)

Check the shared sample, missing outcomes, uncertainty and participation before interpreting a lead. If Baseline loses 10% and the supported decision loses 6% on the same exposure, the difference is **+4 percentage points** and the absolute result is **−6%**. Missing proceeds cannot establish either a win or an avoided loss.

The v1.11.0 source lets eligible Policy skills train while Discovery waits for enough evidence. Outcomes must be saved before admission. [Learning and qualification](docs/LEARNING.md) · [Comparison methodology](docs/SUPPORT_EVALUATION.md)

</details>

### What does the AI Coach do?

The optional **AI Coach** studies completed evidence and can propose bounded experiments. A proposal still has to earn support through normal evaluation. **Decision Reviews** can run in Shadow mode without changing the saved decision.

<details>
<summary>Open the Coach Room and local model guide</summary>

![AI Coach in the off state with research controls, no direct influence and readiness indicators](docs/screenshots/demo-v1.11.0/coach.png)

The stack includes a CPU-only Ollama companion with no published host port. No model downloads automatically. Start with **Settings → Local AI models**, check the memory and storage estimate, then choose a model. Coach research and saved reviews have separate controls. [AI modes and supported accelerators](docs/LOCAL_AI.md)

</details>

### How much evidence was recorded?

**Settings → Diagnostics history** shows storage use, recording status and retained intervals. Look for recording gaps and early removals before drawing conclusions from a quiet period. Exports contain sensitive information. Keep them private.

![Diagnostics history showing local recording, retained intervals, separate storage allowance and a review download](docs/screenshots/demo-v1.11.0/diagnostics.png)

<details>
<summary>Read-only investigation and storage limits</summary>

The v1.11.0 source supports an optional, separately authorised reader over verified HTTPS. The quick start leaves this role disabled. Follow the [reader guide](docs/INVESTIGATION.md) on a compatible build. Keep the administrator password separate.

Retention targets are subject to a byte limit. Diagnostics summarise activity. Saved receipts and learning evidence have separate storage needs. Watch free disk space even when diagnostic usage is stable. [History and export format](docs/DIAGNOSTICS_HISTORY.md)

</details>

## On your phone

Use the same private dashboard in a mobile browser. Tap a screenshot for a closer look.

<p>
  <a href="docs/screenshots/demo-v1.11.0/arena-mobile.png"><img src="docs/screenshots/demo-v1.11.0/arena-mobile.png" width="260" alt="Mobile Arena showing a missing executable position warning"></a>
  <a href="docs/screenshots/demo-v1.11.0/decisions-mobile.png"><img src="docs/screenshots/demo-v1.11.0/decisions-mobile.png" width="260" alt="Mobile Decisions with an expanded Watch signal"></a>
  <a href="docs/screenshots/demo-v1.11.0/champions-mobile.png"><img src="docs/screenshots/demo-v1.11.0/champions-mobile.png" width="260" alt="Mobile Champion Arena with the synthetic test matchup paused"></a>
</p>

<details>
<summary>More mobile screens · explanations, receipts, results, learning, AI and diagnostics</summary>

<p>
  <a href="docs/screenshots/demo-v1.11.0/explain-mobile.png"><img src="docs/screenshots/demo-v1.11.0/explain-mobile.png" width="260" alt="Mobile explanation of why the demo engine watched DEMO7"></a>
  <a href="docs/screenshots/demo-v1.11.0/receipts-mobile.png"><img src="docs/screenshots/demo-v1.11.0/receipts-mobile.png" width="260" alt="Mobile replay of the synthetic DEMO1 buy receipt and charges"></a>
  <a href="docs/screenshots/demo-v1.11.0/results-mobile.png"><img src="docs/screenshots/demo-v1.11.0/results-mobile.png" width="260" alt="Mobile Results board separating open trades from realised net P/L"></a>
</p>

<p>
  <a href="docs/screenshots/demo-v1.11.0/learning-mobile.png"><img src="docs/screenshots/demo-v1.11.0/learning-mobile.png" width="260" alt="Mobile Learning Lab with Baseline in control"></a>
  <a href="docs/screenshots/demo-v1.11.0/coach-mobile.png"><img src="docs/screenshots/demo-v1.11.0/coach-mobile.png" width="260" alt="Mobile AI Coach research controls in the off state"></a>
  <a href="docs/screenshots/demo-v1.11.0/diagnostics-mobile.png"><img src="docs/screenshots/demo-v1.11.0/diagnostics-mobile.png" width="260" alt="Mobile diagnostics recording details and download button"></a>
</p>

</details>

## Market coverage

- **Demo** generates synthetic activity. **Solana mainnet** uses observed data with simulated orders. Switching source stops the engine and returns to bankroll setup. Check your season before switching.
- Supported routes use native SOL on Pump curves and wrapped SOL on PumpSwap pools. USDC is an accounting option. Unsupported quote assets, unknown extensions, stale reserves and missing fee evidence can prevent a fill.
- Providers can miss events and bursts can delay processing. Real execution can differ because of latency, failed transactions, price impact and MEV. [Compatibility](docs/PUMP_COMPATIBILITY.md) · [Operating limits](docs/V1_11_0_VALIDATION.md#operating-limits)

## Optional settings

**Nothing here is required for the first run.** The short stack passes only the application settings it needs. Keep your password in the private `.env` or Portainer environment. Never post the output of a fully expanded Compose configuration.

### Adding an override

<details>
<summary><strong>Example</strong> · keep raw trade events for 12 hours instead of six</summary>

Add the following line under `services → signal-arcade → environment`, aligned with the existing password mapping. Copy only the settings you want to change.

```text
      SIGNAL_ARCADE_RAW_TRADE_RETENTION_HOURS: "12"
```

To control the same setting through Portainer or `.env`, use this mapping **instead**.

```text
      SIGNAL_ARCADE_RAW_TRADE_RETENTION_HOURS: ${SIGNAL_ARCADE_RAW_TRADE_RETENTION_HOURS:-6}
```

Then set `SIGNAL_ARCADE_RAW_TRADE_RETENTION_HOURS=12` in `.env`, or enter the name and value separately in Portainer. A variable in `.env` alone does nothing unless the stack references it.

Validate with `docker compose config --quiet`. Apply changes during [planned maintenance](#updates-and-recovery) with the same project and volumes. Recreate the service to load a changed environment. A restart alone keeps the old settings.

</details>

### Image and network

<details>
<summary><strong>Already mapped</strong> · numbered images, optional latest, port and demo mode</summary>

The stack already reads these variables. To keep the current image explicit in `.env`, use the line below. Portainer accepts the same name and value as separate fields.

```dotenv
SIGNAL_ARCADE_IMAGE=nicxx2/signal-arcade:1.11.0
```

The application service then resolves to this image line.

```text
image: nicxx2/signal-arcade:1.11.0
```

**Prefer the newest verified build?** You can opt into `SIGNAL_ARCADE_IMAGE=nicxx2/signal-arcade:latest`. The moving tag and `pull_policy: always` can bring in a different build when you recreate the stack. For controlled upgrades, choose a published numbered image and record its digest before updating.

- `SIGNAL_ARCADE_HOST_PORT` defaults to `8765`. For a port conflict, set `SIGNAL_ARCADE_HOST_PORT=8876` and open `http://localhost:8876`.
- `SIGNAL_ARCADE_HOST_IP` defaults to `127.0.0.1` here. Keep this binding for local access. On another device use a private HTTPS endpoint with WebSocket support.
- `SIGNAL_ARCADE_DEMO_MODE` defaults to `false` for Solana mainnet data. Set it to `true` for synthetic data. A source saved in **Settings → Market source** takes precedence. Switching there archives the current paper season, cancels unfilled orders and stops the engine.
- `SIGNAL_ARCADE_DATA_SOURCE` and `SIGNAL_ARCADE_MODEL_SOURCE` point to the named volumes `signal-arcade-data` and `signal-arcade-models`. Changing a mount can make existing state appear missing. Preserve both on upgrade.

The full [image template](compose.image.yaml) maps the additional controls described below. It defaults to `latest`, all host interfaces and mainnet observations. To reproduce this quick start with that file, set the numbered image above and `SIGNAL_ARCADE_HOST_IP=127.0.0.1` alongside the password.

</details>

### Providers and local AI

<details>
<summary>Public endpoints, paid plans and the optional Ollama service</summary>

Set provider credentials privately in **Settings → Data providers** over localhost or HTTPS. Review the [provider matrix](docs/PROVIDER_MATRIX.md) before choosing a plan. The default Solana HTTP and WebSocket endpoints use the public mainnet service. Jupiter has no key configured and its adapter is idle in V1 paper execution.

If you need to supply endpoints through Compose, these are the application defaults. Add only the mappings you need. Keep private URLs out of public YAML.

```text
      SIGNAL_ARCADE_SOLANA_HTTP: "https://api.mainnet-beta.solana.com"
      SIGNAL_ARCADE_SOLANA_WS: "wss://api.mainnet-beta.solana.com"
      SIGNAL_ARCADE_JUPITER_BASE: "https://api.jup.ag"
```

The included CPU companion runs at `http://ollama:11434` on the internal network. It keeps one model loaded at a time, with a 2,048-token context and a ten-minute keep-alive. The default selection is `qwen3.5:2b`. Choose and download a model in **Settings → Local AI models**. [Local AI and accelerators](docs/LOCAL_AI.md)

</details>

### Storage and diagnostics

<details>
<summary>History, chart resolution and recording defaults</summary>

These optional mappings belong under the app's `environment`. Longer retention and more frequent sampling can increase disk usage. Raw events, learning evidence, receipts and diagnostic summaries have different lifetimes.

```text
      SIGNAL_ARCADE_RAW_TRADE_RETENTION_HOURS: "6"
      SIGNAL_ARCADE_EQUITY_SAMPLE_SECONDS: "5"
      SIGNAL_ARCADE_DIAGNOSTICS_ENABLED: "true"
      SIGNAL_ARCADE_LOG_LEVEL: "INFO"
```

The example rotates each service's Docker logs at 10 MB and retains up to three files. Check **Settings → Diagnostics history** for gaps and storage pressure. Protect exports like backups. [Diagnostic retention](docs/DIAGNOSTICS_HISTORY.md)

</details>

### Paper execution and processing

<details>
<summary>Simulation assumptions, queues and optional learning refresh</summary>

These defaults describe a fresh installation. Changing assumptions can make comparisons across seasons misleading. The application uses venue evidence for supported quotes. A configured fee does not establish a valid route. Network and priority amounts are in lamports.

```text
      SIGNAL_ARCADE_DECISION_COOLDOWN_SECONDS: "5"
      SIGNAL_ARCADE_STALE_MARKET_SECONDS: "20"
      SIGNAL_ARCADE_ENTRY_LATENCY_MS: "850"
      SIGNAL_ARCADE_EXIT_LATENCY_MS: "1100"
      SIGNAL_ARCADE_NETWORK_FEE_LAMPORTS: "5000"
      SIGNAL_ARCADE_PRIORITY_FEE_LAMPORTS: "25000"
      SIGNAL_ARCADE_PUMP_FEE_BPS: "125"
      SIGNAL_ARCADE_CANDIDATE_WINDOW_MINUTES: "30"
      SIGNAL_ARCADE_POSITION_MARK_STALE_SECONDS: "90"
```

The event queue and batching settings bound processing work. Learning reserve refresh stays off by default. Enabling it can consume provider capacity. Its interval and batch size matter only when enabled.

```text
      SIGNAL_ARCADE_EVENT_QUEUE_MAX: "10000"
      SIGNAL_ARCADE_EVENT_BATCH_SIZE: "250"
      SIGNAL_ARCADE_EVENT_BATCH_WAIT_MS: "25"
      SIGNAL_ARCADE_LEARNING_RESERVE_REFRESH_ENABLED: "false"
      SIGNAL_ARCADE_LEARNING_RESERVE_REFRESH_INTERVAL_SECONDS: "10"
      SIGNAL_ARCADE_LEARNING_RESERVE_REFRESH_BATCH_SIZE: "20"
```

</details>

## Updates and recovery

**Keep the same feed.** Check **Settings → Market source** before upgrading. The engine can resume automatically. If replacing the YAML, explicitly set `SIGNAL_ARCADE_DEMO_MODE` to match your current source (`false` for Solana mainnet or `true` for Synthetic demo) before recreating the service. Check the source again after restart.

**Prepare first.** In **Settings → Maintenance & updates**, choose **Prepare for upgrade** and wait for **Ready**. Preparation cancels unfilled orders. Stop the stack, then back up both complete volumes and the private configuration. Verify a separate restored copy before changing versions. Never discard volumes during an update.

<details>
<summary>Update in place, check continuity and roll back safely</summary>

1. Record the running image tag and digest, settings, season, cash, positions and last diagnostic interval. Preserve the existing project name and mounts.
2. After preparation, stop with `docker compose stop` or stop the existing Portainer stack. Confirm all writers have stopped. Save `signal-arcade-data` (`/data`) including SQLite side files and diagnostics, and `signal-arcade-models` (`/root/.ollama`). Preserve ownership and private overrides.
3. After verifying the backup, set `SIGNAL_ARCADE_IMAGE` to a verified published numeric image. In the same Compose project run `docker compose config --quiet`, `docker compose pull` and `docker compose up -d`. In Portainer update the existing stack with its original mounts.
4. Check version, database health, balances, positions, cancellations, receipts, settings, learning and diagnostics. Historical receipts keep their original rules. A saved Champion may need fresh compatible evidence to regain authority.
5. For rollback, stop the new build and preserve its state separately. Restore the **matching earlier image, configuration and pre-upgrade data** together. [Full upgrade and recovery procedure](docs/UPGRADES.md)

</details>

<details>
<summary>Earlier releases and compatibility</summary>

For the history of earlier versions, see the [changelog](CHANGELOG.md). Check every intervening upgrade note before crossing versions. Two builds can use the same database schema and still interpret learning evidence differently. Keep the matching backup even when the schema number has stayed the same.

</details>

## Build and contribute

<details>
<summary>Build from source with Docker or run a native development checkout</summary>

Use a separate folder and fresh storage. The repository's `compose.yaml` builds the source locally.

```sh
git clone https://github.com/Nicxx2/signal-arcade.git
cd signal-arcade
cp .env.example .env
# Set a unique admin password and SIGNAL_ARCADE_HOST_IP=127.0.0.1.
# For synthetic data, also set SIGNAL_ARCADE_DEMO_MODE=true.
docker compose up --build -d
```

For a native checkout, use Python 3.12+, Node.js 24+ and the pinned pnpm 11 release. Configure a private `.env` as above and keep `SIGNAL_ARCADE_BIND=127.0.0.1`.

```sh
corepack enable
pnpm install --frozen-lockfile
pnpm --filter signal-arcade-web build
python -m venv .venv
# Activate with source .venv/bin/activate or .venv\Scripts\activate on Windows.
python -m pip install -e ".[dev]"
signal-arcade
```

</details>

<details>
<summary>Verification commands and technical guides</summary>

```sh
python -m pytest
python -m ruff check backend tests
python -m ruff format --check backend tests
mypy backend/signal_arcade
pip-audit .
pnpm --filter signal-arcade-web lint
pnpm --filter signal-arcade-web test
pnpm --filter signal-arcade-web build
```

[Architecture](docs/ARCHITECTURE.md) · [Decision model](docs/DECISION_MODEL.md) · [Local workloads](docs/LOCAL_BASELINE.md) · [Release verification](docs/RELEASE_AUTOMATION.md)

</details>

[Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) · [MIT License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Back to installation](#quick-start)

Use synthetic examples in public reports. Keep credentials, private endpoints, diagnostic exports and backups out of issues.
