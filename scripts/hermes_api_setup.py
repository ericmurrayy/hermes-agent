#!/usr/bin/env python3
"""Hermes Agent .env API configurator, doctor, and multi-tier free failover setup.

Discovers, normalizes, and wires every API credential in ``~/.hermes/.env`` (plus
optional extra ``.env`` files and shell environment variables) into
``~/.hermes/config.yaml`` without ever exposing secret values. Layers paid frontier
backups, free-tier cloud APIs, live-probed OpenRouter ``:free`` models, local
Ollama/LM Studio servers, keyless web/voice tools, and a generated skill cataloging
custom business APIs and 15 zero-key public APIs.
"""
from __future__ import annotations

import argparse
import copy
import datetime as _dt
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

# =============================================================================
# Constants & Registry Metadata (Single Source of Truth)
# =============================================================================

PLACEHOLDER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^$"),
    re.compile(r"^your[_-].*", re.IGNORECASE),
    re.compile(r"^<.*>$"),
    re.compile(r"^(change[-_]?me|replace[-_]?me|todo|placeholder|none|null)$", re.IGNORECASE),
    re.compile(r"^(sk|ghp|gho|xoxb|xapp|AIza)[-_]?x{3,}.*$", re.IGNORECASE),
    re.compile(r"^x{4,}$", re.IGNORECASE),
)

# Common .env alias -> canonical Hermes env var mapping.
# Note: GH_TOKEN -> GITHUB_TOKEN and OPENAI_API_KEY -> VOICE_TOOLS_OPENAI_KEY have
# extra safety checks applied in sync_and_normalize_dotenv().
DOTENV_SIMPLE_ALIASES: dict[str, str] = {
    "BRAVE_API_KEY": "BRAVE_SEARCH_API_KEY",
    "HUGGINGFACE_API_KEY": "HF_TOKEN",
    "HUGGINGFACE_TOKEN": "HF_TOKEN",
    "HUGGING_FACE_HUB_TOKEN": "HF_TOKEN",
    "HUGGINGFACE_HUB_TOKEN": "HF_TOKEN",
    "ZAI_API_KEY": "GLM_API_KEY",
    "Z_AI_API_KEY": "GLM_API_KEY",
    "MOONSHOT_API_KEY": "KIMI_API_KEY",
    "KIMI_CODING_API_KEY": "KIMI_API_KEY",
    "ELEVEN_API_KEY": "ELEVENLABS_API_KEY",
    "FIRECRAWL_KEY": "FIRECRAWL_API_KEY",
    "TAVILY_KEY": "TAVILY_API_KEY",
    "EXA_KEY": "EXA_API_KEY",
    "FAL_API_KEY": "FAL_KEY",
    "GOOGLE_GEMINI_API_KEY": "GEMINI_API_KEY",
}

# Known Hermes provider, tool, and messaging env vars (kept in sync with
# hermes_cli/config_defaults.py and terminal_backends/local_env_policy.py).
KNOWN_HERMES_ENV_VARS: frozenset[str] = frozenset({
    # LLM Providers
    "OPENROUTER_API_KEY", "OPENROUTER_BASE_URL",
    "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_API_BASE", "OPENAI_ORG_ID", "OPENAI_ORGANIZATION",
    "ANTHROPIC_API_KEY", "ANTHROPIC_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_OAUTH_TOKEN",
    "GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_BASE_URL",
    "GROQ_API_KEY", "GROQ_BASE_URL",
    "NVIDIA_API_KEY", "NVIDIA_BASE_URL",
    "HF_TOKEN", "HF_BASE_URL", "HUGGING_FACE_HUB_TOKEN", "HUGGINGFACE_HUB_TOKEN", "HUGGINGFACE_TOKEN",
    "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL",
    "XAI_API_KEY", "XAI_BASE_URL",
    "GLM_API_KEY", "ZAI_API_KEY", "Z_AI_API_KEY", "GLM_BASE_URL",
    "KIMI_API_KEY", "KIMI_CODING_API_KEY", "KIMI_CN_API_KEY", "KIMI_BASE_URL",
    "MINIMAX_API_KEY", "MINIMAX_BASE_URL", "MINIMAX_CN_API_KEY", "MINIMAX_CN_BASE_URL",
    "MISTRAL_API_KEY", "MISTRAL_BASE_URL",
    "CEREBRAS_API_KEY",
    "SAMBANOVA_API_KEY",
    "TOGETHER_API_KEY",
    "FIREWORKS_API_KEY",
    "DEEPINFRA_API_KEY",
    "OLLAMA_API_KEY", "OLLAMA_BASE_URL", "OLLAMA_HOST",
    "LM_API_KEY", "LM_BASE_URL",
    "NOUS_API_KEY", "NOUS_BASE_URL", "HERMES_ANON_API_SECRET",
    "QWEN_API_KEY", "HERMES_QWEN_BASE_URL",
    "DASHSCOPE_API_KEY", "DASHSCOPE_BASE_URL",
    "ALIBABA_CODING_PLAN_API_KEY", "ALIBABA_CODING_PLAN_BASE_URL",
    "OPENCODE_ZEN_API_KEY", "OPENCODE_ZEN_BASE_URL",
    "OPENCODE_GO_API_KEY", "OPENCODE_GO_BASE_URL",
    "KILOCODE_API_KEY", "KILOCODE_BASE_URL",
    "AI_GATEWAY_API_KEY", "AI_GATEWAY_BASE_URL",
    "ARCEEAI_API_KEY", "ARCEE_BASE_URL",
    "STEPFUN_API_KEY", "STEPFUN_BASE_URL",
    "XIAOMI_API_KEY", "XIAOMI_BASE_URL",
    "UPSTAGE_API_KEY", "UPSTAGE_BASE_URL",
    "NEBIUS_API_KEY", "NEBIUS_TOKEN_FACTORY_API_KEY", "NEBIUS_BASE_URL",
    "GMI_API_KEY", "GMI_BASE_URL",
    "ACTUAL_API_KEY", "ACTUAL_BASE_URL",
    "COMMANDCODE_API_KEY", "COMMANDCODE_BASE_URL",
    "RAMP_ROUTER_API_KEY", "RAMP_ROUTER_BASE_URL",
    "TOKENHUB_API_KEY", "TOKENHUB_BASE_URL",
    "TOKENPLAN_API_KEY", "TOKENPLAN_BASE_URL",
    "NOVITA_API_KEY", "NOVITA_BASE_URL",
    "AZURE_FOUNDRY_API_KEY", "AZURE_FOUNDRY_BASE_URL", "AZURE_ANTHROPIC_KEY",
    "AWS_BEARER_TOKEN_BEDROCK", "CUSTOM_API_KEY",
    "COHERE_API_KEY", "HELICONE_API_KEY",
    # Tools
    "TAVILY_API_KEY", "FIRECRAWL_API_KEY", "FIRECRAWL_API_URL",
    "EXA_API_KEY", "PARALLEL_API_KEY", "KEENABLE_API_KEY",
    "BRAVE_SEARCH_API_KEY", "PERPLEXITY_API_KEY", "SEARXNG_URL",
    "FAL_KEY", "KREA_API_KEY",
    "ELEVENLABS_API_KEY", "VOICE_TOOLS_OPENAI_KEY", "PORCUPINE_ACCESS_KEY",
    "GITHUB_TOKEN", "GITHUB_MODELS_TOKEN", "GH_TOKEN",
    "GITHUB_APP_ID", "GITHUB_APP_PRIVATE_KEY_PATH", "GITHUB_APP_INSTALLATION_ID",
    "BROWSERBASE_API_KEY", "BROWSERBASE_PROJECT_ID", "BROWSER_USE_API_KEY",
    "HONCHO_API_KEY", "HONCHO_BASE_URL",
    "HINDSIGHT_API_KEY", "HINDSIGHT_API_URL",
    "SUPERMEMORY_API_KEY", "MEM0_API_KEY",
    "OPENVIKING_API_KEY", "OPENVIKING_ENDPOINT",
    "MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET",
    "DAYTONA_API_KEY", "VERCEL_TOKEN", "VERCEL_OIDC_TOKEN",
    "TINKER_API_KEY", "WANDB_API_KEY",
    # Secret managers
    "BWS_ACCESS_TOKEN", "OP_SERVICE_ACCOUNT_TOKEN",
})

# Static Hermes provider/tool/messaging/internal env vars that MUST NOT be placed
# in terminal.env_passthrough (to comply with GHSA-rhgp-j443-p4rf and user privacy).
BLOCKED_PASSTHROUGH_EXACT: frozenset[str] = (KNOWN_HERMES_ENV_VARS - {"OLLAMA_HOST"}) | frozenset({
    "SUDO_PASSWORD",
    "EMAIL_ADDRESS", "EMAIL_PASSWORD", "EMAIL_IMAP_HOST", "EMAIL_IMAP_PORT",
    "EMAIL_SMTP_HOST", "EMAIL_SMTP_PORT", "EMAIL_POLL_INTERVAL",
    "EMAIL_ALLOWED_USERS", "EMAIL_HOME_ADDRESS", "EMAIL_HOME_ADDRESS_NAME",
    "OSC7577_TOKEN",
    "LLM_MODEL",
    "VERTEX_CREDENTIALS_PATH", "GOOGLE_APPLICATION_CREDENTIALS",
    "GATEWAY_ALLOWED_USERS", "GATEWAY_ALLOW_ALL_USERS",
    "MSGRAPH_CLIENT_SECRET", "MSGRAPH_WEBHOOK_CLIENT_STATE",
    "QQ_STT_API_KEY", "QQ_CLIENT_SECRET",
    "FEISHU_ENCRYPT_KEY", "FEISHU_VERIFICATION_TOKEN", "YUANBAO_APP_KEY",
    "BRV_API_KEY", "RETAINDB_API_KEY", "RETAINDB_BASE_URL",
    "TOOL_GATEWAY_USER_TOKEN", "TOOL_GATEWAY_DOMAIN", "TOOL_GATEWAY_SCHEME",
    "COPILOT_GITHUB_TOKEN",
    "WEB_TOOLS_DEBUG", "VISION_TOOLS_DEBUG", "MOA_TOOLS_DEBUG", "IMAGE_TOOLS_DEBUG",
    "RL_API_URL",
})

BLOCKED_PASSTHROUGH_PREFIXES: tuple[str, ...] = (
    "SUDO_",
    "TELEGRAM_",
    "DISCORD_",
    "SLACK_",
    "WHATSAPP_",
    "SIGNAL_",
    "MATRIX_",
    "TEAMS_",
    "FEISHU_",
    "HERMES_",
    "AUXILIARY_",
    "GATEWAY_",
    "ANTIGRAVITY_",
    "JULES_",
    "BROWSER_",
    "BROWSERBASE_",
    "TERMINAL_",
    "CONTEXT_COMPRESSION_",
    "STT_",
)

BLOCKED_PASSTHROUGH_SUFFIXES: tuple[str, ...] = (
    "_BOT_TOKEN",
    "_APP_TOKEN",
)

# Shell env vars that should never be imported automatically into ~/.hermes/.env.
SHELL_IMPORT_EXACT_EXCLUDE: frozenset[str] = frozenset({
    "PATH", "HOME", "USER", "SHELL", "PWD", "OLDPWD", "SHLVL", "LOGNAME",
    "DISPLAY", "LANG", "LANGUAGE", "LC_ALL", "LS_COLORS", "COLORTERM", "TERM",
    "DEBIAN_FRONTEND", "DEBUGINFOD_URLS", "GITHUB_TOKEN_FILE",
    "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "AWS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS",
    "npm_config_cafile", "GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", "PIP_CERT",
    "GOPATH", "GOROOT", "CARGO_HOME", "RUSTUP_HOME", "JAVA_HOME", "FLUTTER_HOME",
    "ANDROID_HOME", "CHROME_EXECUTABLE", "PLAYWRIGHT_BROWSERS_PATH",
    "PIPX_BIN_DIR", "PIPX_HOME", "PYENV_ROOT", "BUN_INSTALL", "NVM_DIR",
    "NVM_CD_FLAGS", "DOTNET_ROOT", "DOTNET_BUNDLE_EXTRACT_BASE_DIR",
    "DOTNET_CLI_TELEMETRY_OPTOUT", "VIRTUAL_ENV", "CONDA_PREFIX", "_",
    "BWS_ACCESS_TOKEN", "OP_SERVICE_ACCOUNT_TOKEN", "OSC7577_TOKEN",
    "HERMES_DASHBOARD_SESSION_TOKEN", "GATEWAY_STATUS_REPORT_URL",
    "HERMES_POOL_CLAIM_SECRET",
})

SHELL_IMPORT_PREFIX_EXCLUDE: tuple[str, ...] = (
    "SSH_", "GPG_", "TERM", "XDG_", "DBUS_", "LC_", "PYTHON", "PIP",
    "NPM_", "NODE_", "NVM_", "CARGO_", "RUSTUP_", "JAVA_", "ANDROID_",
    "GRADLE", "ANTIGRAVITY_", "JULES_", "HERMES_TUI_", "GATEWAY_RELAY_",
    "QT_", "GTK_", "WAYLAND_", "GNOME_", "KDE_",
)

SHELL_IMPORT_PATTERN = re.compile(
    r"^(?:.*_(?:API_KEY|API_TOKEN|ACCESS_TOKEN|SECRET_KEY|WEBHOOK_URL)|SUPABASE_.*|PUBLIC_.*)$"
)

DISCOVERED_NOISE_VARS: frozenset[str] = frozenset({
    "PORT", "HOST", "NODE_ENV", "DEBUG", "LOG_LEVEL", "TZ", "CI",
    "NEXT_TELEMETRY_DISABLED", "VITE_PORT", "ASTRO_TELEMETRY_DISABLED",
})

