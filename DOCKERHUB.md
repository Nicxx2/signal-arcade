# Signal Arcade

Explore Solana markets with a local paper portfolio. Follow Pump and PumpSwap
observations through a decision, simulated fills and a season of results.
**Paper only.** No wallet, private key or real orders. Market coverage depends on
available data. Simulated results cannot predict profitability.

## Published release · v1.10.12

This release improves dashboard reconnection, Solana subscription recovery and
diagnostic recording under pressure. It also simplifies native image builds.

[Release notes](https://github.com/Nicxx2/signal-arcade/releases/tag/v1.10.12) ·
[Source](https://github.com/Nicxx2/signal-arcade) ·
[Documentation](https://github.com/Nicxx2/signal-arcade/tree/v1.10.12/docs)

## What you can explore

- **Arena and Decisions** show market activity, entry filters and simulated positions.
- **Learning Lab** tracks forward evidence for Entry, Manipulation, Sizing and Exit.
  Qualified Champions can assist permitted decisions. Baseline remains the fallback.
- **Results** tracks paper seasons, drawdowns and receipts. Check participation and
  absolute results after costs before interpreting any advantage over Baseline.

## Quick start

Use Docker Engine with Compose v2 or a Portainer Docker Standalone stack on Linux
AMD64 or ARM64. Allow space for persistent data, backups and any optional models.
The example binds to loopback on port 8765 and starts with synthetic data.
Keep dashboard access private. Use a protected HTTPS endpoint for remote access.

1. Save the whole block as `compose.yaml` in a new directory or paste it into the
   Portainer stack editor. Keep the same stack name for future updates.
2. Set **SIGNAL_ARCADE_ADMIN_PASSWORD** to a long, unique password using a private
   environment file or the stack environment. This is the only required variable.
   Protect the file and rendered configuration. Keep secrets out of the YAML.
3. For Compose, run `docker compose config --quiet` and `docker compose up -d`.
   In Portainer, deploy the stack after reviewing its environment and port binding.
4. Open **http://localhost:8765** on the host. Enter any username and your password.
   Choose a virtual bankroll and risk profile, then start the paper engine.

```yaml
# Image-only stack for Docker Hub, Portainer, Unraid, or another home server.
# After the image is published, only SIGNAL_ARCADE_ADMIN_PASSWORD is required.
services:
  signal-arcade:
    image: ${SIGNAL_ARCADE_IMAGE:-nicxx2/signal-arcade:1.10.12}
    pull_policy: always
    restart: unless-stopped
    stop_grace_period: 45s
    init: true
    environment:
      SIGNAL_ARCADE_ADMIN_PASSWORD: ${SIGNAL_ARCADE_ADMIN_PASSWORD:?Set a long admin password in the stack environment}
      SIGNAL_ARCADE_DEMO_MODE: ${SIGNAL_ARCADE_DEMO_MODE:-true}
      SIGNAL_ARCADE_DIAGNOSTICS_ENABLED: ${SIGNAL_ARCADE_DIAGNOSTICS_ENABLED:-true}
      SIGNAL_ARCADE_LOG_LEVEL: ${SIGNAL_ARCADE_LOG_LEVEL:-INFO}
      SIGNAL_ARCADE_SOLANA_HTTP: ${SIGNAL_ARCADE_SOLANA_HTTP:-https://api.mainnet-beta.solana.com}
      SIGNAL_ARCADE_SOLANA_WS: ${SIGNAL_ARCADE_SOLANA_WS:-wss://api.mainnet-beta.solana.com}
      SIGNAL_ARCADE_JUPITER_BASE: ${SIGNAL_ARCADE_JUPITER_BASE:-https://api.jup.ag}
      SIGNAL_ARCADE_JUPITER_API_KEY: ${SIGNAL_ARCADE_JUPITER_API_KEY:-}
      SIGNAL_ARCADE_OLLAMA_URL: ${SIGNAL_ARCADE_OLLAMA_URL:-http://ollama:11434}
      SIGNAL_ARCADE_OLLAMA_MODEL: ${SIGNAL_ARCADE_OLLAMA_MODEL:-qwen3.5:2b}
      SIGNAL_ARCADE_OLLAMA_ACCELERATOR: ${SIGNAL_ARCADE_OLLAMA_ACCELERATOR:-cpu}
      SIGNAL_ARCADE_DECISION_COOLDOWN_SECONDS: ${SIGNAL_ARCADE_DECISION_COOLDOWN_SECONDS:-5}
      SIGNAL_ARCADE_STALE_MARKET_SECONDS: ${SIGNAL_ARCADE_STALE_MARKET_SECONDS:-20}
      SIGNAL_ARCADE_ENTRY_LATENCY_MS: ${SIGNAL_ARCADE_ENTRY_LATENCY_MS:-850}
      SIGNAL_ARCADE_EXIT_LATENCY_MS: ${SIGNAL_ARCADE_EXIT_LATENCY_MS:-1100}
      SIGNAL_ARCADE_NETWORK_FEE_LAMPORTS: ${SIGNAL_ARCADE_NETWORK_FEE_LAMPORTS:-5000}
      SIGNAL_ARCADE_PRIORITY_FEE_LAMPORTS: ${SIGNAL_ARCADE_PRIORITY_FEE_LAMPORTS:-25000}
      SIGNAL_ARCADE_PUMP_FEE_BPS: ${SIGNAL_ARCADE_PUMP_FEE_BPS:-125}
      SIGNAL_ARCADE_CANDIDATE_WINDOW_MINUTES: ${SIGNAL_ARCADE_CANDIDATE_WINDOW_MINUTES:-30}
      SIGNAL_ARCADE_RAW_TRADE_RETENTION_HOURS: ${SIGNAL_ARCADE_RAW_TRADE_RETENTION_HOURS:-6}
      SIGNAL_ARCADE_EQUITY_SAMPLE_SECONDS: ${SIGNAL_ARCADE_EQUITY_SAMPLE_SECONDS:-5}
      SIGNAL_ARCADE_POSITION_MARK_STALE_SECONDS: ${SIGNAL_ARCADE_POSITION_MARK_STALE_SECONDS:-90}
      SIGNAL_ARCADE_EVENT_QUEUE_MAX: ${SIGNAL_ARCADE_EVENT_QUEUE_MAX:-10000}
      SIGNAL_ARCADE_EVENT_BATCH_SIZE: ${SIGNAL_ARCADE_EVENT_BATCH_SIZE:-250}
      SIGNAL_ARCADE_EVENT_BATCH_WAIT_MS: ${SIGNAL_ARCADE_EVENT_BATCH_WAIT_MS:-25}
      SIGNAL_ARCADE_LEARNING_RESERVE_REFRESH_ENABLED: ${SIGNAL_ARCADE_LEARNING_RESERVE_REFRESH_ENABLED:-false}
      SIGNAL_ARCADE_LEARNING_RESERVE_REFRESH_INTERVAL_SECONDS: ${SIGNAL_ARCADE_LEARNING_RESERVE_REFRESH_INTERVAL_SECONDS:-10}
      SIGNAL_ARCADE_LEARNING_RESERVE_REFRESH_BATCH_SIZE: ${SIGNAL_ARCADE_LEARNING_RESERVE_REFRESH_BATCH_SIZE:-20}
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

## Options and storage

- For a smaller installation, use `docker compose up -d signal-arcade` to skip
  Ollama. The companion exposes no host port. Local AI is optional and requires a
  separate model download. See [local AI](https://github.com/Nicxx2/signal-arcade/blob/v1.10.12/README.md).
- Keep `signal-arcade-data` mounted at `/data` and `signal-arcade-models` at
  `/root/.ollama`. Check free space and back up both. Never remove the volumes
  when refreshing a stack.
- Use Settings to switch from the demo to paper trading on market observations.
  Review [configuration](https://github.com/Nicxx2/signal-arcade/blob/v1.10.12/README.md)
  before changing network exposure, providers or storage.

## Update and recover

Prepare for maintenance in Settings. Wait for Ready, then stop the stack. Preparation
cancels unfilled orders. Record the current image digest and settings. Take a consistent
backup of the entire stopped data volume, including SQLite side files and diagnostics.
Verify a restored copy separately. Preserve model storage and private overrides.

Select a verified numeric image, pull and recreate the service in the same project.
Check health, cash, positions, receipt history and learning before resuming.
For rollback, stop the new build and restore the matching pre-upgrade backup with
its original image. See [upgrade guidance](https://github.com/Nicxx2/signal-arcade/blob/v1.10.12/README.md).
