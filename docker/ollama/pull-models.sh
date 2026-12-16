#!/bin/bash
# ollama-pull: put the models Track 6 runs into the ollama-models volume.
#
# Runs in the ollama image, on the `egress` network, with only that volume (and this
# script and models.json, read-only) mounted. It is the only process that ever downloads
# a model. For each tag it reads the pinned manifest digest from models.json, then
# - skips the tag when the manifest on disk has that digest and every blob it names is
#   there: no server and no network, so `docker compose up` works offline;
# - otherwise starts a private Ollama server on loopback, pulls the tag, and checks the
#   digest of what arrived (a library tag can be re-pushed with other weights).
# A tag that models.json does not pin is never pulled.
#
# The digest is the manifest's own sha256, as Ollama reports it. Ollama 0.40 keeps each
# tag as manifests-v2/ollama.com/library/<name>/<tag>, a link to the manifest stored as
# a blob under that digest, and also writes a rewritten copy under
# manifests/registry.ollama.ai/, whose bytes hash to something else. So the v2 entry is
# read when there is one, and the older layout only when there is not (models pulled by
# an older Ollama).
#
# A missing model must not stop `docker compose up`, so unless PULL_STRICT=1 it exits 0
# and says what is missing: a line "ollama-pull: setup incomplete: ..." in its log and
# the same text in $OLLAMA_MODELS/.pull-status. The agents then report the setup as
# incomplete (agents/preflight.py). `make models-pull` sets PULL_STRICT=1.
#
# Environment: OLLAMA_MODELS (the volume), AGENTS_LLM_MODEL, AGENTS_EMBED_MODEL and
# AGENTS_JUDGE_MODEL and AGENTS_VISION_MODEL (the tags the stack runs; empty is off),
# OLLAMA_PULL_EXTRA (more tags, space-separated, for the bench and the evals),
# PULL_MODELS_JSON (default /pull/models.json), PULL_STRICT.
set -euo pipefail

models_dir=${OLLAMA_MODELS:?OLLAMA_MODELS must name the models volume}
pins=${PULL_MODELS_JSON:-/pull/models.json}
export OLLAMA_HOST=127.0.0.1:11434 # the private server listens on loopback only
read -r -a wanted <<<"${AGENTS_LLM_MODEL:-} ${AGENTS_EMBED_MODEL:-} ${AGENTS_JUDGE_MODEL:-} ${AGENTS_VISION_MODEL:-} ${OLLAMA_PULL_EXTRA:-}"
problems=()
server_pid=

say() { printf 'ollama-pull: %s\n' "$*"; }

# models.json keeps one model per line: "<tag>": {"role": "...", "digest": "sha256:<hex>"}
pinned_digest() {
  grep -F "\"$1\":" "$pins" | grep -o 'sha256:[0-9a-f]\{64\}' | head -n 1 | cut -d: -f2 || true
}

manifest_file() {
  local name=${1%%:*} tag=latest v2
  if [[ $1 == *:* ]]; then tag=${1#*:}; fi
  v2="$models_dir/manifests-v2/ollama.com/library/$name/$tag"
  if [[ -e $v2 ]]; then
    printf '%s' "$v2"
  else
    printf '%s/manifests/registry.ollama.ai/library/%s/%s' "$models_dir" "$name" "$tag"
  fi
}

# The digest of the tag's manifest on disk, if every blob it names is there too.
on_disk() {
  local manifest blob
  manifest=$(manifest_file "$1")
  [[ -f $manifest ]] || return 1
  while read -r blob; do
    [[ -f $models_dir/blobs/sha256-${blob#sha256:} ]] || return 1
  done < <(grep -o 'sha256:[0-9a-f]\{64\}' "$manifest")
  sha256sum "$manifest" | cut -d' ' -f1
}

start_server() {
  if [[ -n $server_pid ]]; then return 0; fi
  ollama serve >"${TMPDIR:-/tmp}/ollama-serve.log" 2>&1 &
  server_pid=$!
  for _ in $(seq 1 60); do
    if ollama list >/dev/null 2>&1; then return 0; fi
    kill -0 "$server_pid" 2>/dev/null || break
    sleep 1
  done
  return 1
}

stop_server() {
  if [[ -n $server_pid ]]; then
    kill "$server_pid" 2>/dev/null || true
    wait "$server_pid" 2>/dev/null || true
  fi
}
trap stop_server EXIT

if ((${#wanted[@]} == 0)); then
  problems+=("no model named: set AGENTS_LLM_MODEL and AGENTS_EMBED_MODEL")
fi

for tag in "${wanted[@]}"; do
  expected=$(pinned_digest "$tag")
  if [[ -z $expected ]]; then
    problems+=("$tag is not pinned in models.json, so it is not pulled")
    continue
  fi
  if actual=$(on_disk "$tag") && [[ $actual == "$expected" ]]; then
    say "$tag is present (${expected:0:12})"
    continue
  fi
  if ! start_server; then
    problems+=("could not start a local Ollama server to pull $tag")
    continue
  fi
  say "pulling $tag"
  if ! ollama pull "$tag"; then
    problems+=("the pull of $tag failed (no network?)")
    continue
  fi
  if ! actual=$(on_disk "$tag"); then
    problems+=("$tag is incomplete after the pull")
  elif [[ $actual != "$expected" ]]; then
    problems+=("$tag arrived as ${actual:0:12}, models.json pins ${expected:0:12}: the tag moved")
  else
    say "$tag pulled and verified (${expected:0:12})"
  fi
done

stamp=$(date -u +%Y-%m-%dT%H:%M:%SZ)
if ((${#problems[@]})); then
  joined=$(printf '%s; ' "${problems[@]}")
  joined=${joined%; }
  say "setup incomplete: $joined"
  printf 'incomplete %s: %s\n' "$stamp" "$joined" >"$models_dir/.pull-status"
  if [[ ${PULL_STRICT:-0} == 1 ]]; then exit 1; fi
  exit 0
fi
say "ready: ${wanted[*]}"
printf 'complete %s: %s\n' "$stamp" "${wanted[*]}" >"$models_dir/.pull-status"
