#!/bin/sh
set -e
cd /app

# Compose dev mounts app source and the lockfile over the image. Reinstall only when
# the lockfile has moved ahead of the last `docker compose build`: the image has no
# pnpm store, so a reinstall downloads every package and needs the network.
if sha256sum -c --status node_modules/.pnpm-lock.sha256 2>/dev/null; then
  echo "node-dev-entrypoint: node_modules matches pnpm-lock.yaml, skipping pnpm install"
else
  echo 'node-dev-entrypoint: node_modules does not match pnpm-lock.yaml. Reinstalling,' \
    'which needs the network; `docker compose build web` while online avoids this.' >&2
  pnpm install --frozen-lockfile
  # Later restarts of this container skip the install, so they start offline too.
  sha256sum pnpm-lock.yaml > node_modules/.pnpm-lock.sha256
fi
# Token CSS and shared types are rebuilt from the image's sources; no network.
pnpm --filter @property/design-tokens build
pnpm --filter @property/shared build

exec "$@"