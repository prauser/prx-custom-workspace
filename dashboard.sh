#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

PORT="${1:-8400}"
URL="http://localhost:$PORT"

# ── Browser opener ──────────────────────────────────────
open_browser() {
  if grep -qiE "microsoft|wsl" /proc/version 2>/dev/null; then
    explorer.exe "$URL" 2>/dev/null || true
  elif [ "$(uname)" = "Darwin" ]; then
    open "$URL" 2>/dev/null || true
  elif command -v xdg-open &>/dev/null; then
    xdg-open "$URL" 2>/dev/null || true
  fi
}

# ── Already running? ────────────────────────────────────
if curl -s --max-time 1 "$URL/api/platform" >/dev/null 2>&1; then
  if [[ "${2:-}" == "--restart" ]] || [[ "${1:-}" == "--restart" ]]; then
    echo "Stopping existing dashboard on port $PORT..."
    fuser -k "$PORT/tcp" 2>/dev/null || lsof -ti:"$PORT" | xargs kill 2>/dev/null || true
    sleep 1
  else
    echo "Dashboard already running at $URL — opening browser."
    echo "  Use: bash dashboard.sh --restart  to restart the server."
    open_browser
    exit 0
  fi
fi

# ── Find Python ─────────────────────────────────────────
PYTHON=""
for PY in python3.12 python3.11 python3.10 python3 python; do
  if command -v "$PY" &>/dev/null; then
    PYTHON="$PY"
    break
  fi
done

if [ -z "${PYTHON:-}" ]; then
  echo "Python 3.10+ required but not found"
  exit 1
fi

# ── Ensure deps ─────────────────────────────────────────
$PYTHON -c "import fastapi, uvicorn" 2>/dev/null || \
  $PYTHON -m pip install --quiet "fastapi>=0.115" "uvicorn[standard]>=0.34"

# ── Open browser after server starts ────────────────────
( sleep 2; open_browser ) &

echo "Starting OVDR Workplace Dashboard at $URL"
$PYTHON -m uvicorn scripts.dashboard.server:app \
  --host 0.0.0.0 \
  --port "$PORT" \
  --reload \
  --app-dir "$SCRIPT_DIR"
