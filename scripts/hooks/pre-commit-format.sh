#!/usr/bin/env bash
# Check formatting of staged Python files
STAGED=$(git diff --cached --name-only --diff-filter=ACM -- '*.py')
if [ -z "$STAGED" ]; then exit 0; fi
if command -v ruff &>/dev/null; then
  echo "$STAGED" | xargs ruff check --exit-non-zero-on-fix
else
  echo "[pre-commit] ruff not found, skipping format check"
fi
