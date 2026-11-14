#!/bin/sh
set -e
cd /app

# Compose dev mounts app source over the image; lockfile and workspace packages can
# move ahead of the last `docker compose build`. Refresh links and token CSS here.
pnpm install --frozen-lockfile
pnpm --filter @property/design-tokens build
pnpm --filter @property/shared build

exec "$@"