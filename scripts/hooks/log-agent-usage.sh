#!/usr/bin/env bash
# Log agent tool usage
LOG_DIR="${CLAUDE_PROJECT_DIR:-.}/.claude"
mkdir -p "$LOG_DIR"
echo "$(date -Iseconds) | agent-call | ${1:-unknown}" >> "$LOG_DIR/agent-usage.log"
