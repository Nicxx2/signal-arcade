# Signal Arcade

**Explore Solana markets with a virtual portfolio.** Run the lab on your own machine, see why it passed on a Pump or PumpSwap signal and follow simulated fills through to the result after fees.

**[Signal Arcade on GitHub](https://github.com/Nicxx2/signal-arcade)** · [Image tags](https://hub.docker.com/r/nicxx2/signal-arcade/tags) · [Install with Compose or Portainer](#quick-start)

**Paper only.** No wallet, signing or real orders. Never enter a seed phrase. Coverage depends on available data. Simulated returns cannot predict profitability.

## Published release · v1.11.0

Signal Arcade v1.11.0 updates Pump and PumpSwap pricing, retries failed learning
saves and shows how Champion decisions compare with Baseline after costs.
It also adds read-only diagnostic access. All trading remains simulated.

[Release notes](https://github.com/Nicxx2/signal-arcade/releases/tag/v1.11.0) · [Documentation](https://github.com/Nicxx2/signal-arcade/tree/v1.11.0/docs)

![Arena showing synthetic equity and a warning that one holding lacks a current exit quote](https://raw.githubusercontent.com/Nicxx2/signal-arcade/main/docs/screenshots/demo-v1.11.0/arena.png)

*Interface preview from a synthetic v1.11.0 demo. Screens can differ from the installed version. Here a missing exit quote reduces executable equity even though the position is still open.*

## Quick start

Use **Docker Engine with Compose v2** or a **Portainer Docker Standalone** stack on Linux AMD64 or ARM64. Allow space for persistent data, backups and optional models. New installations use public Solana mainnet data and a loopback-only dashboard. **All trades are simulated.** No RPC key, wallet or AI model is needed.

Want synthetic data instead? Set `SIGNAL_ARCADE_DEMO_MODE=true` in `.env` or set the variable to `true` in Portainer before the first start.

**Only `SIGNAL_ARCADE_ADMIN_PASSWORD` is required.** Use a long, unique password. Keep it private and out of the YAML. If you're updating an existing installation, see [Update and recover](#update-and-recover) first.

**Docker Compose**

1. In a new private folder, save the full YAML below as `compose.yaml`.
2. Beside it, create a private `.env` with one line, `SIGNAL_ARCADE_ADMIN_PASSWORD='replace-with-a-long-random-password'`. Replace the placeholder. Keep the quotes.
3. Run `docker compose config --quiet`, then `docker compose up -d`. Check `docker compose ps`. To skip the AI companion, start with `docker compose up -d signal-arcade` instead.

**Portainer**

1. Select **Stacks → Add stack → Web editor** and name the stack `signal-arcade`.
2. Paste all of the YAML, including both volume declarations. Under **Environment variables**, add `SIGNAL_ARCADE_ADMIN_PASSWORD` with the password itself, without quotes.
3. Select **Deploy the stack**. Keep the stack name and mounts for upgrades.

[Optional settings and examples on GitHub](https://github.com/Nicxx2/signal-arcade#optional-settings) · [Phone access](https://github.com/Nicxx2/signal-arcade#start-your-first-season)

### Complete Compose file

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

### Open the dashboard

On the Docker host, open [localhost:8765](http://localhost:8765). Use any username and your configured password. On a phone, `localhost` points to the phone. For remote access, use a private HTTPS endpoint that can reach the loopback binding and forward WebSockets. Keep the dashboard and AI service off the public internet.

Check **Settings → Market source** before creating a bankroll. In **Arena**, select a virtual bankroll and risk profile, choose **Create paper bankroll**, then **Start**. Review **Decisions** even when the lab makes no trades. Market observations and execution permission are separate.

## A tour of the lab

**Decisions** · A high score can still fail a safety check. Open **Details** to see what the engine knew when it passed.

![Decision Journal showing a synthetic signal blocked by an integrity check](https://raw.githubusercontent.com/Nicxx2/signal-arcade/main/docs/screenshots/demo-v1.11.0/decisions.png)

**Learning Lab and Champions** · Follow Entry, Manipulation, Sizing and Exit separately. A trained Challenger must earn support. Baseline covers decisions where support is unavailable. The optional AI Coach can research ideas and cannot place orders.

![Synthetic Learning Lab showing Baseline in control, Challenger collecting and the AI Coach off](https://raw.githubusercontent.com/Nicxx2/signal-arcade/main/docs/screenshots/demo-v1.11.0/learning.png)

**Champion Arena** · Inspect a matchup and see when comparison is paused.

![Champion Arena with the project's synthetic test matchup paused in Demo](https://raw.githubusercontent.com/Nicxx2/signal-arcade/main/docs/screenshots/demo-v1.11.0/champions.png)

*The Champion Arena example uses a synthetic UI test fixture. It shows a paused comparison. No performance claim is implied.*

**Replay and Results** · Review a fill's simulated costs, latency and price impact, then compare seasons with matching settings. A smaller loss than Baseline is still a loss.

![Replay showing a synthetic buy with fees included in the net cash movement](https://raw.githubusercontent.com/Nicxx2/signal-arcade/main/docs/screenshots/demo-v1.11.0/replay.png)

**Season review** · An unavailable exit mark can reduce executable equity without closing the trade. Compare cash, inventory and costs in the season breakdown.

![Synthetic season scorecard with equity, charges and drawdown expanded](https://raw.githubusercontent.com/Nicxx2/signal-arcade/main/docs/screenshots/demo-v1.11.0/seasons.png)

## Storage and options

- Keep `signal-arcade-data` mounted at `/data` for the account, receipts, learning and diagnostic history. Monitor free space. Retained evidence can grow.
- Ollama uses `signal-arcade-models` at `/root/.ollama`. Its port stays internal. Models are optional and downloaded separately in **Settings → Local AI models**.
- A source saved in **Settings → Market source** takes precedence over the stack default. Switching there archives the current paper season, cancels unfilled orders and stops the engine. Demo outcomes cannot qualify live-paper models. [Provider and configuration guide](https://github.com/Nicxx2/signal-arcade#providers-and-local-ai)
- Keep diagnostic exports private. A separate restricted reader requires a compatible build and explicit configuration. The example leaves it disabled.

![Diagnostics history showing the synthetic recording status and retained intervals](https://raw.githubusercontent.com/Nicxx2/signal-arcade/main/docs/screenshots/demo-v1.11.0/diagnostics.png)

**Customising the compact stack** · For an optional app setting, [add its mapping](https://github.com/Nicxx2/signal-arcade#adding-an-override) before setting the value in Portainer or `.env`. Numbered images keep upgrades predictable. You can opt into `SIGNAL_ARCADE_IMAGE=nicxx2/signal-arcade:latest`, which can change the version on recreation.

[Image and network](https://github.com/Nicxx2/signal-arcade#image-and-network) · [Providers and AI](https://github.com/Nicxx2/signal-arcade#providers-and-local-ai) · [Storage](https://github.com/Nicxx2/signal-arcade#storage-and-diagnostics) · [Paper settings](https://github.com/Nicxx2/signal-arcade#paper-execution-and-processing)

## Update and recover

**Keep the same feed.** Check **Settings → Market source** before and after the update. The engine can resume automatically. Update the image in your existing stack. If replacing the YAML, set `SIGNAL_ARCADE_DEMO_MODE` explicitly before recreating the service to keep your current source (`false` for Solana mainnet or `true` for Synthetic demo).

1. Record your image tag and digest, configuration, season and balances. In **Settings → Maintenance & updates**, prepare for upgrade and wait for **Ready**. Preparation cancels unfilled orders.
2. Stop the stack. Back up both complete volumes, including database side files, and the private configuration. Verify a separate restored copy before proceeding.
3. Select a verified **numbered** image with `SIGNAL_ARCADE_IMAGE`. Pull and recreate in the same Compose project or update the existing Portainer stack. Keep both mounts. Check health, balances, positions, receipts and learning before resuming.
4. To roll back, stop the new build and restore the matching earlier image, configuration and pre-upgrade volumes together. Never delete volumes during an update.

[Full installation and recovery guidance](https://github.com/Nicxx2/signal-arcade#quick-start) · [Project on GitHub](https://github.com/Nicxx2/signal-arcade)
