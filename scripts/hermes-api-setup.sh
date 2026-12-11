#!/usr/bin/env bash
set -euo pipefail

# One-command Hermes Agent API configurator, doctor, and free-failover setup.
# Supports local git checkout execution AND `curl -fsSL ... | bash -s -- [flags]`.

HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
RAW_BASE_URL="${HERMES_API_SETUP_BASE_URL:-https://raw.githubusercontent.com/ericmurrayy/hermes-agent/main/scripts}"

SKIP_UPDATE=0
IS_READONLY=0
VERIFY_LIVE=0
FORWARD_ARGS=()

for arg in "$@"; do
  case "$arg" in
    --skip-update)
      SKIP_UPDATE=1
      ;;
    --verify-live)
      VERIFY_LIVE=1
      ;;
    --doctor-only|--dry-run)
      IS_READONLY=1
      FORWARD_ARGS+=("$arg")
      ;;
    *)
      FORWARD_ARGS+=("$arg")
      ;;
  esac
done

if [[ -n "${WSL_DISTRO_NAME:-}" ]] || [[ -n "${WSL_INTEROP:-}" ]]; then
  echo "Detected WSL environment (${WSL_DISTRO_NAME:-WSL}); enabling Windows-host model discovery and BOM-safe .env handling."
fi

# Resolve script directory if running from disk (may be empty under `curl | bash`)
SCRIPT_DIR=""
if [[ -n "${BASH_SOURCE[0]:-}" ]] && [[ -f "${BASH_SOURCE[0]}" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi

REPO_ROOT=""
if [[ -n "$SCRIPT_DIR" ]] && [[ -f "$SCRIPT_DIR/hermes_api_setup.py" ]]; then
  SETUP_PY="$SCRIPT_DIR/hermes_api_setup.py"
  if [[ -d "$SCRIPT_DIR/../hermes_cli" ]]; then
    REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
  fi
else
  mkdir -p "$HERMES_HOME/bin"
  SETUP_PY="$HERMES_HOME/bin/hermes_api_setup.py"
  FALLBACK_RAW_URL="https://raw.githubusercontent.com/ericmurrayy/hermes-agent/feat/hermes-api-doctor-and-free-fallbacks/scripts/hermes_api_setup.py"
  echo "Downloading hermes_api_setup.py to $SETUP_PY..."
  if ! curl -fsSL "$RAW_BASE_URL/hermes_api_setup.py" -o "$SETUP_PY"; then
    curl -fsSL "$FALLBACK_RAW_URL" -o "$SETUP_PY"
  fi
  chmod +x "$SETUP_PY"
fi

# Optionally upgrade existing Hermes install so fallback_providers & env_passthrough work
if [[ "$SKIP_UPDATE" -eq 0 ]] && [[ "$IS_READONLY" -eq 0 ]] && [[ -d "$HERMES_HOME/hermes-agent" ]]; then
  if command -v hermes >/dev/null 2>&1; then
    echo "Checking for Hermes Agent updates (use --skip-update to bypass)..."
    hermes update || echo "Warning: 'hermes update' did not complete; continuing with API setup."
  elif [[ -d "$HERMES_HOME/hermes-agent/.git" ]]; then
    if [[ -z "$(git -C "$HERMES_HOME/hermes-agent" status --porcelain 2>/dev/null || true)" ]]; then
      echo "Pulling latest Hermes Agent updates..."
      git -C "$HERMES_HOME/hermes-agent" pull --ff-only || echo "Warning: git pull skipped; continuing."
    fi
  fi
fi

# Locate Python interpreter in priority order
PYTHON_BIN=""
for candidate in \
  "$HERMES_HOME/hermes-agent/.venv/bin/python" \
  "${REPO_ROOT:+$REPO_ROOT/.venv/bin/python}" \
  "$(command -v python3 || true)"
do
  if [[ -n "$candidate" ]] && [[ -x "$candidate" ]]; then
    PYTHON_BIN="$candidate"
    break
  fi
done

if [[ -z "$PYTHON_BIN" ]]; then
  echo "Error: python3 is required to run hermes_api_setup.py" >&2
  exit 1
fi

# Ensure ruamel.yaml or pyyaml is importable without tripping PEP 668 system Python restrictions
if ! "$PYTHON_BIN" -c "import ruamel.yaml" >/dev/null 2>&1 && ! "$PYTHON_BIN" -c "import yaml" >/dev/null 2>&1; then
  BOOTSTRAP_VENV="$HERMES_HOME/.api-setup-venv"
  if [[ ! -x "$BOOTSTRAP_VENV/bin/python" ]]; then
    echo "Bootstrapping isolated setup venv at $BOOTSTRAP_VENV for ruamel.yaml..."
    if command -v uv >/dev/null 2>&1; then
      uv venv "$BOOTSTRAP_VENV" --python "$PYTHON_BIN"
      uv pip install --python "$BOOTSTRAP_VENV/bin/python" ruamel.yaml
    else
      "$PYTHON_BIN" -m venv "$BOOTSTRAP_VENV"
      "$BOOTSTRAP_VENV/bin/pip" install --quiet ruamel.yaml
    fi
  fi
  PYTHON_BIN="$BOOTSTRAP_VENV/bin/python"
fi

"$PYTHON_BIN" "$SETUP_PY" --hermes-home "$HERMES_HOME" "${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"}"

if [[ "$IS_READONLY" -eq 0 ]] && command -v hermes >/dev/null 2>&1; then
  if [[ "$VERIFY_LIVE" -eq 1 ]]; then
    echo "Running 'hermes fallback check --live' to end-to-end verify every fallback route..."
    hermes fallback check --live || true
  else
    echo "Running 'hermes fallback check' to verify configured fallback routes..."
    hermes fallback check || true
  fi
fi
