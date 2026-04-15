#!/usr/bin/env bash
# setup.sh — ovdr-workplace one-command setup entry point (macOS / WSL)
# All real logic is in Python scripts. This file is a thin dispatcher.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ─── Colors ──────────────────────────────────────────────────────────────────
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
NC='\033[0m'

if [[ ! -t 1 ]] || [[ "${NO_COLOR:-}" != "" ]]; then
  GREEN='' RED='' YELLOW='' NC=''
fi

info()    { echo -e "${GREEN}[+]${NC} $*"; }
warn()    { echo -e "${YELLOW}[!]${NC} $*"; }
error()   { echo -e "${RED}[x]${NC} $*" >&2; }
section() { echo -e "\n${GREEN}===${NC} $* ${GREEN}===${NC}"; }

# ─── Usage ───────────────────────────────────────────────────────────────────
usage() {
  cat <<EOF
Usage: bash setup.sh [OPTIONS]

Options:
  (no args)                 Install core tools + check env
  --all                     Install core + optional tools + check env
  --only NAME               Install specific tool by name
  --update [NAME]           Update tool(s). Omit NAME to update all
  --status                  Show tool status
  --add-project NAME PATH   Register a project (Step 4, not yet implemented)
  --migrate-from-windows    Migrate from Windows (Step 7, not yet implemented)
  --help                    Show this message
EOF
}

# ─── Step 1: Find Python 3.10+ ───────────────────────────────────────────────
find_python() {
  for candidate in python3.12 python3 python; do
    if command -v "$candidate" &>/dev/null; then
      version_str=$("$candidate" --version 2>&1 | awk '{print $2}')
      major=$(echo "$version_str" | cut -d. -f1)
      minor=$(echo "$version_str" | cut -d. -f2)
      if [[ "$major" -gt 3 ]] || [[ "$major" -eq 3 && "$minor" -ge 10 ]]; then
        echo "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

section "Checking Python"
if ! PYTHON=$(find_python); then
  error "Python 3.10+ not found."
  echo ""
  echo "Install guide:"
  if [[ "$(uname)" == "Darwin" ]]; then
    echo "  macOS:       brew install python@3.12"
  else
    echo "  Ubuntu/WSL:  sudo apt install python3"
  fi
  exit 1
fi
info "Using Python: $PYTHON ($($PYTHON --version 2>&1))"

# ─── Step 2: Ensure pip dependencies ─────────────────────────────────────────
section "Checking dependencies"
if ! "$PYTHON" -c "import yaml, click" 2>/dev/null; then
  warn "pyyaml / click not found — installing quietly..."
  "$PYTHON" -m pip install --quiet pyyaml click
  info "Dependencies installed."
else
  info "Dependencies OK (pyyaml, click)."
fi

# ─── Step 3: Parse args and dispatch ─────────────────────────────────────────
section "Running command"

case "${1:-}" in
  --help|-h)
    usage
    exit 0
    ;;

  --status)
    "$PYTHON" "$SCRIPT_DIR/scripts/install_tools.py" status
    exit 0
    ;;

  --all)
    "$PYTHON" "$SCRIPT_DIR/scripts/install_tools.py" install --all
    "$PYTHON" "$SCRIPT_DIR/scripts/check_env.py"
    ;;

  --only)
    if [[ -z "${2:-}" ]]; then
      error "--only requires a tool name."
      usage
      exit 1
    fi
    NAME="$2"
    "$PYTHON" "$SCRIPT_DIR/scripts/install_tools.py" install "$NAME"
    exit 0
    ;;

  --update)
    if [[ -n "${2:-}" ]]; then
      NAME="$2"
      "$PYTHON" "$SCRIPT_DIR/scripts/install_tools.py" update "$NAME"
    else
      "$PYTHON" "$SCRIPT_DIR/scripts/install_tools.py" update --all
    fi
    exit 0
    ;;

  --add-project)
    warn "Not yet implemented (Step 4)."
    exit 0
    ;;

  --migrate-from-windows)
    warn "Not yet implemented (Step 7)."
    exit 0
    ;;

  "")
    # Default: install core + check env
    "$PYTHON" "$SCRIPT_DIR/scripts/install_tools.py" install --core
    "$PYTHON" "$SCRIPT_DIR/scripts/check_env.py"
    ;;

  *)
    error "Unknown option: ${1}"
    usage
    exit 1
    ;;
esac

# ─── Step 4: claude-workshop deploy ──────────────────────────────────────────
WORKSHOP="$HOME/sbx-work/claude-workshop/deploy.sh"
if [[ -f "$WORKSHOP" ]]; then
  section "Deploying claude-workshop"
  bash "$WORKSHOP"
fi

# ─── Step 5: Summary ─────────────────────────────────────────────────────────
section "Done"
info "Setup complete. Run 'bash setup.sh --status' to see tool status."
