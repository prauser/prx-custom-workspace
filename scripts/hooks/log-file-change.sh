#!/usr/bin/env bash
# Log file changes
LOG_DIR="${CLAUDE_PROJECT_DIR:-.}/.claude"
mkdir -p "$LOG_DIR"
echo "$(date -Iseconds) | file-change | ${1:-unknown}" >> "$LOG_DIR/file-changes.log"
