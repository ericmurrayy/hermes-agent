# Hermes API Configurator, Doctor & Free Failover Setup

One-command setup to discover, normalize, validate, and wire **all** APIs in `~/.hermes/.env` (plus project `.env` files and exported shell keys) into `~/.hermes/config.yaml`, while adding free-tier cloud providers, live-queried OpenRouter `:free` models, local Ollama/LM Studio offline fallbacks, keyless web/voice tools, and a ready-to-use skill with 15 zero-key public APIs.

---

## Quick Start

### From your `hermes-agent` checkout

```bash
./scripts/hermes-api-setup.sh
```

### One-liner from anywhere (local Mac/Linux or VPS)

```bash
curl -fsSL https://raw.githubusercontent.com/ericmurrayy/hermes-agent/main/scripts/hermes-api-setup.sh | bash
```

### Also import custom APIs from project `.env` files

```bash
./scripts/hermes-api-setup.sh \
  --import-env ~/projects/my-site/.env \
  --import-env ~/projects/my-app/.env \
  --install-extras
```

---

## Useful Flags

| Flag | Purpose |
| --- | --- |
| `--doctor-only` | Read-only audit + live model-list probe without modifying any file |
| `--dry-run` | Compute planned `.env`, `config.yaml`, and skill updates without writing |
| `--import-env <path>` | Merge non-empty variables from another `.env` file (repeatable; never overwrites existing values) |
| `--auto-discover-env` | Auto-discover `.env`/`.env.local` in WSL home & Windows project folders and import API/service keys (skips `PORT`/`NODE_ENV`) |
| `--no-import-shell-env` | Skip importing matching API vars from the current shell environment |
| `--no-probe` | Skip live read-only HTTP `GET` checks (uses curated offline defaults) |
| `--allow-unverified` | Still wire providers whose read-only probe returned HTTP `401`/`403` |
| `--prune-live` | Run `hermes fallback check --live --json` after configuring and prune billing/rate-limit/404/auth failures from `fallback_providers` |
| `--verify-live` | Run `hermes fallback check --live --json`, auto-prune broken/unfunded fallbacks (`--prune-live`), and print the final static check (shell wrapper flag) |
| `--install-extras` | Install matching Hermes optional extras (`ddgs`, `edge-tts`, `anthropic`, `exa`, `firecrawl`, `parallel-web`, `fal`, `tts-premium`) |
| `--include-github-models-fallback` | Include `github-models` in `fallback_providers` using `GITHUB_TOKEN` even if `GITHUB_MODELS_TOKEN` is unset |
| `--skip-update` | Skip running `hermes update` before configuring (shell wrapper flag) |
| `--json` | Emit machine-readable, secret-free JSON summary |

---

## Windows (WSL2) Support

When running inside WSL2, the configurator automatically:

- **Detects WSL2** (`WSL_DISTRO_NAME` / `WSL_INTEROP` / `/proc/version`) and probes both `127.0.0.1` (mirrored networking / WSL-native) and your Windows host gateway IP (NAT networking) to discover **Windows-hosted Ollama (`11434`)** and **LM Studio (`1234`)**.
- **Parses Windows UTF-8 BOM + CRLF `.env` files** cleanly without corrupting the first variable name.
- **Accepts Windows or `/mnt/<drive>` paths** in `--import-env` (for example `--import-env "C:\Users\you\project\.env"` or `--import-env /mnt/c/Users/you/project/.env`).
- **Auto-discovers project `.env` files** with `--auto-discover-env` across both your WSL home (`~/`) and your Windows user profile project folders (`%USERPROFILE%\Projects`, `Desktop`, `Documents`, `code`, `repos`, etc.) without scanning `node_modules` or `AppData`.

---

## How Multi-Tier Resilience Works