DISCOVERED_ENV_PATTERN = re.compile(
    r"^(?:.*_(?:API_KEY|API_TOKEN|ACCESS_TOKEN|SECRET_KEY|CLIENT_SECRET|CLIENT_ID|WEBHOOK_URL|WEBHOOK|ENDPOINT)|"
    r"SUPABASE_.*|GOOGLE_PLACE.*|GOOGLE_MAPS.*|PUBLIC_GOOGLE_.*|SEMRUSH_.*|JOBBER_.*|"
    r"STRIPE_.*|SEVALLA_.*|CLOUDFLARE_.*|NOTION_.*|LINEAR_.*|RESEND_.*|TWILIO_.*|"
    r"ZAPIER_.*|PUBLIC_BOOKING_.*|PUBLIC_LEAD_.*)$"
)

DISCOVER_SKIP_DIRS: frozenset[str] = frozenset({
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    ".cache", ".local", ".npm", ".nvm", ".cargo", ".rustup", ".gradle",
    ".android", ".docker", ".vscode-server", ".cursor-server", ".antigravity",
    ".gemini", ".hermes", "dist", "build", ".next", ".astro", "target", "vendor",
})

WINDOWS_PROJECT_DIR_NAMES: frozenset[str] = frozenset({
    "desktop", "documents", "projects", "code", "repos", "dev",
    "github", "workspace", "workspaces", "source", "src",
})

WINDOWS_SYSTEM_USER_DIRS: frozenset[str] = frozenset({
    "public", "default", "default user", "all users", "desktop.ini",
})

# Env var names matching this are treated as secrets and omitted from terminal.client_env_passthrough.
SECRET_NAME_PATTERN = re.compile(
    r"(?:^|_)(?:TOKEN|KEY|SECRET|PASSWORD|PASSWD|AUTH|DSN|WEBHOOK|CREDS|CREDENTIAL|BEARER|COOKIE|PAT|APIKEY)(?:$|_)",
    re.IGNORECASE,
)

# Ordered free-tier keys checklist for ~/.hermes/.env.
FREE_API_CHECKLIST: tuple[tuple[str, str, str], ...] = (
    ("OPENROUTER_API_KEY", "OpenRouter (:free models + openrouter/free auto-router)", "https://openrouter.ai/keys"),
    ("GEMINI_API_KEY", "Google AI Studio / Gemini (generous free tier)", "https://aistudio.google.com/app/apikey"),
    ("GROQ_API_KEY", "Groq Cloud (free fast Llama/Qwen + Whisper STT)", "https://console.groq.com/keys"),
    ("NVIDIA_API_KEY", "NVIDIA NIM (free developer credits)", "https://build.nvidia.com/"),
    ("HF_TOKEN", "Hugging Face Inference Providers (free monthly quota)", "https://huggingface.co/settings/tokens"),
    ("CEREBRAS_API_KEY", "Cerebras Inference (free ultra-fast tier)", "https://cloud.cerebras.ai/"),
    ("SAMBANOVA_API_KEY", "SambaNova Cloud (free tier Llama/Qwen)", "https://cloud.sambanova.ai/apis"),
    ("MISTRAL_API_KEY", "Mistral AI (Experiment free tier)", "https://console.mistral.ai/api-keys/"),
    ("BRAVE_SEARCH_API_KEY", "Brave Search API (free 2,000 queries/month)", "https://brave.com/search/api/"),
    ("TAVILY_API_KEY", "Tavily AI Search (free 1,000 credits/month)", "https://app.tavily.com/home"),
    ("EXA_API_KEY", "Exa AI Search (free credits + keyless fallback)", "https://exa.ai"),
    ("FIRECRAWL_API_KEY", "Firecrawl Web Extract (free starter credits)", "https://firecrawl.dev/"),
)

DEFAULT_OPENROUTER_FREE_MODELS: tuple[str, ...] = (
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "google/gemma-4-31b-it:free",
    "openrouter/free",
)

CHECKLIST_START = "# >>> HERMES-FREE-APIS-CHECKLIST >>>"
CHECKLIST_END = "# <<< HERMES-FREE-APIS-CHECKLIST <<<"

SKILL_DIR_NAME = "env-and-free-apis"

# Well-known custom API prefixes/names for nicer descriptions in generated SKILL.md.
CUSTOM_VAR_DESCRIPTIONS: tuple[tuple[str, str], ...] = (
    ("GOOGLE_PLACES", "Google Places API (business details, live reviews)"),
    ("GOOGLE_PLACE_ID", "Google Business Profile Place ID"),
    ("GOOGLE_MAPS", "Google Maps API"),
    ("SEMRUSH", "Semrush API (SEO, keyword, and competitor analytics)"),
    ("SUPABASE", "Supabase database, auth, and storage API"),
    ("JOBBER", "Jobber field-service CRM API"),
    ("STRIPE", "Stripe payments and billing API"),
    ("SEVALLA", "Sevalla / Kinsta hosting and deployment API"),
    ("CLOUDFLARE", "Cloudflare DNS, Workers, and CDN API"),
    ("NOTION", "Notion workspace API"),
    ("LINEAR", "Linear issue-tracking API"),
    ("TENOR", "Tenor GIF search API"),
    ("RESEND", "Resend transactional email API"),
    ("TWILIO", "Twilio SMS and voice API"),
    ("ZAPIER", "Zapier automation webhook"),
    ("BOOKING_WEBHOOK", "Booking automation webhook endpoint"),
    ("LEAD_ENDPOINT", "Lead submission backend endpoint"),
    ("GA_MEASUREMENT", "Google Analytics measurement ID"),
    ("GTM_", "Google Tag Manager container ID"),
)


# =============================================================================
# YAML Helpers (ruamel.yaml preferred, PyYAML fallback)
# =============================================================================


def _has_ruamel() -> bool:
    try:
        import ruamel.yaml  # noqa: F401
        return True
    except ImportError:
        return False


def _has_pyyaml() -> bool:
    try:
        import yaml  # noqa: F401
        return True
    except ImportError:
        return False


def load_yaml_roundtrip(path: Path) -> tuple[Any, str]:
    """Load YAML preserving comments via ruamel.yaml when available."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if _has_ruamel():
        from ruamel.yaml import YAML

        ry = YAML(typ="rt")
        ry.preserve_quotes = True
        data = ry.load(text) if text.strip() else {}
        if data is None:
            data = {}
        return data, "ruamel"
    if _has_pyyaml():
        import yaml

        data = yaml.safe_load(text) if text.strip() else {}
        if data is None:
            data = {}
        return data, "pyyaml"
    raise RuntimeError(
        "Neither 'ruamel.yaml' nor 'pyyaml' is installed in this Python environment. "
        "Run scripts/hermes-api-setup.sh or install ruamel.yaml."
    )


def save_yaml_roundtrip(path: Path, data: Any, backend: str | None = None) -> None:
    """Atomically write YAML to *path*, preserving comments when loaded with ruamel.yaml."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.tmp.{os.getpid()}"
    use_backend = backend or ("ruamel" if _has_ruamel() else "pyyaml")
    if use_backend == "ruamel" and _has_ruamel():
        from ruamel.yaml import YAML

        ry = YAML(typ="rt")
        ry.preserve_quotes = True
        ry.width = 4096
        with tmp_path.open("w", encoding="utf-8") as fh:
            ry.dump(data, fh)
    else:
        import yaml

        serialized = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False)
        tmp_path.write_text(serialized, encoding="utf-8")
    os.replace(tmp_path, path)


def _to_plain(obj: Any) -> Any:
    """Recursively convert ruamel CommentedMap/Seq into plain Python dicts/lists."""
    if isinstance(obj, dict):
        return {k: _to_plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_plain(v) for v in obj]
    return obj


# =============================================================================
# Secret Hygiene & .env Parsing / Normalization
# =============================================================================


def is_usable_secret(value: str | None) -> bool:
    """Return True if *value* is non-empty and not an obvious placeholder."""
    if value is None:
        return False
    cleaned = value.strip()
    if not cleaned:
        return False
    for pattern in PLACEHOLDER_PATTERNS:
        if pattern.match(cleaned):
            return False
    return True


def _looks_like_openrouter_key(value: str | None) -> bool:
    return bool(value and value.strip().startswith("sk-or-"))


def _looks_like_proxy_gh_token(value: str | None, shell_env: dict[str, str] | None = None) -> bool:
    """Heuristic to avoid capturing ephemeral stand-in tokens when GITHUB_TOKEN_FILE is set."""
    env = shell_env if shell_env is not None else os.environ
    if not value:
        return True
    cleaned = value.strip()
    if env.get("GITHUB_TOKEN_FILE") and cleaned.startswith(("ghs_", "antigravity", "standin")):
        return True
    return False


