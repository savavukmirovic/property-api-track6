#!/usr/bin/env bash
# make offline-check: did a Track 6 process reach for the network, or lose input?
#
# It reads the logs of the Track 6 services, and any files named on the command line
# (transcripts of `docker compose run` commands, whose containers are gone), and counts
# - the guard's refusals, "LOCAL-ONLY BLOCKED" (apps/agents/agents/local_only.py);
# - Ollama answering 400 to a chat or embedding call: for the pinned models that is a
#   prompt longer than the context, which Ollama refuses instead of cutting it;
# - "truncating input", which Ollama logs when it does cut a prompt (a text-only model
#   would; none is pinned today).
# Any hit fails the check. Then it checks the networks: the downloaders on `egress`
# (ollama-pull, agents-setup) cannot see the database, and a container on `airgap` has no
# route out. Last, a control shows the check can fail: a throwaway agents container makes
# one connection that the guard must refuse, and each pattern must find its line in that
# output.
#
# usage: scripts/offline-check.sh [FILE...]
set -euo pipefail
cd "$(dirname "$0")/.."

services=(ollama-pull ollama agents-setup corpus-load agents)
blocked='LOCAL-ONLY BLOCKED'
refused='\| 400 \|.*POST +"/(api/(chat|embed|generate)|v1/(chat/completions|embeddings))"'
truncated='truncating input'

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
say() { printf 'offline-check: %s\n' "$*"; }

docker compose logs --no-color --no-log-prefix "${services[@]}" >"$work/logs" 2>&1 || true
for file in "$@"; do cat -- "$file" >>"$work/logs"; done
lines=$(wc -l <"$work/logs")
if ((lines == 0)); then
  say "no logs to read: start the stack (or name a transcript) first"
  exit 1
fi
say "read $lines lines (${services[*]}${1:+, $*})"

failed=0
for check in "guard refusals:$blocked" "Ollama 400 answers:$refused" "truncated prompts:$truncated"; do
  name=${check%%:*}
  pattern=${check#*:}
  hits=$(grep -cE -- "$pattern" "$work/logs" || true)
  say "$name: $hits"
  if ((hits > 0)); then
    grep -E -- "$pattern" "$work/logs" | head -n 20 | sed 's/^/  /'
    failed=1
  fi
done

# getent exits 2 for a name it cannot find. Any other failure means the check did not run.
for downloader in ollama-pull agents-setup; do
  status=0
  docker compose run --rm --no-deps -T --entrypoint getent "$downloader" hosts db \
    >"$work/egress" 2>&1 || status=$?
  case $status in
    2) say "egress: $downloader cannot resolve db, as intended" ;;
    0) say "egress: $downloader resolves db; the downloaders must not see the stack"; failed=1 ;;
    *) say "egress: the $downloader check did not run (exit $status)"
       sed 's/^/  /' "$work/egress"; failed=1 ;;
  esac
done

# Without the guard (python, not the agents package): the network itself must refuse.
reach='
import socket
try:
    socket.create_connection(("1.1.1.1", 443), timeout=3)
except OSError as error:
    print(type(error).__name__, error.errno)
    raise SystemExit(3)
'
status=0
docker compose run --rm --no-deps -T --entrypoint python agents -c "$reach" \
  >"$work/airgap" 2>&1 || status=$?
case $status in
  3) say "airgap: no route out ($(tail -n 1 "$work/airgap")), as intended" ;;
  0) say "airgap: an agents container reached 1.1.1.1:443; airgap must have no route out"; failed=1 ;;
  *) say "airgap: the check did not run (exit $status)"; sed 's/^/  /' "$work/airgap"; failed=1 ;;
esac

# The control. The guard's line comes from a real refusal in the agents image; the other
# two are the lines Ollama writes, in its log format.
docker compose run --rm --no-deps -T agents python -c '
import socket
import agents  # installs the guard
try:
    socket.create_connection(("203.0.113.1", 443), timeout=2)
except OSError:
    pass
' >"$work/control" 2>&1 || true
cat >>"$work/control" <<'LINES'
[GIN] 2026/12/11 - 00:00:00 | 400 |    1.0ms |      172.30.0.4 | POST     "/api/chat"
time=2026-12-11T00:00:00.000Z level=WARN source=llama_server.go:350 msg="truncating input prompt" limit=16384 prompt=20000 keep=4 new=16384
LINES
for pattern in "$blocked" "$refused" "$truncated"; do
  if ! grep -qE -- "$pattern" "$work/control"; then
    say "control: nothing matched /$pattern/: the check is blind to it, or the control did not run"
    sed 's/^/  /' "$work/control"
    failed=1
  fi
done
if ((failed == 0)); then
  say "control: a refused connection, a 400 and a cut prompt are each caught"
  say "passed"
else
  say "FAILED"
fi
exit "$failed"
