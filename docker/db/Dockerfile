# Postgres 17 with pgvector (Track 6) and PostGIS (Track 1), on Debian trixie.
#
# The base is pinned by its multi-arch index digest, so amd64 and arm64 hosts run the
# same release natively. PostGIS comes from PGDG's archive repository, which keeps every
# version it has published, so this exact version stays installable after the main
# repository moves on. `make db-parity` checks the running library against the label.
FROM pgvector/pgvector:0.8.7-pg17-trixie@sha256:89947206f52eac3a9df9b663df7e76987cbdc623be6576b3a524953d568700d7

ARG POSTGIS_VERSION=3.5.3+dfsg-2.pgdg13+1

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates; \
    echo "deb [ signed-by=/usr/local/share/keyrings/postgres.gpg.asc ] https://apt-archive.postgresql.org/pub/repos/apt trixie-pgdg-archive main" \
        > /etc/apt/sources.list.d/pgdg-archive.list; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        "postgresql-${PG_MAJOR}-postgis-3=${POSTGIS_VERSION}" \
        "postgresql-${PG_MAJOR}-postgis-3-scripts=${POSTGIS_VERSION}"; \
    rm -rf /var/lib/apt/lists/*

LABEL org.opencontainers.image.title="property-api-db" \
      org.opencontainers.image.description="Postgres 17 with pgvector and PostGIS for the property API" \
      io.property-api.pgvector-version="0.8.7" \
      io.property-api.postgis-version="${POSTGIS_VERSION}"
