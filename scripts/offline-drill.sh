#!/usr/bin/env bash
# make offline-drill: Track 6 with this machine's network really off (D10, second check).
#
# It turns networking off for at most DRILL_MINUTES (default 15), so announce it first.
# A user timer turns it back on at the deadline even if this script dies; the script
# itself turns it back on as soon as it is done. Before that, online, it loads the corpus
# (corpus-load, strict): `up` waits for corpus-load, and a first load would take most of
# the window. Then, offline, it
# 1. records `ip route` and an outside probe that must fail;
# 2. starts the stack from what is on this machine (no build, no image pull);
# 3. waits for ollama to be healthy, records each service's state and each init service's
#    exit code, whether `up` succeeded or not, and runs the M1 smoke test
#    (`python -m agents.smoke`);
# 4. runs scripts/offline-check.sh over the logs and the smoke transcript;
# 5. checks that networking is still off before it turns it back on: if it came back
#    during the drill, the drill proves nothing and fails.
# It refuses to start unless the outside probe works first, so that "off" is seen to
# change something.
#
# The transcript goes to docs/track6/evidence/offline-<UTC time>.log: commands, states,
# exit codes, counts, never a document's text. Values of the secret keys in .env (names
# with PASSWORD, SECRET, TOKEN, KEY or HASH) are masked as ***.
#
# Environment: DRILL_MINUTES, DRILL_PROBE_URL, DRILL_CONFIRM=yes (skip the question).
set -euo pipefail
cd "$(dirname "$0")/.."

minutes=${DRILL_MINUTES:-15}
probe_url=${DRILL_PROBE_URL:-https://registry.ollama.ai/v2/}
stamp=$(date -u +%Y%m%dT%H%M%SZ)
evidence=docs/track6/evidence
log="$evidence/offline-$stamp.log"
unit="property-api-offline-drill-$stamp"

fail() { printf 'offline-drill: %s\n' "$*" >&2; exit 1; }
say() { printf '\n== %s\n' "$*"; }
probe() { curl -sS --max-time 5 -o /dev/null "$probe_url"; }

# Literal replacement of each secret value, so a value never needs escaping.
mask() {
  if [[ ! -f .env ]]; then cat; return; fi
  awk -v envfile=.env '
    BEGIN {
      while ((getline line < envfile) > 0) {
        eq = index(line, "=")
        if (eq < 2 || line ~ /^[ \t]*#/) continue
        key = substr(line, 1, eq - 1)
        value = substr(line, eq + 1)
        gsub(/^["\047]|["\047]$/, "", value)
        if (key ~ /(PASSWORD|SECRET|TOKEN|KEY|HASH)/ && length(value) >= 4) secret[++n] = value
      }
    }
    {
      for (i = 1; i <= n; i++)
        while ((p = index($0, secret[i])) > 0)
          $0 = substr($0, 1, p - 1) "***" substr($0, p + length(secret[i]))
      print
      fflush()
    }'
}

if ! [[ $minutes =~ ^[0-9]+$ ]] || ((minutes < 5 || minutes > 30)); then
  fail "DRILL_MINUTES must be a whole number from 5 to 30"
fi
command -v nmcli >/dev/null || fail "needs NetworkManager (nmcli)"
command -v systemd-run >/dev/null || fail "needs systemd-run, for the timer that restores the network"
permission=$(nmcli -t -f PERMISSION,VALUE general permissions |
  sed -n 's/^org\.freedesktop\.NetworkManager\.enable-disable-network://p')
[[ $permission == yes ]] || fail "this user cannot switch networking off and on without a password"
[[ $(nmcli networking) == enabled ]] || fail "networking is off already"
probe || fail "the outside probe ($probe_url) fails already; start with a working network"
for image in $(docker compose config --images); do
  docker image inspect "$image" >/dev/null 2>&1 ||
    fail "image $image is not on this machine: run make up online first"
done

echo "offline-drill: loading the corpus first, while online (corpus-load --strict)"
docker compose run --rm corpus-load python -m pipelines.corpus.load_code --no-dry-run --strict ||
  fail "the corpus is not ready; corpus-load must end with 'ready' before the drill"

if [[ ${DRILL_CONFIRM:-} != yes ]]; then
  printf 'This turns networking OFF for up to %s minutes. Type yes to go on: ' "$minutes"
  read -r answer
  [[ $answer == yes ]] || fail "stopped; nothing changed"
fi

mkdir -p "$evidence"
exec > >(mask | tee "$log") 2>&1

restore() {
  nmcli networking on || true
  systemctl --user stop "$unit.timer" 2>/dev/null || true
}
systemd-run --user --unit="$unit" --on-active="${minutes}m" --timer-property=AccuracySec=1s \
  nmcli networking on
trap restore EXIT

say "offline drill $stamp: networking off for at most $minutes minutes"
nmcli networking off
sleep 3

say "ip route (empty when no interface is up)"
ip route || true
say "outside probe: $probe_url"
if probe; then
  fail "the probe still reaches the internet; the drill proves nothing"
fi
echo "unreachable, as it should be"

say "docker compose up -d --no-build --pull never"
up_status=0
docker compose up -d --no-build --pull never || up_status=$?
echo "exit $up_status"

say "waiting for ollama to be healthy"
ollama_ok=0
for _ in $(seq 1 60); do
  container=$(docker compose ps --quiet ollama)
  if [[ -n $container ]] &&
    [[ $(docker inspect --format '{{.State.Health.Status}}' "$container") == healthy ]]; then
    ollama_ok=1
    break
  fi
  sleep 5
done
if ((ollama_ok)); then echo "healthy"; else echo "NOT healthy"; fi

say "services and init exit codes"
docker compose ps --all --format 'table {{.Service}}\t{{.State}}\t{{.Status}}'
docker compose logs --no-color --no-log-prefix ollama-pull agents-setup corpus-load |
  grep -E '^(ollama-pull|agents-setup|corpus-load):' || true

say "M1 smoke (python -m agents.smoke)"
status=1
if ((ollama_ok)); then
  status=0
  docker compose run --rm --no-deps -T agents python -m agents.smoke |
    tee "$evidence/.smoke-$stamp.tmp" || status=$?
else
  echo "skipped: ollama is not healthy" | tee "$evidence/.smoke-$stamp.tmp"
fi
say "offline-check"
check=0
scripts/offline-check.sh "$evidence/.smoke-$stamp.tmp" || check=$?
rm -f "$evidence/.smoke-$stamp.tmp"

say "networking at the end of the drill"
networking=$(nmcli networking || true)
echo "$networking"
restore
trap - EXIT
sleep 5
say "networking back on"
if probe; then echo "outside probe reaches $probe_url again"; else echo "outside probe still fails; check the connection"; fi

if [[ $networking != disabled ]]; then
  say "offline drill FAILED: networking was '$networking' before the drill turned it on"
  exit 1
fi
if ((up_status == 0 && ollama_ok && status == 0 && check == 0)); then
  say "offline drill passed: M1 with the network off"
else
  say "offline drill FAILED (up exit $up_status, ollama healthy $ollama_ok," \
    "smoke exit $status, offline-check exit $check)"
  exit 1
fi
