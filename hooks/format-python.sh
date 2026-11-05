#!/usr/bin/env bash
# PostToolUse hook: format after every Python edit so formatting never reaches review.
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
command -v ruff >/dev/null 2>&1 || exit 0
ruff format . >/dev/null 2>&1
ruff check --fix . >/dev/null 2>&1
exit 0