def _unquote_env_value(raw: str) -> str:
    val = raw.strip()
    if not val:
        return ""
    if (val.startswith('"') and val.endswith('"') and len(val) >= 2) or (
        val.startswith("'") and val.endswith("'") and len(val) >= 2
    ):
        inner = val[1:-1]
        if val[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\n", "\n")
        return inner
    # Strip trailing inline comment when unquoted
    val = re.sub(r"\s+#.*$", "", val).strip()
    return val


def _format_env_line(key: str, value: str) -> str:
    if re.search(r"[\s#\"'$]", value) or not value:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'{key}="{escaped}"'
    return f"{key}={value}"


def is_wsl() -> bool:
    """Return True when running inside Windows Subsystem for Linux (WSL1/WSL2)."""
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    try:
        proc_ver = Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
        return "microsoft" in proc_ver or "wsl" in proc_ver
    except OSError:
        return False


def get_wsl_windows_host_ip() -> str | None:
    """Discover the Windows host IP reachable from WSL2 (for NAT networking mode)."""
    if not is_wsl():
        return None
    try:
        res = subprocess.run(
            ["ip", "route", "show", "default"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        if res.returncode == 0:
            match = re.search(r"\bvia\s+(\d{1,3}(?:\.\d{1,3}){3})\b", res.stdout)
            if match:
                return match.group(1)
    except Exception:
        pass
    try:
        resolv = Path("/etc/resolv.conf").read_text(encoding="utf-8", errors="ignore")
        for line in resolv.splitlines():
            stripped = line.strip()
            if stripped.startswith("nameserver "):
                candidate = stripped.split()[1].strip()
                if re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", candidate) and not candidate.startswith("127."):
                    return candidate
    except OSError:
        pass
    return None


def get_wsl_windows_user_home(mnt_users_dir: Path | None = None) -> Path | None:
    """Resolve the active Windows user profile directory inside WSL (/mnt/c/Users/<user>)."""
    if not is_wsl():
        return None
    try:
        res = subprocess.run(
            ["cmd.exe", "/c", "echo", "%USERPROFILE%"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        raw = res.stdout.strip().splitlines()[0].strip() if res.returncode == 0 and res.stdout.strip() else ""
        if raw and re.match(r"^[A-Za-z]:[\\/]", raw):
            resolved = resolve_import_path(raw)
            if resolved.is_dir():
                return resolved
    except Exception:
        pass

    users_root = mnt_users_dir or Path("/mnt/c/Users")
    if users_root.is_dir():
        try:
            candidates = [
                p
                for p in users_root.iterdir()
                if p.is_dir() and p.name.lower() not in WINDOWS_SYSTEM_USER_DIRS
            ]
            if len(candidates) == 1:
                return candidates[0]
        except OSError:
            pass
    return None


def discover_local_env_files(
    hermes_home: Path,
    *,
    max_files: int = 50,
    linux_home: Path | None = None,
    windows_home: Path | None = None,
) -> list[Path]:
    """Safely discover .env and .env.local project files in WSL home and Windows host folders."""
    hermes_env_resolved = (hermes_home / ".env").resolve()
    found: set[Path] = set()

    def _record(candidate: Path) -> None:
        if len(found) >= max_files:
            return
        try:
            if not candidate.is_file():
                return
            resolved = candidate.resolve()
            if resolved != hermes_env_resolved:
                found.add(resolved)
        except OSError:
            pass

    # 1. Bounded walk (max depth 3) of WSL/Linux home directory
    home_dir = (linux_home or Path.home()).resolve()
    if home_dir.is_dir():
        for root_str, dirs, files in os.walk(home_dir, followlinks=False):
            root_path = Path(root_str)
            try:
                rel_parts = root_path.relative_to(home_dir).parts
            except ValueError:
                rel_parts = ()
            depth = len(rel_parts)
            dirs[:] = [d for d in sorted(dirs) if d not in DISCOVER_SKIP_DIRS]
            if depth >= 3:
                dirs[:] = []
            for fname in sorted(files):
                if fname in (".env", ".env.local"):
                    _record(root_path / fname)
            if len(found) >= max_files:
                break

    # 2. Fast shallow scan (depth <= 2) of selected Windows user profile folders under WSL
    if is_wsl():
        win_home = windows_home if windows_home is not None else get_wsl_windows_user_home()
        if win_home is not None and win_home.is_dir():
            try:
                top_dirs = sorted(win_home.iterdir())
            except OSError:
                top_dirs = []
            for sub in top_dirs:
                if len(found) >= max_files:
                    break
                try:
                    if not sub.is_dir():
                        continue
                except OSError:
                    continue
                low = sub.name.lower()
                if low not in WINDOWS_PROJECT_DIR_NAMES and "murray" not in low and "hermes" not in low:
                    continue
                for fname in (".env", ".env.local"):
                    _record(sub / fname)
                try:
                    children = sorted(sub.iterdir())
                except OSError:
                    children = []
                for child in children:
                    if len(found) >= max_files:
                        break
                    try:
                        if not child.is_dir() or child.name in DISCOVER_SKIP_DIRS:
                            continue
                    except OSError:
                        continue
                    for fname in (".env", ".env.local"):
                        _record(child / fname)

    return sorted(found)[:max_files]


def resolve_import_path(raw: str) -> Path:
    """Resolve an import path, converting Windows drive paths when running inside WSL."""
    cleaned = raw.strip()
    if is_wsl() and re.match(r"^[A-Za-z]:[\\/]", cleaned):
        try:
            res = subprocess.run(
                ["wslpath", "-u", cleaned],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if res.returncode == 0 and res.stdout.strip():
                return Path(res.stdout.strip()).resolve()
        except Exception:
            pass
        drive = cleaned[0].lower()
        rest = cleaned[2:].lstrip("\\/").replace("\\", "/")
        return Path(f"/mnt/{drive}/{rest}").resolve()
    return Path(cleaned).expanduser().resolve()


def parse_dotenv_file(path: Path) -> tuple[dict[str, str], list[str]]:
    """Parse a .env file (handling Windows UTF-8 BOM and CRLF) into (key -> value, raw lines)."""
    if not path.exists():
        return {}, []
    raw_lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    parsed: dict[str, str] = {}
    for line in raw_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export "):].lstrip()
        if "=" not in stripped:
            continue
        key, raw_val = stripped.split("=", 1)
        key = key.strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            continue
        parsed[key] = _unquote_env_value(raw_val)
    return parsed, raw_lines


def _strip_checklist_block(lines: list[str]) -> list[str]:
    out: list[str] = []
    inside = False
    for line in lines:
        if line.strip() == CHECKLIST_START:
            inside = True
            continue
        if line.strip() == CHECKLIST_END:
            inside = False
            continue
        if not inside:
            out.append(line)
    while out and not out[-1].strip():
        out.pop()
    return out


def _render_checklist_block(env_map: dict[str, str]) -> list[str]:
    missing = [
        (var, desc, url)
        for var, desc, url in FREE_API_CHECKLIST
        if not is_usable_secret(env_map.get(var))
    ]
    lines = [
        CHECKLIST_START,
        "# Optional free-tier APIs you can add anytime (uncomment and paste your key):",
    ]
    if not missing:
        lines.append("# All listed free-tier API keys are currently set!")
    else:
        for var, desc, url in missing:
            lines.append(f"# {desc} -> {url}")
            lines.append(f"# {var}=")
    lines.append(CHECKLIST_END)
    return lines


def _should_import_shell_var(name: str, value: str, shell_env: dict[str, str]) -> bool:
    if not is_usable_secret(value):
        return False
    if name in SHELL_IMPORT_EXACT_EXCLUDE or name.startswith(SHELL_IMPORT_PREFIX_EXCLUDE):
        return False
    if name in KNOWN_HERMES_ENV_VARS:
        if name in {"GH_TOKEN", "GITHUB_TOKEN"} and _looks_like_proxy_gh_token(value, shell_env):
            return False
        return True
    return bool(SHELL_IMPORT_PATTERN.match(name))


def _should_import_discovered_var(name: str, value: str, shell_env: dict[str, str]) -> bool:
    if not is_usable_secret(value):
        return False
    upper = name.strip().upper()
    if (
        upper in DISCOVERED_NOISE_VARS
        or upper in SHELL_IMPORT_EXACT_EXCLUDE
        or upper.startswith(SHELL_IMPORT_PREFIX_EXCLUDE)
    ):
        return False
    if upper in KNOWN_HERMES_ENV_VARS:
        if upper in {"GH_TOKEN", "GITHUB_TOKEN"} and _looks_like_proxy_gh_token(value, shell_env):
            return False
        return True
    return bool(DISCOVERED_ENV_PATTERN.match(upper))


@dataclass
class DotenvSyncResult:
    env_map: dict[str, str]
    imported_from_files: dict[str, str] = field(default_factory=dict)
    imported_from_shell: list[str] = field(default_factory=list)
    normalized_aliases: list[tuple[str, str]] = field(default_factory=list)
    rendered_text: str = ""
    changed: bool = False


def sync_and_normalize_dotenv(
    dotenv_path: Path,
    import_env_paths: Iterable[Path] = (),
    *,
    auto_import_env_paths: Iterable[Path] = (),
    import_shell_env: bool = True,
    shell_env: dict[str, str] | None = None,
) -> DotenvSyncResult:
    """Merge extra .env files & shell vars, normalize aliases, and append free checklist."""
    env_source = shell_env if shell_env is not None else dict(os.environ)
    existing_map, raw_lines = parse_dotenv_file(dotenv_path)
    merged: dict[str, str] = {k: v for k, v in existing_map.items() if is_usable_secret(v)}
    added_keys: list[str] = []
    imported_from_files: dict[str, str] = {}
    imported_from_shell: list[str] = []
    normalized_aliases: list[tuple[str, str]] = []

    def _add_if_missing(key: str, val: str) -> bool:
        if is_usable_secret(merged.get(key)) or not is_usable_secret(val):
            return False
        merged[key] = val.strip()
        if key not in added_keys:
            added_keys.append(key)
        return True

    # 1. Import from explicit external .env files
    for ext_path in import_env_paths:
        ext_map, _ = parse_dotenv_file(ext_path)
        for k, v in ext_map.items():
            if _add_if_missing(k, v):
                imported_from_files[k] = str(ext_path)

    # 1b. Import API/service credentials from auto-discovered .env files (skip dev noise)
    for auto_path in auto_import_env_paths:
        ext_map, _ = parse_dotenv_file(auto_path)
        for k, v in ext_map.items():
            if _should_import_discovered_var(k, v, env_source) and _add_if_missing(k, v):
                imported_from_files[k] = str(auto_path)

    # 2. Import matching API vars from shell environment
    if import_shell_env:
        for k in sorted(env_source):
            v = env_source[k]
            if _should_import_shell_var(k, v, env_source) and _add_if_missing(k, v):
                imported_from_shell.append(k)

    # 3. Normalize common aliases
    for alias, canonical in DOTENV_SIMPLE_ALIASES.items():
        if is_usable_secret(merged.get(alias)) and _add_if_missing(canonical, merged[alias]):
            normalized_aliases.append((alias, canonical))

    # GH_TOKEN -> GITHUB_TOKEN (if not a proxy/stand-in token)
    if is_usable_secret(merged.get("GH_TOKEN")) and not _looks_like_proxy_gh_token(
        merged.get("GH_TOKEN"), env_source
    ):
        if _add_if_missing("GITHUB_TOKEN", merged["GH_TOKEN"]):
            normalized_aliases.append(("GH_TOKEN", "GITHUB_TOKEN"))

    # OPENAI_API_KEY -> OPENROUTER_API_KEY when sk-or-..., else VOICE_TOOLS_OPENAI_KEY
    openai_val = merged.get("OPENAI_API_KEY", "")
    if is_usable_secret(openai_val):
        if _looks_like_openrouter_key(openai_val):
            if _add_if_missing("OPENROUTER_API_KEY", openai_val):
                normalized_aliases.append(("OPENAI_API_KEY", "OPENROUTER_API_KEY"))
        elif openai_val.strip().startswith("sk-"):
            if _add_if_missing("VOICE_TOOLS_OPENAI_KEY", openai_val):
                normalized_aliases.append(("OPENAI_API_KEY", "VOICE_TOOLS_OPENAI_KEY"))

    # Render updated .env text preserving existing lines cleanly
    clean_lines = _strip_checklist_block(raw_lines)
    # Remove any keys that were empty/placeholder previously if we now have a real value
    existing_nonempty_keys = {k for k, v in existing_map.items() if is_usable_secret(v)}
    new_lines: list[str] = []
    seen_replaced: set[str] = set()
    for line in clean_lines:
        stripped = line.strip()
        candidate = stripped[len("export "):].lstrip() if stripped.startswith("export ") else stripped
        if not stripped.startswith("#") and "=" in candidate:
            key = candidate.split("=", 1)[0].strip()
            if key in merged and key not in existing_nonempty_keys and key in added_keys:
                new_lines.append(_format_env_line(key, merged[key]))
                seen_replaced.add(key)
                continue
        new_lines.append(line)

    remaining_adds = [k for k in added_keys if k not in seen_replaced]
    if remaining_adds:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        new_lines.append("# Imported / normalized by hermes-api-setup")
        for k in remaining_adds:
            new_lines.append(_format_env_line(k, merged[k]))

    checklist_lines = _render_checklist_block(merged)
    if new_lines:
        final_lines = new_lines + [""] + checklist_lines
    else:
        final_lines = checklist_lines

    rendered_text = "\n".join(final_lines).rstrip() + "\n"
    old_text = dotenv_path.read_text(encoding="utf-8", errors="replace") if dotenv_path.exists() else ""
    changed = rendered_text != old_text

    return DotenvSyncResult(
        env_map=merged,
        imported_from_files=imported_from_files,
        imported_from_shell=imported_from_shell,
        normalized_aliases=normalized_aliases,
        rendered_text=rendered_text,
        changed=changed,
    )


def backup_file_secure(path: Path, timestamp: str) -> Path | None:
    """Copy existing *path* to *path*.bak.<timestamp> with 0600 permissions."""
    if not path.exists():
        return None
    backup_path = path.parent / f"{path.name}.bak.{timestamp}"
    shutil.copy2(path, backup_path)
    _chmod_600(backup_path)
    return backup_path


def _chmod_600(path: Path) -> None:
    if os.name == "posix" and path.exists():
        os.chmod(path, 0o600)


# =============================================================================
# Live Read-Only Endpoint Prober
# =============================================================================


@dataclass
class ProbeReport:
    statuses: dict[str, dict[str, Any]] = field(default_factory=dict)
    openrouter_free_models: list[str] = field(default_factory=lambda: list(DEFAULT_OPENROUTER_FREE_MODELS))
    ollama_models: list[str] = field(default_factory=list)
    ollama_base_url: str = ""
    lmstudio_models: list[str] = field(default_factory=list)
    lmstudio_base_url: str = ""
    github_models_verified: bool = False


def _http_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 4.0,
) -> tuple[int, Any | None, str]:
    req_headers = {"User-Agent": "hermes-api-setup/1.0", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            body = resp.read().decode("utf-8", errors="replace")
            return status, json.loads(body) if body else None, ""
    except urllib.error.HTTPError as exc:
        return exc.code, None, f"HTTP {exc.code}"
    except Exception as exc:
        return 0, None, type(exc).__name__


def _is_non_chat_model(model_id: str) -> bool:
    low = model_id.lower()
    return any(
        tok in low
        for tok in (
            "embed", "bge-", "e5-", "rerank", "whisper", "tts", "moderation",
            "starcoder", "codellama", "codegemma", "santa", "guard", "shield",
            "reward", "parse", "ocr", "canary", "parakeet", "riva",
        )
    )


_is_embedding_model = _is_non_chat_model


def _pick_preferred_model(available: list[str], preferences: tuple[str, ...]) -> str | None:
    cleaned = [m for m in available if m and not _is_non_chat_model(m)]
    if not cleaned:
        return None
    lower_map = {m.lower(): m for m in cleaned}
    for pref in preferences:
        pref_low = pref.lower()
        if pref_low in lower_map:
            return lower_map[pref_low]
        for candidate in cleaned:
            if candidate.lower().startswith(pref_low):
                return candidate
    return cleaned[0]


def select_openrouter_free_models(catalog_payload: dict[str, Any] | None) -> list[str]:
    """Select top 2 live tool-capable :free models (>=131K ctx) + openrouter/free."""
    if not isinstance(catalog_payload, dict) or not isinstance(catalog_payload.get("data"), list):
        return list(DEFAULT_OPENROUTER_FREE_MODELS)

    candidates: list[tuple[int, str]] = []
    has_free_router = False
    preference_hints = (
        "nvidia/nemotron-3-ultra",
        "nvidia/nemotron-3.5-super",
        "meta/muse",
        "google/gemma-4-31b",
        "google/gemma-4-26b",
        "qwen/",
        "deepseek/",
    )

    for item in catalog_payload["data"]:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if mid == "openrouter/free":
            has_free_router = True
            continue
        if not mid.endswith(":free") or mid.startswith("~"):
            continue
        params = item.get("supported_parameters") or []
        ctx = int(item.get("context_length") or 0)
        if "tools" not in params or ctx < 131072:
            continue
        pref_bonus = 0
        for idx, prefix in enumerate(preference_hints):
            if mid.lower().startswith(prefix):
                pref_bonus = (len(preference_hints) - idx) * 1_000_000
                break
        candidates.append((pref_bonus + ctx, mid))

    candidates.sort(key=lambda pair: (-pair[0], pair[1]))
    chosen = [mid for _, mid in candidates[:2]]
    if not chosen:
        chosen = list(DEFAULT_OPENROUTER_FREE_MODELS[:2])
    if has_free_router or "openrouter/free" not in chosen:
        chosen.append("openrouter/free")
    return chosen


def probe_endpoints(env_map: dict[str, str], *, enabled: bool = True, timeout: float = 4.0) -> ProbeReport:
    """Perform read-only GET probes for live model catalogs and local servers (zero token spend)."""
    report = ProbeReport()
    if not enabled:
        return report

    # 1. Public OpenRouter catalog (always useful even without key, and verifies live :free models)
    status, payload, err = _http_get_json("https://openrouter.ai/api/v1/models", timeout=timeout)
    if status == 200 and isinstance(payload, dict):
        report.openrouter_free_models = select_openrouter_free_models(payload)
        report.statuses["openrouter_catalog"] = {
            "ok": True,
            "status_code": status,
            "count": len(payload.get("data") or []),
        }
    else:
        report.statuses["openrouter_catalog"] = {
            "ok": False,
            "status_code": status,
            "error": err or f"HTTP {status}",
        }

    # Check OpenRouter key validity if present
    or_key = env_map.get("OPENROUTER_API_KEY") or (
        env_map.get("OPENAI_API_KEY") if _looks_like_openrouter_key(env_map.get("OPENAI_API_KEY")) else ""
    )
    if is_usable_secret(or_key):
        st, key_info, err = _http_get_json(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {or_key}"},
            timeout=timeout,
        )
        if st == 200 and isinstance(key_info, dict):
            data = key_info.get("data") if isinstance(key_info.get("data"), dict) else {}
            report.statuses["openrouter"] = {
                "ok": True,
                "status_code": st,
                "is_free_tier": data.get("is_free_tier"),
                "limit_remaining": data.get("limit_remaining"),
            }
        else:
            report.statuses["openrouter"] = {"ok": False, "status_code": st, "error": err or f"HTTP {st}"}

    # 2. Anthropic
    ant_key = env_map.get("ANTHROPIC_API_KEY") or env_map.get("ANTHROPIC_TOKEN")
    if is_usable_secret(ant_key):
        base = (env_map.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/")
        st, data, err = _http_get_json(
            f"{base}/v1/models",
            headers={"x-api-key": ant_key, "anthropic-version": "2023-06-01"},
            timeout=timeout,
        )
        models = [m.get("id", "") for m in (data or {}).get("data", []) if isinstance(m, dict)] if st == 200 else []
        report.statuses["anthropic"] = {"ok": st == 200, "status_code": st, "models": models[:10], "error": err}

    # 3. OpenAI direct (only if non-OpenRouter key)
    oai_key = env_map.get("OPENAI_API_KEY", "")
    if is_usable_secret(oai_key) and not _looks_like_openrouter_key(oai_key):
        base = (env_map.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        st, data, err = _http_get_json(
            f"{base}/models",
            headers={"Authorization": f"Bearer {oai_key}"},
            timeout=timeout,
        )
        models = [m.get("id", "") for m in (data or {}).get("data", []) if isinstance(m, dict)] if st == 200 else []
        picked = _pick_preferred_model(models, ("gpt-4.1", "gpt-5", "gpt-4o"))
        report.statuses["openai-direct"] = {
            "ok": st == 200,
            "status_code": st,
            "recommended_model": picked,
            "error": err,
        }

    # 4. Google Gemini
    gem_key = env_map.get("GEMINI_API_KEY") or env_map.get("GOOGLE_API_KEY")
    if is_usable_secret(gem_key):
        st, data, err = _http_get_json(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": gem_key},
            timeout=timeout,
        )
        raw_models = [
            str(m.get("name", "")).removeprefix("models/")
            for m in (data or {}).get("models", [])
            if isinstance(m, dict)
        ] if st == 200 else []
        picked = _pick_preferred_model(raw_models, ("gemini-2.5-flash", "gemini-2.5-pro", "gemini-3-flash"))
        report.statuses["gemini"] = {"ok": st == 200, "status_code": st, "recommended_model": picked, "error": err}

    # 5. OpenAI-compatible Bearer /v1/models providers
    openai_compat_probes: tuple[tuple[str, tuple[str, ...], str, tuple[str, ...]], ...] = (
        ("groq", ("GROQ_API_KEY",), (env_map.get("GROQ_BASE_URL") or "https://api.groq.com/openai/v1").rstrip("/"),
         ("llama-3.3-70b-versatile", "qwen/qwen3-32b", "openai/gpt-oss-120b", "llama-3.1-8b-instant")),
        ("nvidia", ("NVIDIA_API_KEY",), (env_map.get("NVIDIA_BASE_URL") or "https://integrate.api.nvidia.com/v1").rstrip("/"),
         (
             "nvidia/nemotron-3-ultra-550b-a55b",
             "nvidia/nemotron-3.5-super-vl-120b-a12b",
             "nvidia/llama-3.3-nemotron-super-49b-v1",
             "meta/llama-3.3-70b-instruct",
             "qwen/qwen3",
             "deepseek-ai/",
         )),
        ("deepseek", ("DEEPSEEK_API_KEY",), (env_map.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").rstrip("/"),
         ("deepseek-chat", "deepseek-reasoner")),
        ("cerebras", ("CEREBRAS_API_KEY",), "https://api.cerebras.ai/v1",
         ("llama-3.3-70b", "qwen-3-32b", "llama3.1-8b")),
        ("sambanova", ("SAMBANOVA_API_KEY",), "https://api.sambanova.ai/v1",
         ("Meta-Llama-3.3-70B-Instruct", "Qwen3-32B", "DeepSeek-V3-0324")),
        ("mistral", ("MISTRAL_API_KEY",), (env_map.get("MISTRAL_BASE_URL") or "https://api.mistral.ai/v1").rstrip("/"),
         ("mistral-small-latest", "mistral-large-latest", "codestral-latest")),
        ("together", ("TOGETHER_API_KEY",), "https://api.together.xyz/v1",
         ("meta-llama/Llama-3.3-70B-Instruct-Turbo", "Qwen/Qwen2.5-72B-Instruct-Turbo")),
        ("xai", ("XAI_API_KEY",), (env_map.get("XAI_BASE_URL") or "https://api.x.ai/v1").rstrip("/"),
         ("grok-3", "grok-3-mini", "grok-2")),
        ("zai", ("GLM_API_KEY", "ZAI_API_KEY", "Z_AI_API_KEY"),
         (env_map.get("GLM_BASE_URL") or "https://api.z.ai/api/paas/v4").rstrip("/"),
         ("glm-5", "glm-4.5", "glm-4")),
        ("kimi-coding", ("KIMI_API_KEY", "KIMI_CODING_API_KEY"),
         (env_map.get("KIMI_BASE_URL") or "https://api.moonshot.ai/v1").rstrip("/"),
         ("kimi-k2.5", "moonshot-v1-8k")),
    )
    for pid, env_vars, base_url, prefs in openai_compat_probes:
        key = next((env_map.get(v, "") for v in env_vars if is_usable_secret(env_map.get(v))), "")
        if not key:
            continue
        st, data, err = _http_get_json(
            f"{base_url}/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=timeout,
        )
        models = [m.get("id", "") for m in (data or {}).get("data", []) if isinstance(m, dict)] if st == 200 else []
        report.statuses[pid] = {
            "ok": st == 200,
            "status_code": st,
            "recommended_model": _pick_preferred_model(models, prefs),
            "error": err,
        }

    # 6. Hugging Face
    hf_key = env_map.get("HF_TOKEN", "")
    if is_usable_secret(hf_key):
        st, data, err = _http_get_json(
            "https://huggingface.co/api/whoami-v2",
            headers={"Authorization": f"Bearer {hf_key}"},
            timeout=timeout,
        )
        report.statuses["huggingface"] = {"ok": st == 200, "status_code": st, "error": err}

    # 7. GitHub Models (catalog GET check — never sends inference tokens)
    gh_models_key = env_map.get("GITHUB_MODELS_TOKEN", "")
    gh_key = env_map.get("GITHUB_TOKEN", "")
    if is_usable_secret(gh_models_key) or is_usable_secret(gh_key):
        token = gh_models_key if is_usable_secret(gh_models_key) else gh_key
        st, data, err = _http_get_json(
            "https://models.github.ai/catalog/models",
            headers={"Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28"},
            timeout=timeout,
        )
        ok = st == 200
        report.github_models_verified = ok and is_usable_secret(gh_models_key)
        report.statuses["github-models"] = {"ok": ok, "status_code": st, "error": err}

    # 8. Tool, Voice, and Business API Read-Only Probes
    el_key = env_map.get("ELEVENLABS_API_KEY", "")
    if is_usable_secret(el_key):
        st, _, err = _http_get_json(
            "https://api.elevenlabs.io/v1/user",
            headers={"xi-api-key": el_key},
            timeout=timeout,
        )
        report.statuses["elevenlabs"] = {"ok": st == 200, "status_code": st, "error": err}

    brave_key = env_map.get("BRAVE_SEARCH_API_KEY", "")
    if is_usable_secret(brave_key):
        st, _, err = _http_get_json(
            "https://api.search.brave.com/res/v1/web/search?q=hermes&count=1",
            headers={"X-Subscription-Token": brave_key},
            timeout=timeout,
        )
        report.statuses["brave-search"] = {"ok": st == 200, "status_code": st, "error": err}

    fc_key = env_map.get("FIRECRAWL_API_KEY", "")
    if is_usable_secret(fc_key):
        st, _, err = _http_get_json(
            "https://api.firecrawl.dev/v2/team/credit-usage",
            headers={"Authorization": f"Bearer {fc_key}"},
            timeout=timeout,
        )
        report.statuses["firecrawl"] = {"ok": st == 200, "status_code": st, "error": err}

    sb_url = (env_map.get("SUPABASE_URL") or "").strip().rstrip("/")
    sb_key = env_map.get("SUPABASE_SERVICE_ROLE_KEY") or env_map.get("SUPABASE_ANON_KEY") or ""
    if is_usable_secret(sb_url) and is_usable_secret(sb_key) and sb_url.startswith(("http://", "https://")):
        st, _, err = _http_get_json(
            f"{sb_url}/rest/v1/",
            headers={"apikey": sb_key, "Authorization": f"Bearer {sb_key}"},
            timeout=timeout,
        )
        report.statuses["supabase"] = {"ok": st == 200, "status_code": st, "error": err}

    stripe_key = env_map.get("STRIPE_SECRET_KEY") or env_map.get("STRIPE_API_KEY") or ""
    if is_usable_secret(stripe_key):
        st, _, err = _http_get_json(
            "https://api.stripe.com/v1/balance",
            headers={"Authorization": f"Bearer {stripe_key}"},
            timeout=timeout,
        )
        report.statuses["stripe"] = {"ok": st == 200, "status_code": st, "error": err}

    gp_key = env_map.get("GOOGLE_PLACES_API_KEY", "")
    gp_id = (env_map.get("GOOGLE_PLACE_ID") or "").strip()
    if is_usable_secret(gp_key) and is_usable_secret(gp_id):
        st, _, err = _http_get_json(
            f"https://places.googleapis.com/v1/places/{gp_id}",
            headers={"X-Goog-Api-Key": gp_key, "X-Goog-FieldMask": "id"},
            timeout=timeout,
        )
        report.statuses["google-places"] = {"ok": st == 200, "status_code": st, "error": err}

    # 9. Local Ollama (loopback + Windows host IP under WSL2 NAT mode)
    wsl_host_ip = get_wsl_windows_host_ip() if is_wsl() else None
    ollama_candidates: list[str] = []
    if is_usable_secret(env_map.get("OLLAMA_HOST")):
        oh = env_map["OLLAMA_HOST"].strip().rstrip("/")
        if not oh.startswith(("http://", "https://")):
            oh = f"http://{oh}"
        ollama_candidates.append(oh)
    for cand in (
        "http://127.0.0.1:11434",
        f"http://{wsl_host_ip}:11434" if wsl_host_ip else "",
    ):
        if cand and cand not in ollama_candidates:
            ollama_candidates.append(cand)

    for ollama_host in ollama_candidates:
        st, data, _ = _http_get_json(f"{ollama_host}/api/tags", timeout=min(timeout, 2.0))
        if st == 200 and isinstance(data, dict):
            tags = [m.get("name", "") for m in data.get("models") or [] if isinstance(m, dict)]
            usable_tags = [t for t in tags if t and not _is_embedding_model(t)]
            if usable_tags:
                report.ollama_models = usable_tags
                report.ollama_base_url = f"{ollama_host}/v1"
                report.statuses["ollama-local"] = {
                    "ok": True,
                    "status_code": 200,
                    "recommended_model": _pick_preferred_model(
                        usable_tags,
                        ("qwen3", "qwen2.5-coder", "qwen2.5", "glm-4", "gemma4", "gemma3", "llama3.3", "llama3.1", "mistral"),
                    ),
                }
                break

    # 10. Local LM Studio (loopback + Windows host IP under WSL2 NAT mode)
    lm_candidates: list[str] = []
    if is_usable_secret(env_map.get("LM_BASE_URL")):
        lm_candidates.append(env_map["LM_BASE_URL"].strip().rstrip("/"))
    for cand in (
        "http://127.0.0.1:1234/v1",
        f"http://{wsl_host_ip}:1234/v1" if wsl_host_ip else "",
    ):
        if cand and cand not in lm_candidates:
            lm_candidates.append(cand)

    lm_headers = {"Authorization": f"Bearer {env_map['LM_API_KEY']}"} if is_usable_secret(env_map.get("LM_API_KEY")) else None
    for lm_base in lm_candidates:
        st, data, _ = _http_get_json(f"{lm_base}/models", headers=lm_headers, timeout=min(timeout, 2.0))
        if st == 200 and isinstance(data, dict):
            lms = [m.get("id", "") for m in data.get("data") or [] if isinstance(m, dict)]
            usable_lms = [m for m in lms if m and not _is_embedding_model(m)]
            if usable_lms:
                report.lmstudio_models = usable_lms
                report.lmstudio_base_url = lm_base
                report.statuses["lmstudio"] = {"ok": True, "status_code": 200, "recommended_model": usable_lms[0]}
                break

    return report


# =============================================================================
# Passthrough Policy & Auth Store Detection
# =============================================================================


def _read_auth_json_providers(hermes_home: Path) -> set[str]:
    """Detect OAuth/pool providers logged into ~/.hermes/auth.json or ~/.qwen."""
    active: set[str] = set()
    auth_path = hermes_home / "auth.json"
    if auth_path.exists():
        try:
            data = json.loads(auth_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict):
                providers = data.get("providers") if isinstance(data.get("providers"), dict) else data
                if isinstance(providers, dict):
                    for k, v in providers.items():
                        if isinstance(v, dict) and any(
                            v.get(field) for field in ("access_token", "api_key", "refresh_token", "token", "pools")
                        ):
                            active.add(str(k).strip().lower())
                if isinstance(data.get("pools"), dict):
                    for k, entries in data["pools"].items():
                        if entries:
                            active.add(str(k).strip().lower())
        except Exception:
            pass
    qwen_creds = Path.home() / ".qwen" / "oauth_creds.json"
    if qwen_creds.exists():
        active.add("qwen-oauth")
    return active


def _collect_declared_provider_key_envs(config: dict[str, Any]) -> set[str]:
    """Collect every key_env / api_key_env referenced in providers: and fallback_providers:."""
    declared: set[str] = set()
    providers = config.get("providers")
    if isinstance(providers, dict):
        for entry in providers.values():
            if isinstance(entry, dict):
                for field_name in ("key_env", "api_key_env"):
                    val = entry.get(field_name)
                    if isinstance(val, str) and val.strip():
                        declared.add(val.strip().upper())
    fallbacks = config.get("fallback_providers")
    if isinstance(fallbacks, list):
        for entry in fallbacks:
            if isinstance(entry, dict):
                for field_name in ("key_env", "api_key_env"):
                    val = entry.get(field_name)
                    if isinstance(val, str) and val.strip():
                        declared.add(val.strip().upper())
    return declared


def _hermes_repo_blocklist_check(name: str, repo_root: Path | None) -> bool:
    """Consult Hermes's own _is_hermes_provider_credential when running inside repo."""
    if repo_root is None or not (repo_root / "terminal_backends" / "env_passthrough.py").exists():
        return False
    root_str = str(repo_root)
    inserted = False
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
        inserted = True
    try:
        from terminal_backends.env_passthrough import _is_hermes_provider_credential
        return bool(_is_hermes_provider_credential(name))
    except Exception:
        return False
    finally:
        if inserted and root_str in sys.path:
            sys.path.remove(root_str)


def is_blocked_for_passthrough(
    name: str,
    declared_provider_key_envs: set[str],
    repo_root: Path | None = None,
) -> bool:
    """Return True if *name* must NOT be placed in terminal.env_passthrough."""
    upper = name.strip().upper()
    if not upper:
        return True
    if upper in BLOCKED_PASSTHROUGH_EXACT:
        return True
    if upper in {k.upper() for k in declared_provider_key_envs}:
        return True
    if upper.startswith(BLOCKED_PASSTHROUGH_PREFIXES):
        return True
    if upper.endswith(BLOCKED_PASSTHROUGH_SUFFIXES):
        return True
    if _hermes_repo_blocklist_check(upper, repo_root):
        return True
    return False


def is_secret_var_name(name: str) -> bool:
    return bool(SECRET_NAME_PATTERN.search(name.strip()))


# =============================================================================
# Config Builder
# =============================================================================


@dataclass
class ConfigBuildResult:
    config: dict[str, Any]
    primary_provider: str
    primary_model: str
    passthrough_vars: list[str]
    client_passthrough_vars: list[str]
    fallback_chain: list[dict[str, str]]
    active_web_keys: list[str]
    skipped_unverified: list[str] = field(default_factory=list)


_PROBE_KEY_ALIASES: dict[str, str] = {
    "google": "gemini",
    "glm": "zai",
    "kimi": "kimi-coding",
    "openai-api": "openai-direct",
}


def _provider_failed_auth(provider: str, probe: ProbeReport) -> bool:
    """Return True only when a live probe explicitly failed authentication (HTTP 401/403)."""
    p = provider.strip().lower()
    mapped = _PROBE_KEY_ALIASES.get(p, p)
    entry = probe.statuses.get(mapped) or probe.statuses.get(p)
    if not isinstance(entry, dict) or entry.get("ok"):
        return False
    return entry.get("status_code") in (401, 403)


def _provider_has_credentials(
    provider: str,
    env_map: dict[str, str],
    auth_providers: set[str],
    config_providers: dict[str, Any],
    probe: ProbeReport,
    *,
    allow_unverified: bool = False,
) -> bool:
    p = provider.strip().lower()
    if not p or p == "auto":
        return False
    if not allow_unverified and _provider_failed_auth(p, probe):
        return False
    if p in auth_providers:
        return True
    if p == "openrouter":
        return is_usable_secret(env_map.get("OPENROUTER_API_KEY")) or _looks_like_openrouter_key(
            env_map.get("OPENAI_API_KEY")
        )
    if p == "openai-direct":
        oai = env_map.get("OPENAI_API_KEY", "")
        return is_usable_secret(oai) and not _looks_like_openrouter_key(oai)
    if p == "openai-api":
        oai = env_map.get("OPENAI_API_KEY", "")
        return is_usable_secret(oai) and not _looks_like_openrouter_key(oai)
    if p == "anthropic":
        return is_usable_secret(env_map.get("ANTHROPIC_API_KEY")) or is_usable_secret(env_map.get("ANTHROPIC_TOKEN"))
    if p in ("gemini", "google"):
        return is_usable_secret(env_map.get("GEMINI_API_KEY")) or is_usable_secret(env_map.get("GOOGLE_API_KEY"))
    if p == "deepseek":
        return is_usable_secret(env_map.get("DEEPSEEK_API_KEY"))
    if p == "xai":
        return is_usable_secret(env_map.get("XAI_API_KEY"))
    if p in ("zai", "glm"):
        return (
            is_usable_secret(env_map.get("GLM_API_KEY"))
            or is_usable_secret(env_map.get("ZAI_API_KEY"))
            or is_usable_secret(env_map.get("Z_AI_API_KEY"))
        )
    if p in ("kimi-coding", "kimi"):
        return is_usable_secret(env_map.get("KIMI_API_KEY")) or is_usable_secret(env_map.get("KIMI_CODING_API_KEY"))
    if p == "minimax":
        return is_usable_secret(env_map.get("MINIMAX_API_KEY"))
    if p == "minimax-cn":
        return is_usable_secret(env_map.get("MINIMAX_CN_API_KEY"))
    if p == "nvidia":
        return is_usable_secret(env_map.get("NVIDIA_API_KEY"))
    if p == "huggingface":
        return is_usable_secret(env_map.get("HF_TOKEN"))
    if p == "groq":
        return is_usable_secret(env_map.get("GROQ_API_KEY"))
    if p == "cerebras":
        return is_usable_secret(env_map.get("CEREBRAS_API_KEY"))
    if p == "sambanova":
        return is_usable_secret(env_map.get("SAMBANOVA_API_KEY"))
    if p == "mistral":
        return is_usable_secret(env_map.get("MISTRAL_API_KEY"))
    if p == "together":
        return is_usable_secret(env_map.get("TOGETHER_API_KEY"))
    if p == "github-models":
        return is_usable_secret(env_map.get("GITHUB_MODELS_TOKEN")) or is_usable_secret(env_map.get("GITHUB_TOKEN"))
    if p == "ollama-local":
        return bool(probe.ollama_models) or is_usable_secret(env_map.get("OLLAMA_HOST"))
    if p == "lmstudio":
        return bool(probe.lmstudio_models) or is_usable_secret(env_map.get("LM_BASE_URL"))
    if p == "ollama-cloud":
        return is_usable_secret(env_map.get("OLLAMA_API_KEY"))
    if p == "deepinfra":
        return is_usable_secret(env_map.get("DEEPINFRA_API_KEY"))
    if p == "fireworks":
        return is_usable_secret(env_map.get("FIREWORKS_API_KEY"))
    if p in config_providers and isinstance(config_providers[p], dict):
        entry = config_providers[p]
        key_env = entry.get("key_env") or entry.get("api_key_env")
        if isinstance(key_env, str) and is_usable_secret(env_map.get(key_env)):
            return True
        if is_usable_secret(entry.get("api_key")):
            return True
        base_url = str(entry.get("base_url") or "")
        if "127.0.0.1" in base_url or "localhost" in base_url:
            return True
    return False


def _ensure_section(cfg: dict[str, Any], key: str) -> dict[str, Any]:
    val = cfg.get(key)
    if not isinstance(val, dict):
        val = {}
        cfg[key] = val
    return val


def configure_hermes_yaml(
    existing_cfg: Any,
    env_map: dict[str, str],
    probe: ProbeReport,
    *,
    hermes_home: Path,
    repo_root: Path | None = None,
    include_github_models_fallback: bool = False,
    allow_unverified: bool = False,
) -> ConfigBuildResult:
    """Update a Hermes config dict in-place (preserving ruamel comments when present)."""
    cfg = existing_cfg if isinstance(existing_cfg, dict) else {}
    auth_providers = _read_auth_json_providers(hermes_home)

    # 1. Custom Named Providers (only key_env, never inline api_key)
    providers = _ensure_section(cfg, "providers")

    def _merge_provider(pid: str, base_url: str, key_env: str | None = None, extra: dict[str, Any] | None = None) -> None:
        entry = providers.get(pid)
        if not isinstance(entry, dict):
            entry = {}
            providers[pid] = entry
        entry.setdefault("base_url", base_url)
        if not entry.get("base_url"):
            entry["base_url"] = base_url
        if key_env:
            entry["key_env"] = key_env
        if extra:
            for ek, ev in extra.items():
                entry.setdefault(ek, ev)

    if is_usable_secret(env_map.get("GROQ_API_KEY")) and (allow_unverified or not _provider_failed_auth("groq", probe)):
        _merge_provider(
            "groq",
            (env_map.get("GROQ_BASE_URL") or "https://api.groq.com/openai/v1").rstrip("/"),
            "GROQ_API_KEY",
        )
    if (
        is_usable_secret(env_map.get("OPENAI_API_KEY"))
        and not _looks_like_openrouter_key(env_map.get("OPENAI_API_KEY"))
        and (allow_unverified or not _provider_failed_auth("openai-direct", probe))
    ):
        _merge_provider(
            "openai-direct",
            (env_map.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/"),
            "OPENAI_API_KEY",
        )
    if is_usable_secret(env_map.get("CEREBRAS_API_KEY")) and (allow_unverified or not _provider_failed_auth("cerebras", probe)):
        _merge_provider("cerebras", "https://api.cerebras.ai/v1", "CEREBRAS_API_KEY")
    if is_usable_secret(env_map.get("SAMBANOVA_API_KEY")) and (allow_unverified or not _provider_failed_auth("sambanova", probe)):
        _merge_provider("sambanova", "https://api.sambanova.ai/v1", "SAMBANOVA_API_KEY")
    if is_usable_secret(env_map.get("MISTRAL_API_KEY")) and (allow_unverified or not _provider_failed_auth("mistral", probe)):
        _merge_provider(
            "mistral",
            (env_map.get("MISTRAL_BASE_URL") or "https://api.mistral.ai/v1").rstrip("/"),
            "MISTRAL_API_KEY",
        )
    if is_usable_secret(env_map.get("TOGETHER_API_KEY")) and (allow_unverified or not _provider_failed_auth("together", probe)):
        _merge_provider("together", "https://api.together.xyz/v1", "TOGETHER_API_KEY")

    gh_models_env = (
        "GITHUB_MODELS_TOKEN"
        if is_usable_secret(env_map.get("GITHUB_MODELS_TOKEN"))
        else ("GITHUB_TOKEN" if is_usable_secret(env_map.get("GITHUB_TOKEN")) else None)
    )
    if gh_models_env and (allow_unverified or not _provider_failed_auth("github-models", probe)):
        _merge_provider("github-models", "https://models.github.ai/inference", gh_models_env)

    if probe.ollama_models or is_usable_secret(env_map.get("OLLAMA_HOST")):
        ollama_url = probe.ollama_base_url or (
            env_map.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/") + "/v1"
        )
        if not ollama_url.startswith(("http://", "https://")):
            ollama_url = f"http://{ollama_url}"
        _merge_provider("ollama-local", ollama_url, None, {"request_timeout_seconds": 300})

    if probe.lmstudio_base_url and not any(
        host in probe.lmstudio_base_url for host in ("127.0.0.1", "localhost")
    ):
        lm_key_env = "LM_API_KEY" if is_usable_secret(env_map.get("LM_API_KEY")) else None
        _merge_provider("lmstudio", probe.lmstudio_base_url, lm_key_env)

    # Track any keys that failed explicit auth (HTTP 401/403)
    skipped_unverified: list[str] = []
    if not allow_unverified:
        skipped_unverified = sorted(
            k
            for k, st in probe.statuses.items()
            if isinstance(st, dict)
            and not st.get("ok")
            and st.get("status_code") in (401, 403)
            and (
                k != "github-models"
                or is_usable_secret(env_map.get("GITHUB_MODELS_TOKEN"))
                or include_github_models_fallback
            )
        )

    # 2. Primary model verification / selection
    raw_model = cfg.get("model")
    if not isinstance(raw_model, dict):
        model_str = str(raw_model or "").strip()
        raw_model = {"default": model_str} if model_str else {}
        cfg["model"] = raw_model

    existing_prov = str(raw_model.get("provider") or "").strip()
    existing_model = str(raw_model.get("default") or raw_model.get("model") or "").strip()

    def _recommended_model(pid: str) -> str:
        st = probe.statuses.get(pid) or {}
        if st.get("recommended_model"):
            return str(st["recommended_model"])
        defaults = {
            "anthropic": "claude-sonnet-4-6",
            "openai-direct": "gpt-4.1",
            "openai-api": "gpt-4.1",
            "openai-codex": "gpt-5.3-codex",
            "nous": "nousresearch/hermes-4-405b",
            "openrouter": "anthropic/claude-opus-4.6",
            "gemini": "gemini-2.5-flash",
            "deepseek": "deepseek-chat",
            "groq": "llama-3.3-70b-versatile",
            "nvidia": "nvidia/nemotron-3-ultra-550b-a55b",
            "huggingface": "Qwen/Qwen3.5-72B-Instruct",
            "cerebras": "llama-3.3-70b",
            "sambanova": "Meta-Llama-3.3-70B-Instruct",
            "mistral": "mistral-small-latest",
            "together": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
            "github-models": "openai/gpt-4.1",
            "ollama-local": probe.ollama_models[0] if probe.ollama_models else "qwen3:8b",
            "lmstudio": probe.lmstudio_models[0] if probe.lmstudio_models else "local-model",
        }
        return defaults.get(pid, "openrouter/free")

    # Determine if existing primary works as-is
    keep_existing_primary = False
    if existing_prov and existing_prov.lower() != "auto":
        keep_existing_primary = _provider_has_credentials(
            existing_prov,
            env_map,
            auth_providers,
            providers,
            probe,
            allow_unverified=allow_unverified,
        ) and bool(existing_model)
    elif existing_model:
        # "auto" (or omitted provider) with an OpenRouter-style slug only works when OpenRouter or Nous is available
        if "/" in existing_model:
            keep_existing_primary = (
                _provider_has_credentials(
                    "openrouter", env_map, auth_providers, providers, probe, allow_unverified=allow_unverified
                )
                or "nous" in auth_providers
            )
        elif existing_model.startswith("claude-"):
            keep_existing_primary = _provider_has_credentials(
                "anthropic", env_map, auth_providers, providers, probe, allow_unverified=allow_unverified
            )
        elif existing_model.startswith("gemini-"):
            keep_existing_primary = _provider_has_credentials(
                "gemini", env_map, auth_providers, providers, probe, allow_unverified=allow_unverified
            )

    if keep_existing_primary:
        primary_provider = existing_prov or "auto"
        primary_model = existing_model
    else:
        priority_order = (
            "anthropic",
            "openai-direct",
            "openai-codex",
            "openrouter",
            "nous",
            "gemini",
            "deepseek",
            "groq",
            "nvidia",
            "huggingface",
            "cerebras",
            "sambanova",
            "mistral",
            "together",
            "ollama-local",
            "lmstudio",
        )
        chosen_prov = next(
            (
                p
                for p in priority_order
                if _provider_has_credentials(
                    p, env_map, auth_providers, providers, probe, allow_unverified=allow_unverified
                )
            ),
            "openrouter",
        )
        primary_provider = chosen_prov
        primary_model = _recommended_model(chosen_prov)
        raw_model["provider"] = primary_provider
        raw_model["default"] = primary_model

    # Normalize stale base_url on model when not openrouter/custom
    if primary_provider in ("anthropic", "gemini", "groq", "openai-direct", "ollama-local"):
        if str(raw_model.get("base_url") or "").startswith("https://openrouter.ai"):
            raw_model.pop("base_url", None)

    # 3. Ordered Multi-Tier fallback_providers Chain
    candidate_fallbacks: list[tuple[str, str]] = []

    # Tier 1: Keyed frontier backups
    frontier_candidates: tuple[tuple[str, str], ...] = (
        ("anthropic", "claude-sonnet-4-6"),
        ("openai-direct", (probe.statuses.get("openai-direct") or {}).get("recommended_model") or "gpt-4.1"),
        ("openrouter", "anthropic/claude-sonnet-4.6"),
        ("deepseek", (probe.statuses.get("deepseek") or {}).get("recommended_model") or "deepseek-chat"),
        ("xai", (probe.statuses.get("xai") or {}).get("recommended_model") or "grok-3"),
        ("zai", (probe.statuses.get("zai") or {}).get("recommended_model") or "glm-5"),
        ("kimi-coding", (probe.statuses.get("kimi-coding") or {}).get("recommended_model") or "kimi-k2.5"),
        ("minimax", "MiniMax-M2.5"),
    )
    for pid, mod in frontier_candidates:
        if _provider_has_credentials(pid, env_map, auth_providers, providers, probe, allow_unverified=allow_unverified):
            candidate_fallbacks.append((pid, mod))

    # Tier 2: Free-tier / direct cloud providers when keyed
    free_cloud_candidates: tuple[tuple[str, str], ...] = (
        ("gemini", (probe.statuses.get("gemini") or {}).get("recommended_model") or "gemini-2.5-flash"),
        ("groq", (probe.statuses.get("groq") or {}).get("recommended_model") or "llama-3.3-70b-versatile"),
        ("cerebras", (probe.statuses.get("cerebras") or {}).get("recommended_model") or "llama-3.3-70b"),
        ("sambanova", (probe.statuses.get("sambanova") or {}).get("recommended_model") or "Meta-Llama-3.3-70B-Instruct"),
        ("mistral", (probe.statuses.get("mistral") or {}).get("recommended_model") or "mistral-small-latest"),
        ("nvidia", (probe.statuses.get("nvidia") or {}).get("recommended_model") or "nvidia/nemotron-3-ultra-550b-a55b"),
        ("huggingface", "Qwen/Qwen3.5-72B-Instruct"),
    )
    for pid, mod in free_cloud_candidates:
        if _provider_has_credentials(pid, env_map, auth_providers, providers, probe, allow_unverified=allow_unverified):
            candidate_fallbacks.append((pid, mod))

    # GitHub Models fallback only when explicitly verified via GITHUB_MODELS_TOKEN or flag
    if (
        is_usable_secret(env_map.get("GITHUB_MODELS_TOKEN"))
        or (include_github_models_fallback and is_usable_secret(env_map.get("GITHUB_TOKEN")))
    ) and (allow_unverified or not _provider_failed_auth("github-models", probe)):
        candidate_fallbacks.append(("github-models", "openai/gpt-4.1"))

    # Tier 3: OpenRouter :free failover rungs (works even with $0 credit balance)
    if _provider_has_credentials("openrouter", env_map, auth_providers, providers, probe, allow_unverified=allow_unverified):
        for free_mod in probe.openrouter_free_models:
            candidate_fallbacks.append(("openrouter", free_mod))

    # Tier 4: Local zero-cost offline rungs
    if probe.ollama_models or "ollama-local" in providers:
        ollama_mod = (probe.statuses.get("ollama-local") or {}).get("recommended_model") or (
            probe.ollama_models[0] if probe.ollama_models else "qwen3:8b"
        )
        candidate_fallbacks.append(("ollama-local", ollama_mod))
    if probe.lmstudio_models:
        lm_mod = (probe.statuses.get("lmstudio") or {}).get("recommended_model") or probe.lmstudio_models[0]
        candidate_fallbacks.append(("lmstudio", lm_mod))

    # Preserve any custom existing fallback entries that still have valid credentials
    existing_fallbacks = cfg.get("fallback_providers")
    if isinstance(existing_fallbacks, list):
        for entry in existing_fallbacks:
            if isinstance(entry, dict):
                ep = str(entry.get("provider") or "").strip()
                em = str(entry.get("model") or "").strip()
                if ep and em and _provider_has_credentials(
                    ep, env_map, auth_providers, providers, probe, allow_unverified=allow_unverified
                ):
                    candidate_fallbacks.append((ep, em))

    # Deduplicate and exclude primary
    primary_norm_prov = "openrouter" if primary_provider == "auto" and "/" in primary_model else primary_provider.lower()
    primary_key = (primary_norm_prov, primary_model.lower())
    seen_fb: set[tuple[str, str]] = {primary_key}
    fallback_chain: list[dict[str, str]] = []
    for pid, mod in candidate_fallbacks:
        ident = (pid.strip().lower(), mod.strip().lower())
        if not pid.strip() or not mod.strip() or ident in seen_fb:
            continue
        seen_fb.add(ident)
        fallback_chain.append({"provider": pid, "model": mod})

    cfg["fallback_providers"] = fallback_chain

    # 4. Agent auto-recovery cycles
    agent_cfg = _ensure_section(cfg, "agent")
    if agent_cfg.get("auto_recovery_cycles") is None:
        agent_cfg["auto_recovery_cycles"] = 5
    elif isinstance(agent_cfg.get("auto_recovery_cycles"), int) and 0 < agent_cfg["auto_recovery_cycles"] < 5:
        agent_cfg["auto_recovery_cycles"] = 5

    # 5. Web, TTS, STT, Image Gen
    web_cfg = _ensure_section(cfg, "web")
    web_cfg.setdefault("backend", "")
    web_cfg.setdefault("keyless_fallback", True)
    web_cfg.setdefault("keyless_rescue", True)
    web_probe_map = {"BRAVE_SEARCH_API_KEY": "brave-search", "FIRECRAWL_API_KEY": "firecrawl"}
    active_web_keys = [
        k for k in (
            "FIRECRAWL_API_KEY", "EXA_API_KEY", "TAVILY_API_KEY",
            "PARALLEL_API_KEY", "BRAVE_SEARCH_API_KEY", "PERPLEXITY_API_KEY",
            "KEENABLE_API_KEY", "SEARXNG_URL",
        )
        if is_usable_secret(env_map.get(k))
        and (allow_unverified or not (k in web_probe_map and _provider_failed_auth(web_probe_map[k], probe)))
    ]

    tts_cfg = _ensure_section(cfg, "tts")
    eleven_ok = is_usable_secret(env_map.get("ELEVENLABS_API_KEY")) and (
        allow_unverified or not _provider_failed_auth("elevenlabs", probe)
    )
    if not str(tts_cfg.get("provider") or "").strip():
        tts_cfg["provider"] = "elevenlabs" if eleven_ok else "edge"
    elif tts_cfg.get("provider") == "elevenlabs" and not eleven_ok and _provider_failed_auth("elevenlabs", probe):
        tts_cfg["provider"] = "edge"

    stt_cfg = _ensure_section(cfg, "stt")
    stt_cfg["enabled"] = True
    groq_stt_ok = is_usable_secret(env_map.get("GROQ_API_KEY")) and (
        allow_unverified or not _provider_failed_auth("groq", probe)
    )
    if not str(stt_cfg.get("provider") or "").strip() and groq_stt_ok:
        stt_cfg["provider"] = "groq"
    elif stt_cfg.get("provider") == "groq" and not groq_stt_ok and _provider_failed_auth("groq", probe):
        stt_cfg.pop("provider", None)
    stt_local = _ensure_section(stt_cfg, "local")
    stt_local.setdefault("model", "base")

    image_cfg = _ensure_section(cfg, "image_gen")
    if not str(image_cfg.get("provider") or "").strip() and not is_usable_secret(env_map.get("FAL_KEY")):
        if _provider_has_credentials(
            "openrouter", env_map, auth_providers, providers, probe, allow_unverified=allow_unverified
        ):
            image_cfg["provider"] = "openrouter"
        elif is_usable_secret(env_map.get("DEEPINFRA_API_KEY")):
            image_cfg["provider"] = "deepinfra"
        elif _provider_has_credentials(
            "openai-direct", env_map, auth_providers, providers, probe, allow_unverified=allow_unverified
        ):
            image_cfg["provider"] = "openai"

    # 6. terminal.env_passthrough & terminal.client_env_passthrough
    declared_key_envs = _collect_declared_provider_key_envs(cfg)
    terminal_cfg = _ensure_section(cfg, "terminal")
    existing_pt = [str(x).strip() for x in (terminal_cfg.get("env_passthrough") or []) if isinstance(x, str) and x.strip()]
    existing_client_pt = [
        str(x).strip() for x in (terminal_cfg.get("client_env_passthrough") or []) if isinstance(x, str) and x.strip()
    ]

    custom_env_vars = {
        k for k, v in env_map.items()
        if is_usable_secret(v) and not is_blocked_for_passthrough(k, declared_key_envs, repo_root=repo_root)
    }
    clean_existing_pt = {
        k for k in existing_pt
        if not is_blocked_for_passthrough(k, declared_key_envs, repo_root=repo_root)
    }
    passthrough_vars = sorted(custom_env_vars | clean_existing_pt)
    terminal_cfg["env_passthrough"] = passthrough_vars

    non_secret_custom = {k for k in custom_env_vars if not is_secret_var_name(k)}
    clean_existing_client_pt = {
        k for k in existing_client_pt
        if not is_blocked_for_passthrough(k, declared_key_envs, repo_root=repo_root) and not is_secret_var_name(k)
    }
    client_passthrough_vars = sorted(non_secret_custom | clean_existing_client_pt)
    terminal_cfg["client_env_passthrough"] = client_passthrough_vars

    return ConfigBuildResult(
        config=cfg,
        primary_provider=primary_provider,
        primary_model=primary_model,
        passthrough_vars=passthrough_vars,
        client_passthrough_vars=client_passthrough_vars,
        fallback_chain=fallback_chain,
        active_web_keys=active_web_keys,
        skipped_unverified=skipped_unverified,
    )


# =============================================================================
# Generated SKILL.md (Custom .env APIs + 15 Zero-Key Free Public APIs)
# =============================================================================


def _describe_custom_var(name: str) -> str:
    upper = name.upper()
    for token, desc in CUSTOM_VAR_DESCRIPTIONS:
        if token in upper:
            return desc
    if upper.endswith("_WEBHOOK_URL") or "WEBHOOK" in upper:
        return "Custom webhook endpoint"
    if upper.endswith("_URL") or upper.endswith("_ENDPOINT"):
        return "Custom service endpoint URL"
    if is_secret_var_name(upper):
        return "Custom external API credential"
    return "Custom environment configuration value"


def render_skill_markdown(passthrough_vars: list[str]) -> str:
    """Render $HERMES_HOME/skills/env-and-free-apis/SKILL.md following skills/AGENTS.md."""
    lines: list[str] = [
        "---",
        "name: env-and-free-apis",
        'description: "Use configured .env API keys and zero-key free public APIs."',
        "version: 1.0.0",
        'author: "Eric Murray, Hermes Agent"',
        "metadata:",
        "  hermes:",
        "    tags: [apis, env, free-apis, integration]",
        "    category: productivity",
    ]
    if passthrough_vars:
        lines.append("required_environment_variables:")
        for var in passthrough_vars:
            lines.append(f"  - name: {var}")
            lines.append(f'    prompt: "Value for {var}"')
    lines.extend([
        "---",
        "",
        "# Env and Free APIs Skill",
        "",
        "Access custom business API keys configured in `~/.hermes/.env` alongside 15 zero-key free public APIs from `terminal` and `execute_code`. Built-in LLM, search, and voice keys stay in the main Hermes runtime and are never exposed here.",
        "",
        "## When to Use",
        "",
        "- Calling custom business, CRM, SEO, database, or webhook APIs stored in `~/.hermes/.env`.",
        "- Needing reliable zero-cost fallbacks for web extraction, weather, geocoding, routing, DNS, currency FX, or package metadata.",
        "- Running offline-resilient HTTP integrations via `execute_code` or `terminal` when paid search quotas run low.",
        "",
        "## Prerequisites",
        "",
        "- Custom API variables listed below are already registered in `terminal.env_passthrough` inside `~/.hermes/config.yaml`.",
        "- Loading this skill with `skill_view` also registers `required_environment_variables` for the current session.",
        "- Built-in Hermes web search and extraction remain available directly through `web_search` and `web_extract`.",
        "",
    ])

    if passthrough_vars:
        lines.extend([
            "## Configured Custom .env Variables",
            "",
            "| Variable | Purpose | Availability |",
            "| --- | --- | --- |",
        ])
        for var in passthrough_vars:
            lines.append(f"| `{var}` | {_describe_custom_var(var)} | Passed into `terminal` & `execute_code` |")
        lines.append("")
    else:
        lines.extend([
            "## Configured Custom .env Variables",
            "",
            "No custom non-Hermes API variables are currently configured in `~/.hermes/.env`. Add custom `*_API_KEY` or webhook variables to `~/.hermes/.env` and re-run `scripts/hermes-api-setup.sh`.",
            "",
        ])

    lines.extend([
        "## How to Run",
        "",
        "Reference environment variables by name inside `terminal` or `execute_code` without ever printing secret values:",
        "",
        "```python",
        "import os, urllib.request, json",
        "# Example: read a custom passthrough key safely inside execute_code",
        'api_key = os.environ.get("GOOGLE_PLACES_API_KEY", "")',
        "```",
        "",
        "## Quick Reference",
        "",
        "### 15 Zero-Key Free Public APIs",
        "",
        "1. **Jina Reader & Search** — Free Markdown page extraction and search fallback:",
        "   `curl -fsSL \"https://r.jina.ai/https://example.com\"` and `curl -fsSL \"https://s.jina.ai/garage+door+maintenance\"`",
        "2. **Open-Meteo** — Weather forecasts and historical climate (no key):",
        "   `curl -fsSL \"https://api.open-meteo.com/v1/forecast?latitude=42.6&longitude=-71.36&current_weather=true\"`",
        "3. **OpenStreetMap Nominatim** — Geocoding & reverse geocoding (set a descriptive `User-Agent`):",
        "   `curl -fsSL -A \"hermes-agent/1.0\" \"https://nominatim.openstreetmap.org/search?q=Chelmsford,MA&format=json&limit=3\"`",
        "4. **US Census Geocoder & NWS Weather** — US address matching, FIPS tracts, and weather alerts:",
        "   `curl -fsSL \"https://geocoding.geo.census.gov/geocoder/locations/onelineaddress?address=1+Main+St+Boston+MA&benchmark=Public_AR_Current&format=json\"` and `curl -fsSL -A \"hermes-agent/1.0\" \"https://api.weather.gov/alerts/active?area=MA\"`",
        "5. **OSRM Public Routing** — Driving distance and travel time between coordinates:",
        "   `curl -fsSL \"https://router.project-osrm.org/route/v1/driving/-71.3673,42.5998;-71.0589,42.3601?overview=false\"`",
        "6. **Wikipedia REST** — Structured encyclopedic page summaries:",
        "   `curl -fsSL -A \"hermes-agent/1.0\" \"https://en.wikipedia.org/api/rest_v1/page/summary/Garage_door\"`",
        "7. **Hacker News Algolia** — Fast tech discussion search:",
        "   `curl -fsSL \"https://hn.algolia.com/api/v1/search?query=hermes+agent&hitsPerPage=5\"`",
        "8. **OpenAlex** — Open scholarly papers, authors, and citation counts:",
        "   `curl -fsSL \"https://api.openalex.org/works?search=large+language+models&per-page=5\"`",
        "9. **Wayback Machine Availability & CDX** — Check archived snapshots of any URL:",
        "   `curl -fsSL \"https://archive.org/wayback/available?url=https://example.com\"`",
        "10. **Frankfurter FX** — European Central Bank daily currency exchange rates:",
        "    `curl -fsSL \"https://api.frankfurter.dev/v1/latest?base=USD&symbols=EUR,GBP,CAD\"`",
        "11. **Coinbase Public Spot** — Real-time cryptocurrency spot prices:",
        "    `curl -fsSL \"https://api.coinbase.com/v2/prices/BTC-USD/spot\"`",
        "12. **Nager.Date Public Holidays** — Public holidays by country code and year:",
        "    `curl -fsSL \"https://date.nager.at/api/v3/NextPublicHolidays/US\"`",
        "13. **IP & DNS-over-HTTPS JSON** — IP geolocation and Cloudflare DoH lookups:",
        "    `curl -fsSL \"https://ipwho.is/\"` and `curl -fsSL -H \"Accept: application/dns-json\" \"https://cloudflare-dns.com/dns-query?name=example.com&type=A\"`",
        "14. **Package & Repo Metadata** — Live PyPI, npm, and GitHub public repo metadata:",
        "    `curl -fsSL \"https://pypi.org/pypi/httpx/json\"`, `curl -fsSL \"https://registry.npmjs.org/astro/latest\"`, `curl -fsSL \"https://api.github.com/repos/NousResearch/hermes-agent\"`",
        "15. **Pollinations Free Image Generation** — Zero-key image generation fallback:",
        "    `curl -fsSL \"https://image.pollinations.ai/prompt/minimalist%20blue%20garage%20door%20blueprint\" -o \"${TMPDIR:-/tmp}/preview.jpg\"`",
        "",
        "## Procedure",
        "",
        "1. Use `web_search` and `web_extract` first for general web queries (Hermes routes automatically across keyed backends and the keyless free tier).",
        "2. For domain-specific APIs configured in `~/.hermes/.env`, run a short script via `execute_code` reading `os.environ[\"<VAR>\"]`.",
        "3. Fall back to the 15 zero-key endpoints above via `terminal` or `execute_code` whenever paid APIs are unneeded or rate-limited.",
        "",
        "## Pitfalls",
        "",
        "- Never print, echo, or return raw API key values in tool output or markdown replies.",
        "- Always set a descriptive `User-Agent` header when calling OpenStreetMap Nominatim, Wikipedia, or `api.weather.gov`.",
        "- Never expect Hermes-managed LLM/provider keys (`OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`, etc.) inside `execute_code` — those are intentionally scrubbed by security policy.",
        "",
        "## Verification",
        "",
        "- Confirm custom passthrough variables resolve in `execute_code` using `bool(os.environ.get(\"<VAR>\"))`.",
        "- Confirm zero-key endpoints return HTTP 200 using `curl -fsSI` or a small `urllib.request` probe.",
        "",
    ])
    return "\n".join(lines)


# =============================================================================
# Optional Extras Installer
# =============================================================================


def install_matching_extras(
    env_map: dict[str, str],
    hermes_home: Path,
    repo_root: Path | None = None,
) -> list[str]:
    """Install missing Hermes optional extras matching configured keys + free defaults."""
    candidates: list[Path] = [
        hermes_home / "hermes-agent" / ".venv" / "bin" / "python",
        hermes_home / "hermes-agent" / ".venv" / "Scripts" / "python.exe",
    ]
    if repo_root is not None:
        candidates.extend([
            repo_root / ".venv" / "bin" / "python",
            repo_root / ".venv" / "Scripts" / "python.exe",
        ])
    venv_python = next((p for p in candidates if p.exists()), None)
    if venv_python is None:
        return []

    extra_checks: list[tuple[str, str, bool]] = [
        ("ddgs", "ddgs", True),
        ("edge-tts", "edge_tts", True),
        ("anthropic", "anthropic", is_usable_secret(env_map.get("ANTHROPIC_API_KEY")) or is_usable_secret(env_map.get("ANTHROPIC_TOKEN"))),
        ("exa", "exa_py", is_usable_secret(env_map.get("EXA_API_KEY"))),
        ("firecrawl", "firecrawl", is_usable_secret(env_map.get("FIRECRAWL_API_KEY"))),
        ("parallel-web", "parallel", is_usable_secret(env_map.get("PARALLEL_API_KEY"))),
        ("fal", "fal_client", is_usable_secret(env_map.get("FAL_KEY"))),
        ("tts-premium", "elevenlabs", is_usable_secret(env_map.get("ELEVENLABS_API_KEY"))),
    ]

    needed_extras: list[str] = []
    for extra_name, mod_name, wanted in extra_checks:
        if not wanted:
            continue
        chk = subprocess.run(
            [str(venv_python), "-c", f"import {mod_name}"],
            capture_output=True,
            text=True,
        )
        if chk.returncode != 0:
            needed_extras.append(extra_name)

    if not needed_extras:
        return []

    hermes_bin = shutil.which("hermes")
    if hermes_bin:
        installed: list[str] = []
        for extra in needed_extras:
            res = subprocess.run([hermes_bin, "pm", "install", extra], capture_output=True, text=True)
            if res.returncode == 0:
                installed.append(extra)
        if installed:
            return installed

    # Fallback: uv pip install / pip install into the detected venv
    install_target = str(repo_root) if repo_root and (repo_root / "pyproject.toml").exists() else str(hermes_home / "hermes-agent")
    if not (Path(install_target) / "pyproject.toml").exists():
        return []

    spec = f"{install_target}[{','.join(needed_extras)}]"
    uv_bin = shutil.which("uv")
    if uv_bin:
        res = subprocess.run([uv_bin, "pip", "install", "--python", str(venv_python), "-e", spec], capture_output=True, text=True)
        if res.returncode == 0:
            return needed_extras
    res = subprocess.run([str(venv_python), "-m", "pip", "install", "-e", spec], capture_output=True, text=True)
    return needed_extras if res.returncode == 0 else []


# =============================================================================
# Live Fallback Verification & Pruning
# =============================================================================


def _parse_fallback_check_json(raw_text: str) -> dict[str, Any] | None:
    """Extract JSON payload from `hermes fallback check --live --json` output."""
    if not raw_text:
        return None
    start = raw_text.find("{")
    end = raw_text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(raw_text[start : end + 1])
    except Exception:
        return None
    if not isinstance(parsed, dict) or not isinstance(parsed.get("results"), list):
        return None
    return parsed


def _is_acceptable_live_result(entry: dict[str, Any]) -> bool:
    """Return True when a fallback check route is live-usable."""
    if entry.get("ready") is True:
        return True
    status = str(entry.get("status") or "").strip().lower()
    if status != "model_mismatch":
        return False
    provider = str(entry.get("provider") or "").strip().lower()
    requested = str(entry.get("model") or "").strip()
    returned = str(entry.get("model_returned") or "").strip()
    if not returned:
        return False
    req_low = requested.lower()
    ret_low = returned.lower()
    if provider == "openrouter" and req_low in ("openrouter/free", "openrouter/auto"):
        return True
    if ret_low.endswith("/" + req_low):
        return True
    req_prefix = req_low.split("/", 1)[0]
    if ret_low.startswith("private/") and req_prefix and req_prefix in ret_low:
        return True
    return False


def prune_fallbacks_with_live_check(
    config: dict[str, Any],
    *,
    hermes_home: Path,
    hermes_bin: str | None = None,
    runner: Callable[[list[str], dict[str, str], int], subprocess.CompletedProcess[str]] | None = None,
    timeout: int = 180,
) -> tuple[list[dict[str, str]], str | None]:
    """Run `hermes fallback check --live --json` and prune broken/unfunded fallbacks."""
    fallbacks = config.get("fallback_providers")
    if not isinstance(fallbacks, list) or not fallbacks:
        return [], None

    resolved_bin = hermes_bin or shutil.which("hermes")
    if not resolved_bin and runner is None:
        for candidate in (
            Path.home() / ".local" / "bin" / "hermes",
            hermes_home.parent / ".local" / "bin" / "hermes",
        ):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                resolved_bin = str(candidate)
                break
    if not resolved_bin and runner is None:
        return [], "hermes binary not found on PATH; skipping live fallback pruning"

    cmd = [resolved_bin or "hermes", "fallback", "check", "--live", "--json"]
    env = {**os.environ, "HERMES_HOME": str(hermes_home)}
    try:
        if runner is not None:
            proc = runner(cmd, env, timeout)
        else:
            proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return [], f"hermes fallback check --live --json timed out after {timeout}s; kept unpruned chain"
    except Exception as exc:
        return [], f"hermes fallback check --live --json failed ({type(exc).__name__}); kept unpruned chain"

    payload = _parse_fallback_check_json(proc.stdout or "") or _parse_fallback_check_json(proc.stderr or "")
    if payload is None:
        return [], f"could not parse JSON from 'hermes fallback check --live --json' (exit {proc.returncode})"

    verdicts: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in payload.get("results") or []:
        if isinstance(entry, dict):
            ep = str(entry.get("provider") or "").strip().lower()
            em = str(entry.get("model") or "").strip().lower()
            if ep and em:
                verdicts[(ep, em)] = entry

    kept: list[Any] = []
    pruned: list[dict[str, str]] = []
    for item in fallbacks:
        if not isinstance(item, dict):
            kept.append(item)
            continue
        prov = str(item.get("provider") or "").strip()
        mod = str(item.get("model") or "").strip()
        verdict = verdicts.get((prov.lower(), mod.lower()))
        if verdict is not None and not _is_acceptable_live_result(verdict):
            pruned.append({
                "provider": prov,
                "model": mod,
                "status": str(verdict.get("status") or "failed"),
            })
        else:
            kept.append(item)

    fallbacks[:] = kept
    return pruned, None


# =============================================================================
# Doctor / Diagnostic Summary Reporting (Strictly Secret-Free)
# =============================================================================


def build_summary_payload(
    *,
    hermes_home: Path,
    dotenv_res: DotenvSyncResult,
    cfg_res: ConfigBuildResult,
    probe: ProbeReport,
    installed_extras: list[str],
    mode: str,
    discovered_env_files: list[str] | None = None,
    pruned_live_fallbacks: list[dict[str, str]] | None = None,
    prune_live_warning: str | None = None,
) -> dict[str, Any]:
    missing_free = [
        {"var": var, "service": desc, "url": url}
        for var, desc, url in FREE_API_CHECKLIST
        if not is_usable_secret(dotenv_res.env_map.get(var))
    ]
    wsl_flag = is_wsl()
    return {
        "mode": mode,
        "wsl_detected": wsl_flag,
        "wsl_host_ip": get_wsl_windows_host_ip() if wsl_flag else None,
        "hermes_home": str(hermes_home),
        "primary": {"provider": cfg_res.primary_provider, "model": cfg_res.primary_model},
        "fallback_chain": cfg_res.fallback_chain,
        "skipped_unverified": cfg_res.skipped_unverified,
        "pruned_live_fallbacks": list(pruned_live_fallbacks or []),
        "prune_live_warning": prune_live_warning,
        "custom_providers": sorted((cfg_res.config.get("providers") or {}).keys()),
        "web": {
            "backend": (cfg_res.config.get("web") or {}).get("backend", ""),
            "keyless_fallback": (cfg_res.config.get("web") or {}).get("keyless_fallback", True),
            "keyed_backends": cfg_res.active_web_keys,
        },
        "tts_provider": (cfg_res.config.get("tts") or {}).get("provider"),
        "stt_provider": (cfg_res.config.get("stt") or {}).get("provider") or "local (faster-whisper)",
        "image_gen_provider": (cfg_res.config.get("image_gen") or {}).get("provider") or "auto",
        "passthrough_vars": cfg_res.passthrough_vars,
        "client_passthrough_vars": cfg_res.client_passthrough_vars,
        "discovered_env_files": list(discovered_env_files or []),
        "imported_from_files": sorted(dotenv_res.imported_from_files.keys()),
        "imported_from_shell": dotenv_res.imported_from_shell,
        "normalized_aliases": [f"{a}->{c}" for a, c in dotenv_res.normalized_aliases],
        "probe_statuses": probe.statuses,
        "installed_extras": installed_extras,
        "missing_free_apis": missing_free,
    }


def print_human_report(summary: dict[str, Any]) -> None:
    print(f"\n=== Hermes API Doctor & Setup ({summary['mode']}) ===")
    if summary.get("wsl_detected"):
        host_ip = summary.get("wsl_host_ip") or "loopback/mirrored"
        print(f"Environment:        WSL2 (Windows host IP: {host_ip})")
    print(f"Hermes home:        {summary['hermes_home']}")
    print(f"Primary model:      {summary['primary']['provider']} -> {summary['primary']['model']}")

    fb = summary["fallback_chain"]
    if fb:
        print(f"Fallback chain ({len(fb)}):")
        for idx, item in enumerate(fb, 1):
            print(f"  {idx:2d}. {item['provider']} -> {item['model']}")
    else:
        print("Fallback chain:     (none — add at least one key in ~/.hermes/.env)")

    skipped = summary.get("skipped_unverified") or []
    if skipped:
        print(f"Skipped (auth failed 401/403): {', '.join(skipped)}")

    pruned = summary.get("pruned_live_fallbacks") or []
    if pruned:
        pruned_desc = ", ".join(f"{p['provider']}->{p['model']} ({p['status']})" for p in pruned)
        print(f"Pruned live failures ({len(pruned)}): {pruned_desc}")
    if summary.get("prune_live_warning"):
        print(f"Live prune note:    {summary['prune_live_warning']}")

    print(f"Custom providers:   {', '.join(summary['custom_providers']) or '(none)'}")
    web_info = summary["web"]
    web_keys = ", ".join(web_info["keyed_backends"]) if web_info["keyed_backends"] else "keyless free-tier ring + ddgs"
    print(f"Web search/extract: {web_keys} (keyless_fallback={web_info['keyless_fallback']})")
    print(f"Voice (TTS / STT):  {summary['tts_provider']} / {summary['stt_provider']}")
    print(f"Image generation:   {summary['image_gen_provider']}")
    print(f"Custom passthrough: {', '.join(summary['passthrough_vars']) or '(none)'}")
    if summary["client_passthrough_vars"]:
        print(f"Client passthrough: {', '.join(summary['client_passthrough_vars'])}")

    if summary["normalized_aliases"]:
        print(f"Normalized aliases: {', '.join(summary['normalized_aliases'])}")
    if summary.get("discovered_env_files"):
        print(f"Discovered .env:    {', '.join(summary['discovered_env_files'])}")
    if summary["imported_from_files"]:
        print(f"Imported from file: {', '.join(summary['imported_from_files'])}")
    if summary["imported_from_shell"]:
        print(f"Imported from env:  {', '.join(summary['imported_from_shell'])}")
    if summary["installed_extras"]:
        print(f"Installed extras:   {', '.join(summary['installed_extras'])}")

    if summary["probe_statuses"]:
        print("\nLive endpoint checks (names/status only):")
        for name, st in sorted(summary["probe_statuses"].items()):
            if st.get("ok"):
                state = "VERIFIED"
            elif st.get("status_code") in (401, 403):
                state = f"AUTH FAILED ({st.get('error', 'HTTP ' + str(st.get('status_code')))})"
            else:
                state = f"WARN ({st.get('error', 'unknown')})"
            extra = f" -> {st['recommended_model']}" if st.get("recommended_model") else ""
            print(f"  - {name}: {state}{extra}")

    gh_status = summary["probe_statuses"].get("github-models")
    if gh_status and not any(f["provider"] == "github-models" for f in fb):
        print(
            "\nTip: GITHUB_TOKEN is set. Ensure it has 'models:read' or set GITHUB_MODELS_TOKEN, "
            "or re-run with --include-github-models-fallback to add github-models to fallback_providers."
        )

    missing = summary["missing_free_apis"]
    if missing:
        print("\nFree-tier keys you can still add to ~/.hermes/.env for extra quota:")
        for item in missing:
            print(f"  - {item['var']}: {item['service']} ({item['url']})")
    print("")


# =============================================================================
# CLI Orchestration
# =============================================================================


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Configure and audit Hermes Agent .env APIs, fallbacks, and passthrough."
    )
    parser.add_argument(
        "--hermes-home",
        type=Path,
        default=None,
        help="Path to Hermes home directory (default: $HERMES_HOME or ~/.hermes).",
    )
    parser.add_argument(
        "--import-env",
        action="append",
        default=[],
        type=str,
        help="Additional .env file to merge non-empty variables from (repeatable; supports Windows paths under WSL).",
    )
    parser.add_argument(
        "--auto-discover-env",
        action="store_true",
        default=False,
        help="Auto-discover project .env/.env.local files in home and WSL Windows user folders and import API keys.",
    )
    parser.add_argument(
        "--import-shell-env",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Import matching API variables already exported in the current shell (default: True).",
    )
    parser.add_argument(
        "--probe",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Run read-only GET probes for live models and local servers (default: True).",
    )
    parser.add_argument(
        "--allow-unverified",
        action="store_true",
        default=False,
        help="Still wire providers whose probe failed auth (HTTP 401/403).",
    )
    parser.add_argument(
        "--prune-live",
        action="store_true",
        default=False,
        help="Run 'hermes fallback check --live --json' after writing config and prune unfunded/broken routes.",
    )
    parser.add_argument(
        "--install-extras",
        action="store_true",
        default=False,
        help="Install missing Hermes optional Python extras matching configured keys.",
    )
    parser.add_argument(
        "--include-github-models-fallback",
        action="store_true",
        default=False,
        help="Add github-models to fallback_providers using GITHUB_TOKEN even if GITHUB_MODELS_TOKEN is unset.",
    )
    parser.add_argument(
        "--doctor-only",
        action="store_true",
        default=False,
        help="Read-only audit and probe without writing any files.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Compute planned configuration changes without modifying files on disk.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Print machine-readable JSON summary (strictly secret-free).",
    )
    return parser.parse_args(argv)


def _find_repo_root(hermes_home: Path | None = None) -> Path | None:
    here = Path(__file__).resolve()
    candidates = [here.parent.parent, *here.parents]
    if hermes_home is not None:
        candidates.append(hermes_home / "hermes-agent")
    for parent in candidates:
        if (parent / "cli-config.yaml.example").exists() and (parent / "hermes_cli").is_dir():
            return parent
    return None


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    hermes_home = (
        args.hermes_home.expanduser().resolve()
        if args.hermes_home
        else Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes").expanduser().resolve()
    )
    repo_root = _find_repo_root(hermes_home)
    dotenv_path = hermes_home / ".env"
    config_path = hermes_home / "config.yaml"
    skill_path = hermes_home / "skills" / SKILL_DIR_NAME / "SKILL.md"

    import_paths = [resolved for p in args.import_env if (resolved := resolve_import_path(p)).exists()]
    discovered_env_paths = discover_local_env_files(hermes_home) if args.auto_discover_env else []
    dotenv_res = sync_and_normalize_dotenv(
        dotenv_path,
        import_env_paths=import_paths,
        auto_import_env_paths=discovered_env_paths,
        import_shell_env=args.import_shell_env,
    )

    probe = probe_endpoints(dotenv_res.env_map, enabled=args.probe)

    # Load config.yaml or seed from cli-config.yaml.example
    if config_path.exists():
        raw_cfg, yaml_backend = load_yaml_roundtrip(config_path)
    elif repo_root is not None and (repo_root / "cli-config.yaml.example").exists():
        raw_cfg, yaml_backend = load_yaml_roundtrip(repo_root / "cli-config.yaml.example")
    else:
        raw_cfg, yaml_backend = {}, ("ruamel" if _has_ruamel() else "pyyaml")

    cfg_res = configure_hermes_yaml(
        raw_cfg,
        dotenv_res.env_map,
        probe,
        hermes_home=hermes_home,
        repo_root=repo_root,
        include_github_models_fallback=args.include_github_models_fallback,
        allow_unverified=args.allow_unverified,
    )

    installed_extras: list[str] = []
    pruned_live_fallbacks: list[dict[str, str]] = []
    prune_live_warning: str | None = None
    mode = "doctor-only" if args.doctor_only else ("dry-run" if args.dry_run else "applied")

    if not args.doctor_only and not args.dry_run:
        hermes_home.mkdir(parents=True, exist_ok=True)
        ts = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")

        if dotenv_res.changed or not dotenv_path.exists():
            backup_file_secure(dotenv_path, ts)
            tmp_env = dotenv_path.parent / f".env.tmp.{os.getpid()}"
            tmp_env.write_text(dotenv_res.rendered_text, encoding="utf-8")
            _chmod_600(tmp_env)
            os.replace(tmp_env, dotenv_path)
            _chmod_600(dotenv_path)

        backup_file_secure(config_path, ts)
        save_yaml_roundtrip(config_path, cfg_res.config, backend=yaml_backend)

        skill_path.parent.mkdir(parents=True, exist_ok=True)
        skill_path.write_text(render_skill_markdown(cfg_res.passthrough_vars), encoding="utf-8")

        if args.install_extras:
            installed_extras = install_matching_extras(dotenv_res.env_map, hermes_home, repo_root=repo_root)

        if args.prune_live:
            if not args.json:
                print("Running 'hermes fallback check --live --json' to prune unfunded/broken fallbacks...")
            pruned_live_fallbacks, prune_live_warning = prune_fallbacks_with_live_check(
                cfg_res.config,
                hermes_home=hermes_home,
            )
            if pruned_live_fallbacks:
                cfg_res.fallback_chain = [
                    {"provider": str(e.get("provider") or ""), "model": str(e.get("model") or "")}
                    for e in (cfg_res.config.get("fallback_providers") or [])
                    if isinstance(e, dict)
                ]
                save_yaml_roundtrip(config_path, cfg_res.config, backend=yaml_backend)

    summary = build_summary_payload(
        hermes_home=hermes_home,
        dotenv_res=dotenv_res,
        cfg_res=cfg_res,
        probe=probe,
        installed_extras=installed_extras,
        mode=mode,
        discovered_env_files=[str(p) for p in discovered_env_paths],
        pruned_live_fallbacks=pruned_live_fallbacks,
        prune_live_warning=prune_live_warning,
    )
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print_human_report(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
