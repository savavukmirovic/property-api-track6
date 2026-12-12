# syntax=docker/dockerfile:1.7

FROM node:26-bookworm-slim AS base
ENV NEXT_TELEMETRY_DISABLED=1 \
    PNPM_PACKAGE_IMPORT_METHOD=copy
RUN npm install -g --allow-scripts=pnpm pnpm@12.18.0
WORKDIR /app

# Local Compose (compose.override.yaml) runs this stage: source mounted over
# src/, dependencies and the built workspace packages stay in the image.
FROM base AS dev
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml turbo.json tsconfig.base.json ./
COPY docker/node-dev-entrypoint.sh ./docker/node-dev-entrypoint.sh
RUN chmod +x ./docker/node-dev-entrypoint.sh
COPY apps ./apps
COPY packages ./packages
# The pnpm store is a build cache, not part of the image, so a reinstall at run time
# downloads every package. Record which lockfile this install matches: the dev
# entrypoint skips its install when nothing changed, and then starts offline.
RUN --mount=type=cache,target=/pnpm/store \
    CI=true pnpm install --frozen-lockfile --store-dir /pnpm/store \
    && sha256sum pnpm-lock.yaml > node_modules/.pnpm-lock.sha256
RUN pnpm --filter @property/shared build \
    && pnpm --filter @property/design-tokens build \
    && chown -R node:node /app
USER node
EXPOSE 3000 3001
CMD ["pnpm", "--filter", "@property/web", "dev"]

FROM dev AS bff-build
USER root
RUN pnpm --filter @property/bff build

FROM node:26-bookworm-slim AS bff
ENV NODE_ENV=production
RUN groupadd --system app && useradd --system --gid app --home-dir /app app
WORKDIR /app
COPY --from=bff-build --chown=app:app /app/apps/bff/package.json apps/bff/package.json
COPY --from=bff-build --chown=app:app /app/apps/bff/dist apps/bff/dist
RUN mkdir -p /app/apps/bff/data && chown -R app:app /app/apps/bff/data
USER app
WORKDIR /app/apps/bff
EXPOSE 3001
CMD ["node", "dist/server.js"]

FROM dev AS web-build
USER root
RUN pnpm --filter @property/web build

FROM node:26-bookworm-slim AS web
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000
RUN groupadd --system app && useradd --system --gid app --home-dir /app app
WORKDIR /app
COPY --from=web-build --chown=app:app /app/apps/web/.next/standalone ./
COPY --from=web-build --chown=app:app /app/apps/web/.next/static apps/web/.next/static
USER app
EXPOSE 3000
CMD ["node", "apps/web/server.js"]
