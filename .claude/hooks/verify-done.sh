#!/usr/bin/env bash
# Stop hook: blocks the turn from ending until the change actually verifies.
#
# Exit 0  -> the turn may end.
# Exit 2  -> blocked; stderr is fed back to the agent so it can fix the problem.
#
# Claude Code overrides a Stop hook after 8 consecutive blocks, so this check has to be
# one that is genuinely achievable. Do not put a flaky end-to-end suite in here.

set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0

# Nothing changed? Nothing to verify.
if git diff --quiet && git diff --cached --quiet; then
  exit 0
fi

fail() { echo "$1" >&2; exit 2; }

# 1. A test must never be weakened in the same change as the code it covers.
if git diff --name-only | grep -qE '^(apps/api/tests|e2e)/' \
   && git diff --name-only | grep -qvE '^(apps/api/tests|e2e)/'; then
  echo "note: tests and source changed together - the reviewer will check the assertions" >&2
fi

# 2. Lint and types.
if ! make lint >/tmp/verify-lint.log 2>&1; then
  fail "make lint failed. Fix it before finishing:
$(tail -n 40 /tmp/verify-lint.log)"
fi

# 3. Tests.
if ! make test >/tmp/verify-test.log 2>&1; then
  fail "make test failed. Fix it before finishing:
$(tail -n 60 /tmp/verify-test.log)"
fi

exit 0