1. **Primary Model Verification & Auth Gating:** Keeps your working primary model untouched. Any key that fails read-only `GET` authentication (`HTTP 401`/`403`) is excluded from active `model` and `fallback_providers` routes unless `--allow-unverified` is passed (transient network timeouts never wipe valid keys).
2. **Automatic Fallback Chain (`fallback_providers`):**
   - **Tier 1 (Frontier Backups):** Keyed `anthropic`, `openai-direct`, `openrouter`, `deepseek`, `xai`, `zai`, `kimi-coding`, `minimax`.
   - **Tier 2 (Free-Tier Cloud Providers):** Keyed `gemini`, `groq`, `cerebras`, `sambanova`, `mistral`, `nvidia`, `huggingface`, and `github-models`.
   - **Tier 3 (OpenRouter `:free` Catch-All):** Whenever `OPENROUTER_API_KEY` is present, queries `https://openrouter.ai/api/v1/models` live for the top tool-capable `:free` models (`>= 131K` context) plus `openrouter/free` (which keep working even at `$0` paid credit balance).
   - **Tier 4 (Local Zero-Cost Offline):** Auto-detects running local Ollama (`11434`) or LM Studio (`1234`) instances (including Windows host under WSL2) and picks the best non-embedding model.
3. **Web, Voice & Image Tools:**
   - **Web Search/Extract:** Leaves `web.backend: ""` with `keyless_fallback: true` and `keyless_rescue: true`, so keyed providers (`FIRECRAWL_API_KEY`, `EXA_API_KEY`, `TAVILY_API_KEY`, `BRAVE_SEARCH_API_KEY`, etc.) run first and automatically fall back to Hermes's keyless public ring (`exa`, `parallel`, `firecrawl`, `keenable`) + `ddgs`.
   - **TTS / STT:** Defaults TTS to free `edge` (`edge-tts`) unless `ELEVENLABS_API_KEY` passes verification; defaults STT to free `groq` Whisper when `GROQ_API_KEY` is verified (with local `faster-whisper` ready).
4. **Custom `.env` Passthrough & Security (`GHSA-rhgp-j443-p4rf`):**
   - Custom business keys (such as `GOOGLE_PLACES_API_KEY`, `SEMRUSH_API_KEY`, `SUPABASE_*`, `JOBBER_*`, `STRIPE_*`, webhooks) are automatically registered in `terminal.env_passthrough` and documented by name inside `~/.hermes/skills/env-and-free-apis/SKILL.md`.
   - Hermes-managed provider credentials, tool keys, messaging bot tokens, `SUDO_PASSWORD`, and secret-manager tokens are strictly excluded from `terminal.env_passthrough`.
   - No secret value is ever printed to terminal output or written into `config.yaml` or `SKILL.md`.

---

## Free API Keys Worth Adding to `~/.hermes/.env`

The setup script adds a commented checklist at the bottom of `~/.hermes/.env` for any free keys you don't have yet:

- **OpenRouter (`OPENROUTER_API_KEY`)**: <https://openrouter.ai/keys> — Required even for `:free` models and `openrouter/free`
- **Google AI Studio (`GEMINI_API_KEY`)**: <https://aistudio.google.com/app/apikey> — Free Gemini 2.5 Flash / Pro quota
- **Groq (`GROQ_API_KEY`)**: <https://console.groq.com/keys> — Free fast Llama/Qwen inference + Whisper STT
- **NVIDIA NIM (`NVIDIA_API_KEY`)**: <https://build.nvidia.com/> — Free developer credits
- **Hugging Face (`HF_TOKEN`)**: <https://huggingface.co/settings/tokens> — Free monthly Inference Providers quota
- **Cerebras (`CEREBRAS_API_KEY`)**: <https://cloud.cerebras.ai/> — Free ultra-fast inference tier
- **SambaNova (`SAMBANOVA_API_KEY`)**: <https://cloud.sambanova.ai/apis> — Free Llama/Qwen tier
- **Mistral (`MISTRAL_API_KEY`)**: <https://console.mistral.ai/api-keys/> — Free Experiment tier
- **Brave Search (`BRAVE_SEARCH_API_KEY`)**: <https://brave.com/search/api/> — 2,000 free queries/month
- **Tavily (`TAVILY_API_KEY`)**: <https://app.tavily.com/home> — 1,000 free credits/month
- **Exa (`EXA_API_KEY`)**: <https://exa.ai> — Free starter credits + keyless fallback
- **Firecrawl (`FIRECRAWL_API_KEY`)**: <https://firecrawl.dev/> — Free starter credits + keyless fallback
