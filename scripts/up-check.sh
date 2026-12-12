#!/usr/bin/env bash
# make up-check [OFFLINE=1]: does `docker compose up` bring the whole system up?
#
# It takes the stack down (volumes are kept), starts it as `docker compose up -d` does,
# and waits until
# - every init service (migrate, demo-seed, ollama-pull, agents-setup, corpus-load) has
#   exited 0, and every long-running one (db, api, bff, web, ollama, agents) is running,
#   and healthy where it has a health check;
# then checks over HTTP and in the database:
# - the API is ready, the BFF and the web app answer, and the demo lot's profile is 200;
# - the code corpus has sections, and the worker's last heartbeat is recent and says
#   ready or busy (setup_incomplete fails, with its reason).
# It prints states, exit codes, HTTP codes and counts only: no log, no value from .env.
#
# OFFLINE=1 starts the stack with compose.offline.yaml (every network internal: no
# container reaches beyond this machine), without building or pulling, then takes it
# down and starts it again on the normal networks. That checks Docker-level isolation,
# not the host's own network (`make offline-drill` does that).
#
# Environment: OFFLINE=1, UP_CHECK_MINUTES (default 120 online, 20 offline),
# DEMO_BBL (default 1008370012), COMPOSE_FILE and COMPOSE_PROJECT_NAME as compose reads them.
set -euo pipefail
cd "$(dirname "$0")/.."

INIT=(migrate demo-seed ollama-pull agents-setup corpus-load)
LONG=(db api bff web ollama agents)
offline=${OFFLINE:-0}
demo_bbl=${DEMO_BBL:-1008370012}
base_files=${COMPOSE_FILE:-compose.yaml:compose.override.yaml}
if [[ $offline == 1 ]]; then
  minutes=${UP_CHECK_MINUTES:-20}
else
  minutes=${UP_CHECK_MINUTES:-120}
fi
[[ $minutes =~ ^[0-9]+$ ]] || { echo "up-check: UP_CHECK_MINUTES must be a whole number" >&2; exit 2; }
[[ $demo_bbl =~ ^[1-5][0-9]{9}$ ]] || { echo "up-check: DEMO_BBL must be a 10-digit BBL" >&2; exit 2; }

say() { printf '\n== %s\n' "$*"; }
failures=()
fail() { failures+=("$*"); printf 'FAIL %s\n' "$*"; }
pass() { printf 'ok   %s\n' "$*"; }

if [[ $offline == 1 ]]; then
  export COMPOSE_FILE="$base_files:compose.offline.yaml"
else
  export COMPOSE_FILE="$base_files"
fi

say "up-check $(date -u +%Y-%m-%dT%H:%M:%SZ): ${COMPOSE_PROJECT_NAME:-property-api}, files $COMPOSE_FILE"
docker compose version --short
say "docker compose down (volumes are kept)"
docker compose down --remove-orphans
if [[ $offline == 1 ]]; then
  say "docker compose up -d --no-build --pull never (every network internal)"
  docker compose up -d --no-build --pull never || fail "up exited $?"
else
  say "docker compose up -d"
  docker compose up -d || fail "up exited $?"
fi

# Service, state, health, exit code: one line each, every container including exited ones.
states() {
  docker compose ps --all --format '{{.Service}} {{.State}} {{if .Health}}{{.Health}}{{else}}-{{end}} {{.ExitCode}}'
}

