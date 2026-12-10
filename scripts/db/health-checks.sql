-- One server's health, as lines that start with "ok", "FAIL" or "info". Callers pass
-- the versions the image promises: psql -v postgis_want=3.5.3 -v vector_want=0.8.7
-- (scripts/db/parity.sh and scripts/db/migrate-volume.sh read them from image labels).
\pset format unaligned
\pset tuples_only on
\pset footer off

SELECT CASE WHEN current_setting('server_version_num')::int / 10000 = 17
            THEN 'ok   Postgres ' || current_setting('server_version')
            ELSE 'FAIL Postgres ' || current_setting('server_version') || ', want 17' END;

SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'postgis') AS has_postgis \gset
\if :has_postgis
SELECT CASE WHEN postgis_lib_version() = :'postgis_want'
            THEN 'ok   PostGIS library ' || postgis_lib_version()
            ELSE 'FAIL PostGIS library ' || postgis_lib_version()
                 || ', the image label says ' || :'postgis_want' END;
SELECT CASE WHEN extversion = postgis_lib_version()
            THEN 'ok   PostGIS extension ' || extversion || ' matches the library'
            ELSE 'FAIL PostGIS extension ' || extversion || ', library '
                 || postgis_lib_version() || ': run ALTER EXTENSION postgis UPDATE' END
FROM pg_extension WHERE extname = 'postgis';
SELECT CASE WHEN postgis_full_version() ~* 'need upgrade'
            THEN 'FAIL postgis_full_version() reports an upgrade: ' || postgis_full_version()
            ELSE 'ok   postgis_full_version() needs no upgrade' END;
SELECT 'info ' || postgis_full_version();
\else
SELECT 'FAIL PostGIS is not installed in ' || current_database()
       || ' (migration 0001 creates it)';
\endif

SELECT CASE WHEN count(*) = 0 THEN 'FAIL pgvector is not available'
            WHEN max(default_version) = :'vector_want'
            THEN 'ok   pgvector ' || max(default_version) || ' available'
            ELSE 'FAIL pgvector ' || max(default_version) || ' available, the image label says '
                 || :'vector_want' END
FROM pg_available_extensions WHERE name = 'vector';

SELECT CASE WHEN datcollversion IS NOT DISTINCT FROM pg_database_collation_actual_version(oid)
            THEN 'ok   collation of ' || datname || ' ' || coalesce(datcollversion, 'n/a')
            ELSE 'FAIL collation of ' || datname || ': recorded '
                 || coalesce(datcollversion, 'none') || ', C library '
                 || coalesce(pg_database_collation_actual_version(oid), 'none') END
FROM pg_database
WHERE datallowconn
ORDER BY datname COLLATE "C";

SELECT to_regclass('public.alembic_version') IS NOT NULL AS has_alembic \gset
\if :has_alembic
SELECT 'info Alembic revision ' || coalesce(string_agg(version_num, ', '), 'none')
FROM alembic_version;
\else
SELECT 'info no alembic_version table';
\endif
