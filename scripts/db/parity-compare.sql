-- Run on the old and on the new server by scripts/db/migrate-volume.sh, which diffs the
-- two outputs. Every list is sorted with COLLATE "C": the C library changes between the
-- two images, and with it the order of text under en_US.
--
-- Tables that belong to an extension (PostGIS's spatial_ref_sys) are left out. The
-- extension creates them, so their rows follow the extension version, not the dump.
\pset format unaligned
\pset tuples_only on
\pset footer off
SET TimeZone = 'UTC';
SET DateStyle = 'ISO, MDY';
SET IntervalStyle = 'postgres';
SET extra_float_digits = 1;
SET bytea_output = 'hex';

-- Exact row count and a content hash per table. The hash covers every row's text form,
-- in an order that does not depend on the collation.
SELECT line FROM (
  SELECT 'table ' || format('%I.%I', n.nspname, c.relname)
         || ' rows=' || (xpath('/row/n/text()', query_to_xml(format(
              'SELECT count(*) AS n FROM %I.%I', n.nspname, c.relname),
              false, true, '')))[1]::text
         || ' md5=' || (xpath('/row/h/text()', query_to_xml(format(
              'SELECT md5(coalesce(string_agg(r, '''' ORDER BY r COLLATE "C"), '''')) AS h '
              'FROM (SELECT md5(x::text) AS r FROM %I.%I x) s', n.nspname, c.relname),
              false, true, '')))[1]::text AS line
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind IN ('r', 'p')
    AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
    AND NOT EXISTS (
      SELECT 1 FROM pg_depend d
      WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')
) t ORDER BY line COLLATE "C";

SELECT line FROM (
  SELECT 'sequence ' || format('%I.%I', schemaname, sequencename)
         || ' last=' || coalesce(last_value::text, 'unset') AS line
  FROM pg_sequences
) t ORDER BY line COLLATE "C";

SELECT line FROM (
  SELECT 'index ' || i.indexdef AS line
  FROM pg_indexes i
  WHERE i.schemaname NOT IN ('pg_catalog', 'information_schema')
    AND NOT EXISTS (
      SELECT 1 FROM pg_depend d
      WHERE d.classid = 'pg_class'::regclass
        AND d.objid = format('%I.%I', i.schemaname, i.tablename)::regclass
        AND d.deptype = 'e')
) t ORDER BY line COLLATE "C";

SELECT line FROM (
  SELECT 'constraint ' || c.conrelid::regclass::text || ' ' || c.conname || ' '
         || pg_get_constraintdef(c.oid) AS line
  FROM pg_constraint c
  WHERE c.conrelid <> 0
    AND c.connamespace NOT IN ('pg_catalog'::regnamespace, 'information_schema'::regnamespace)
    AND NOT EXISTS (
      SELECT 1 FROM pg_depend d
      WHERE d.classid = 'pg_class'::regclass AND d.objid = c.conrelid AND d.deptype = 'e')
) t ORDER BY line COLLATE "C";

SELECT line FROM (
  SELECT 'view ' || format('%I.%I', schemaname, viewname) AS line
  FROM pg_views
  WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
    AND NOT EXISTS (
      SELECT 1 FROM pg_depend d
      WHERE d.classid = 'pg_class'::regclass
        AND d.objid = format('%I.%I', schemaname, viewname)::regclass
        AND d.deptype = 'e')
) t ORDER BY line COLLATE "C";

SELECT line FROM (
  SELECT 'trigger ' || t.tgrelid::regclass::text || ' ' || t.tgname AS line
  FROM pg_trigger t
  WHERE NOT t.tgisinternal
) t ORDER BY line COLLATE "C";

SELECT line FROM (
  SELECT 'function ' || p.oid::regprocedure::text AS line
  FROM pg_proc p
  JOIN pg_namespace n ON n.oid = p.pronamespace
  WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
    AND NOT EXISTS (
      SELECT 1 FROM pg_depend d
      WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')
) t ORDER BY line COLLATE "C";

SELECT line FROM (
  SELECT 'extension ' || extname AS line FROM pg_extension
) t ORDER BY line COLLATE "C";

SELECT line FROM (
  SELECT 'role ' || rolname || ' superuser=' || rolsuper::text AS line
  FROM pg_roles
  WHERE rolname !~ '^pg_'
) t ORDER BY line COLLATE "C";

SELECT line FROM (
  SELECT 'database ' || datname AS line FROM pg_database WHERE NOT datistemplate
) t ORDER BY line COLLATE "C";
