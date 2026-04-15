#!/usr/bin/env bash
# Sync project logs to impl-logs repo
PROJECT_NAME="${1:?Usage: sync-logs.sh PROJECT_NAME}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_DIR="$(dirname "$(dirname "$SCRIPT_DIR")")"
# Read impl-logs path from workspace.yaml (simplified: use default)
IMPL_LOGS="${HOME}/sbx-work/impl-logs"
PROJECT_LOG_DIR="${CLAUDE_PROJECT_DIR:-.}/.claude"
if [ -d "$IMPL_LOGS" ] && [ -d "$PROJECT_LOG_DIR" ]; then
  mkdir -p "$IMPL_LOGS/$PROJECT_NAME"
  cp "$PROJECT_LOG_DIR"/*.log "$IMPL_LOGS/$PROJECT_NAME/" 2>/dev/null
  echo "[sync-logs] Copied logs to $IMPL_LOGS/$PROJECT_NAME/"
else
  echo "[sync-logs] impl-logs or project log dir not found"
fi
