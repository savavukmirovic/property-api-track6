#!/usr/bin/env bash
# make fresh-clone-test: does a fresh clone come up with `make env` + `docker compose up`?
#
# It clones this repository's HEAD (committed work only) into a temporary folder, runs
# `make env` there, builds every image with `--pull --no-cache`, and runs
# scripts/up-check.sh as the separate compose project property-api-fresh, on other host
# ports. So the clone gets its own empty database, models, corpus and passwords. A pass
# means the demo profile answers 200, the corpus is loaded and the worker is ready.
#
# It downloads what a first `up` downloads (models, NYC code PDFs, Docling models) and
# takes 45 to 120 minutes. BuildKit's cache mounts (uv, pnpm) stay warm from this
# machine's builds; `--no-cache` rebuilds every layer but does not empty them.
#
# The main stack's Track 6 services must be stopped first, for memory:
#     docker compose stop agents corpus-load ollama
# At the end it removes the property-api-fresh containers, volumes and images, and the
# temporary folder (FRESH_KEEP=1 keeps them). It never touches the main project.
#
# The transcript goes to docs/track6/evidence/fresh-clone-<UTC time>.log, with the values
# of the clone's secret keys masked.
set -euo pipefail
cd "$(dirname "$0")/.."
repo=$PWD
project=property-api-fresh
stamp=$(date -u +%Y%m%dT%H%M%SZ)
evidence="$repo/docs/track6/evidence"
log="$evidence/fresh-clone-$stamp.log"

fail() { printf 'fresh-clone-test: %s\n' "$*" >&2; exit 1; }

running=$(docker compose -p property-api ps --status running --services 2>/dev/null || true)
for service in ollama agents corpus-load; do
  if grep -qx "$service" <<<"$running"; then
    fail "the main stack's $service is running; stop it first: docker compose stop agents corpus-load ollama"
  fi
done
if [[ -n $(docker volume ls -q --filter "label=com.docker.compose.project=$project") ]]; then
  fail "volumes of $project are left from an earlier run; remove them: docker compose -p $project down -v"
fi

tmp=$(mktemp -d "${TMPDIR:-/tmp}/property-api-fresh.XXXXXX")
clone="$tmp/property-api"
# shellcheck disable=SC2329  # called by the EXIT trap
cleanup() {
  if [[ ${FRESH_KEEP:-0} == 1 ]]; then
    echo "fresh-clone-test: kept $clone and project $project (FRESH_KEEP=1)"
    return
  fi
  if [[ -d $clone ]]; then
    (cd "$clone" && docker compose -p "$project" down -v --remove-orphans --rmi local) || true
  fi
  rm -rf -- "$tmp"
}
trap cleanup EXIT

git clone --quiet --no-hardlinks "$repo" "$clone"
git -C "$clone" checkout --quiet --detach "$(git rev-parse HEAD)"

# Mask each secret value of the clone's .env (written below) in everything printed.
mask() {
  awk -v envfile="$clone/.env" '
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

cd "$clone"
make env
mkdir -p "$evidence"
exec > >(mask | tee "$log") 2>&1

printf '== fresh clone of %s at %s\n' "$(git rev-parse --short HEAD)" "$stamp"
printf 'host: %s %s, %s CPUs, %s GiB memory, Docker %s\n' "$(uname -s)" "$(uname -m)" \
  "$(nproc)" "$(awk '/MemTotal/ {printf "%.0f", $2 / 1048576}' /proc/meminfo)" \
  "$(docker version --format '{{.Server.Version}}')"
echo "BuildKit cache mounts (uv, pnpm) were warm from this machine's earlier builds."

export COMPOSE_PROJECT_NAME=$project
export POSTGRES_HOST_PORT=${FRESH_DB_PORT:-15432}
export API_HOST_PORT=${FRESH_API_PORT:-18000}
export BFF_HOST_PORT=${FRESH_BFF_PORT:-13001}
export WEB_HOST_PORT=${FRESH_WEB_PORT:-13000}

printf '\n== docker compose build --pull --no-cache\n'
start=$SECONDS
docker compose build --pull --no-cache
printf 'build took %s min\n' $(((SECONDS - start) / 60))

start=$SECONDS
status=0
UP_CHECK_MINUTES=${FRESH_MINUTES:-180} scripts/up-check.sh || status=$?
printf '\n== first up took %s min\n' $(((SECONDS - start) / 60))
if ((status == 0)); then
  printf '== fresh-clone test passed\n'
else
  printf '== fresh-clone test FAILED (up-check exit %s)\n' "$status"
fi
exit "$status"
