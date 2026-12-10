#!/bin/sh
set -e
cd /app

# Compose dev mounts app source and the lockfile over the image. Reinstall only when
# the lockfile has moved ahead of the last `docker compose build`: the image has no
# pnpm store, so a reinstall downloads every package and needs the network.
if sha256sum -c --status node_modules/.pnpm-lock.sha256 2>/dev/null; then
  echo "node-dev-entrypoint: pnpm-lock.yaml matches the image, skipping pnpm install"
else
  pnpm install --frozen-lockfile
fi
# Token CSS and shared types are rebuilt from the image's sources; no network.
pnpm --filter @property/design-tokens build
pnpm --filter @property/shared build

exec "$@"