say "waiting for the stack (at most $minutes min)"
deadline=$((SECONDS + minutes * 60))
while :; do
  pending=()
  broken=()
  snapshot=$(states)
  for service in "${INIT[@]}"; do
    line=$(grep "^$service " <<<"$snapshot" || true)
    read -r _ state _ code <<<"${line:-$service missing - -}"
    if [[ $state == exited && $code == 0 ]]; then continue; fi
    if [[ $state == exited ]]; then broken+=("$service exited $code"); else pending+=("$service"); fi
  done
  for service in "${LONG[@]}"; do
    line=$(grep "^$service " <<<"$snapshot" || true)
    read -r _ state health _ <<<"${line:-$service missing - -}"
    if [[ $state == running && ($health == healthy || $health == -) ]]; then continue; fi
    if [[ $state == exited || $state == dead || $health == unhealthy ]]; then
      broken+=("$service $state $health")
    else
      pending+=("$service")
    fi
  done
  if ((${#broken[@]})); then
    for problem in "${broken[@]}"; do fail "$problem"; done
    break
  fi
  if ((${#pending[@]} == 0)); then
    pass "every service is up, every init service exited 0"
    break
  fi
  if ((SECONDS >= deadline)); then
    fail "still waiting after $minutes min for: ${pending[*]}"
    break
  fi
  sleep 10
done

say "services"
docker compose ps --all --format 'table {{.Service}}\t{{.State}}\t{{.Status}}'

say "HTTP"
# Online, each check goes through the port compose publishes, as a browser would. On
# internal networks Docker publishes no port, so with OFFLINE=1 each check runs inside the
# service's own container, against its own port, as its health check does.
py_status='import sys, urllib.error, urllib.request
try:
    print(urllib.request.urlopen(sys.argv[1], timeout=float(sys.argv[2])).status)
except urllib.error.HTTPError as error:
    print(error.code)
except Exception:
    print("000")'
js_status='fetch(process.argv[1], { signal: AbortSignal.timeout(process.argv[2] * 1000) })
  .then((r) => console.log(r.status)).catch(() => console.log("000"))'
http_code() { curl -s -o /dev/null -w '%{http_code}' --max-time "$2" "$1" || true; }
inside_code() {
  local service=$1 url=$2 timeout=$3
  if [[ $service == api ]]; then
    docker compose exec -T api python -c "$py_status" "$url" "$timeout" 2>/dev/null || true
  else
    docker compose exec -T "$service" node -e "$js_status" "$url" "$timeout" 2>/dev/null || true
  fi
}
published() { docker compose port "$1" "$2" 2>/dev/null | head -n 1; }
check_http() {
  local name=$1 service=$2 port=$3 path=$4 timeout=${5:-10} address url code
  if [[ $offline == 1 ]]; then
    url="http://127.0.0.1:$port$path"
    code=$(inside_code "$service" "$url" "$timeout")
    url="$service:$port$path (inside the container)"
  else
    address=$(published "$service" "$port")
    if [[ -z $address || $address == *:0 ]]; then fail "$name: port $port not published"; return; fi
    url="http://$address$path"
    code=$(http_code "$url" "$timeout")
  fi
  if [[ $code == 200 ]]; then pass "$name $url: 200"; else fail "$name $url: ${code:-no answer}"; fi
}
check_http "api ready" api 8000 /ready
check_http "bff health" bff 3001 /health
check_http "web" web 3000 / 60
# The first request may fetch the lot (online), so it gets longer.
check_http "demo profile" api 8000 "/properties/$demo_bbl" 120

say "database: code corpus and worker heartbeat"
sql() {
  docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atq -v ON_ERROR_STOP=1' <<<"$1"
}
sections=$(sql "SELECT count(*) FROM code_sections;" || echo "error")
if [[ $sections =~ ^[0-9]+$ ]] && ((sections > 0)); then
  pass "code_sections: $sections"
else
  fail "code_sections: ${sections:-none}"
fi
worker=$(sql "SELECT state || ' ' || coalesce(reason, '-') || ' ' ||
  round(extract(epoch FROM now() - heartbeat_at))::int
  FROM agents_worker_status ORDER BY heartbeat_at DESC LIMIT 1;" || echo "error")
read -r worker_state worker_reason worker_age <<<"${worker:-none - -}"
if [[ $worker_state =~ ^(ready|busy)$ && $worker_age =~ ^[0-9]+$ ]] && ((worker_age <= 120)); then
  pass "worker: $worker_state, heartbeat ${worker_age} s ago"
else
  fail "worker: ${worker_state:-none} (reason ${worker_reason:--}), heartbeat ${worker_age:--} s ago"
fi

if [[ $offline == 1 ]]; then
  say "back to the normal networks: down, then up -d --no-build --pull never"
  docker compose down --remove-orphans
  COMPOSE_FILE="$base_files" docker compose up -d --no-build --pull never ||
    fail "restarting on the normal networks exited $?"
fi

if ((${#failures[@]})); then
  say "up-check FAILED (${#failures[@]}): see 'docker compose logs <service>'"
  exit 1
fi
say "up-check passed$([[ $offline == 1 ]] && echo ' (offline overlay)')"
