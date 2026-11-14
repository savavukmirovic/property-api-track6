#!/usr/bin/env bash
# PostToolUse hook: format after every Python edit so formatting never reaches review.
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0

# ruff lives in the project venv, not on PATH. Prefer the venv binary so this works
# regardless of the shell environment the hook runs in; fall back to uv (as the
# Makefile does) if the venv has not been created yet.
if [ -x apps/api/.venv/bin/ruff ]; then
  ruff=(apps/api/.venv/bin/ruff)
elif command -v uv >/dev/null 2>&1; then
  ruff=(uv run --project apps/api ruff)
else
  exit 0
fi

"${ruff[@]}" format apps/api >/dev/null 2>&1
"${ruff[@]}" check --fix apps/api >/dev/null 2>&1
exit 0
