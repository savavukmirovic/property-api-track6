#!/usr/bin/env bash
# make reviewer EMAIL=... NAME="...": create or replace the reviewer account in .env and
# print its password once (apps/bff/scripts/make-reviewer.ts). Run it in your own terminal.
#
# With pnpm and the workspace's node_modules on this machine it runs here. Otherwise (a
# fresh clone without Node) it runs in the repo's node dev image, built once, with no
# network and only .env mounted.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -z ${EMAIL:-} || -z ${NAME:-} ]]; then
  echo 'usage: make reviewer EMAIL=reviewer@example.com NAME="Ana Reviewer"' >&2
  exit 2
fi
if [[ ! -f .env ]]; then
  echo "make reviewer: no .env here; run make env first" >&2
  exit 2
fi
args=(--email "$EMAIL" --name "$NAME")

if command -v pnpm >/dev/null 2>&1 && [[ -d node_modules ]]; then
  exec pnpm --filter @property/bff exec tsx scripts/make-reviewer.ts --env-file "$PWD/.env" "${args[@]}"
fi

image=property-api-node-dev
echo "make reviewer: no pnpm workspace here; running it in Docker ($image)" >&2
docker build --quiet --target dev -f docker/node.Dockerfile -t "$image" . >/dev/null
tty=()
if [[ -t 0 && -t 1 ]]; then tty=(-it); fi
# ${tty[@]+...}: bash 3.2 (macOS) calls an empty array unbound under set -u.
exec docker run --rm ${tty[@]+"${tty[@]}"} --network none -v "$PWD/.env:/run/reviewer/.env" "$image" \
  pnpm --filter @property/bff exec tsx scripts/make-reviewer.ts --env-file /run/reviewer/.env "${args[@]}"
