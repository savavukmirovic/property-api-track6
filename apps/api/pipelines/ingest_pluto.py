"""Ingest NYC PLUTO (Socrata 64uk-42ks) into the pluto warehouse table.

``--bbl`` (repeatable) loads only those lots. A slice records neither ``source_as_of``
nor the release version, so PLUTO's freshness stays "not loaded" until a full load.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.socrata import SocrataClient
from app.db import create_engine, create_sessionmaker
from app.identity import normalise_bbl_string
from app.schemas.property import Dataset
from app.settings import Settings, get_settings
from pipelines.ingest_common import PAGE_SIZE as DEFAULT_PAGE_SIZE
from pipelines.ingest_common import (
    bbl_in,
    finish_ingest_run,
    iter_pages,
    parse_bbls,
    parse_rows_updated_at,
    start_ingest_run,
)

if TYPE_CHECKING:
    from sqlalchemy.engine import CursorResult

logger = logging.getLogger(__name__)

SOCRATA_DATASET_ID = "64uk-42ks"
PAGE_SIZE = DEFAULT_PAGE_SIZE

FAR_FIELDS = ("builtfar", "residfar", "commfar", "facilfar")


def _parse_float(value: object | None) -> tuple[float | None, bool]:
    """Return (parsed value, unparsable_non_empty)."""
    if value is None:
        return None, False
    if isinstance(value, (int, float)):
        return float(value), False
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None, False
        try:
            return float(stripped), False
        except ValueError:
            return None, True
    return None, False


def _parse_coords(row: dict[str, Any]) -> tuple[float | None, float | None]:
    lat, _ = _parse_float(row.get("latitude"))
    lon, _ = _parse_float(row.get("longitude"))
    return lat, lon


def pluto_row_from_socrata(
    row: dict[str, Any],
    *,
    ingested_at: datetime,
) -> tuple[dict[str, Any] | None, int]:
    """Map one Socrata PLUTO record to bind params. None when BBL is invalid."""
    raw_bbl = row.get("bbl")
    if not isinstance(raw_bbl, str) or not raw_bbl.strip():
        return None, 0
    try:
        bbl = normalise_bbl_string(raw_bbl)
    except ValueError:
        return None, 0
    lat, lon = _parse_coords(row)
    geomsql = lat is not None and lon is not None

    far_unparsed = 0
    far_values: dict[str, float | None] = {}
    for field in FAR_FIELDS:
        parsed, bad = _parse_float(row.get(field))
        far_values[field] = parsed
        if bad:
            far_unparsed += 1

    return (
        {
            "bbl": bbl,
            "address": row.get("address"),
            "zonedist1": row.get("zonedist1"),
            "overlay1": row.get("overlay1"),
            "builtfar": far_values["builtfar"],
            "residfar": far_values["residfar"],
            "commfar": far_values["commfar"],
            "facilfar": far_values["facilfar"],
            "ownername": row.get("ownername"),
            "condono": row.get("condono"),
            "version": row.get("version"),
            "lat": lat,
            "lon": lon,
            "has_geom": geomsql,
            "raw": json.dumps(row),
            "ingested_at": ingested_at,
        },
        far_unparsed,
    )


def slice_where(bbls: Sequence[str]) -> str:
    """The rows of these lots: ``bbl`` is a number column in the source."""
    return bbl_in("bbl", bbls, numeric=True)


def iter_pluto_pages(
    client: SocrataClient,
    *,
    limit: int | None,
    bbls: Sequence[str] = (),
) -> AsyncIterator[list[dict[str, Any]]]:
    """Yield PLUTO pages with mandatory ``$order=:id``; only ``bbls`` when given."""
    where = slice_where(bbls) if bbls else None
    return iter_pages(client, SOCRATA_DATASET_ID, limit=limit, page_size=PAGE_SIZE, where=where)


INSERT_STAGING_SQL = text(
    """
    INSERT INTO pluto_ingest_staging (
        bbl, address, zonedist1, overlay1, builtfar, residfar, commfar, facilfar,
        ownername, condono, version, geom, raw, ingested_at
    )
    VALUES (
        :bbl, :address, :zonedist1, :overlay1, :builtfar, :residfar, :commfar, :facilfar,
        :ownername, :condono, :version,
        CASE
            WHEN :has_geom THEN ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)
            ELSE NULL
        END,
        CAST(:raw AS jsonb), :ingested_at
    )
    ON CONFLICT (bbl) DO UPDATE SET
        address = EXCLUDED.address,
        zonedist1 = EXCLUDED.zonedist1,
        overlay1 = EXCLUDED.overlay1,
        builtfar = EXCLUDED.builtfar,
        residfar = EXCLUDED.residfar,
        commfar = EXCLUDED.commfar,
        facilfar = EXCLUDED.facilfar,
        ownername = EXCLUDED.ownername,
        condono = EXCLUDED.condono,
        version = EXCLUDED.version,
        geom = EXCLUDED.geom,
        raw = EXCLUDED.raw,
        ingested_at = EXCLUDED.ingested_at
    """
)

PROMOTE_STAGING_SQL = text(
    """
    INSERT INTO pluto (
        bbl, address, zonedist1, overlay1, builtfar, residfar, commfar, facilfar,
        ownername, condono, version, geom, raw, ingested_at
    )
    SELECT
        bbl, address, zonedist1, overlay1, builtfar, residfar, commfar, facilfar,
        ownername, condono, version, geom, raw, ingested_at
    FROM pluto_ingest_staging
    ON CONFLICT (bbl) DO UPDATE SET
        address = EXCLUDED.address,
        zonedist1 = EXCLUDED.zonedist1,
        overlay1 = EXCLUDED.overlay1,
        builtfar = EXCLUDED.builtfar,
        residfar = EXCLUDED.residfar,
        commfar = EXCLUDED.commfar,
        facilfar = EXCLUDED.facilfar,
        ownername = EXCLUDED.ownername,
        condono = EXCLUDED.condono,
        version = EXCLUDED.version,
        geom = EXCLUDED.geom,
        raw = EXCLUDED.raw,
        ingested_at = EXCLUDED.ingested_at
    """
)

CREATE_STAGING_SQL = text(
    """
    CREATE TEMP TABLE pluto_ingest_staging (
        LIKE pluto INCLUDING DEFAULTS INCLUDING CONSTRAINTS INCLUDING INDEXES
    ) ON COMMIT DROP
    """
)


async def ensure_staging_table(session: AsyncSession) -> None:
    await session.execute(CREATE_STAGING_SQL)


def map_pluto_page(
    rows: list[dict[str, Any]],
    *,
    ingested_at: datetime,
) -> tuple[list[dict[str, Any]], int, int, list[str]]:
    mapped: list[dict[str, Any]] = []
    skipped = 0
    far_unparsed = 0
    versions: list[str] = []
    for row in rows:
        parsed, row_far = pluto_row_from_socrata(row, ingested_at=ingested_at)
        far_unparsed += row_far
        if parsed is None:
            skipped += 1
            continue
        mapped.append(parsed)
        version = parsed.get("version")
        if version is not None:
            versions.append(str(version))
    return mapped, skipped, far_unparsed, versions


async def insert_staging_batch(
    session: AsyncSession,
    mapped: list[dict[str, Any]],
) -> None:
    if not mapped:
        return
    await session.execute(INSERT_STAGING_SQL, mapped)


def _summarise_pluto_versions(versions: list[str]) -> str | None:
    if not versions:
        return None
    unique = set(versions)
    if len(unique) > 1:
        logger.warning(
            "pluto ingest saw multiple source versions: %s (counts may be uneven)",
            ", ".join(sorted(unique)),
        )
    return max(unique, key=versions.count)


async def run_ingest(
    *,
    dry_run: bool,
    limit: int | None,
    http: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
    bbls: Sequence[str] = (),
) -> int:
    """Fetch PLUTO and upsert. Returns process exit code (0 ok, 1 failed).

    ``bbls`` loads only those lots: a slice records no ``source_as_of`` or version.
    """
    settings = settings or get_settings()
    if not dry_run:
        logger.info(
            "pluto ingest will write to postgres db=%s host=%s port=%s",
            settings.postgres_db,
            settings.postgres_host,
            settings.postgres_port,
        )
    owns_client = http is None
    if http is None:
        http = httpx.AsyncClient(timeout=settings.http_timeout_seconds)
    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    socrata = SocrataClient(http, settings)
    run_id: int | None = None
    rows_fetched = 0
    rows_upserted = 0
    rows_skipped = 0
    far_unparsed = 0
    all_versions: list[str] = []
    staged = False
    ingested_at = datetime.now(tz=UTC)

    try:
        async with sessionmaker() as session:
            run_id = await start_ingest_run(session, dataset=Dataset.PLUTO.value, dry_run=dry_run)

        metadata_start = await socrata.get_view_metadata(SOCRATA_DATASET_ID)
        source_as_of_start = parse_rows_updated_at(metadata_start)

        async with sessionmaker() as session:
            if not dry_run:
                await ensure_staging_table(session)
            async for page in iter_pluto_pages(socrata, limit=limit, bbls=bbls):
                rows_fetched += len(page)
                mapped, skipped, page_far, versions = map_pluto_page(page, ingested_at=ingested_at)
                rows_skipped += skipped
                far_unparsed += page_far
                all_versions.extend(versions)
                if not dry_run and mapped:
                    await insert_staging_batch(session, mapped)
                    staged = True

            if not dry_run:
                if staged:
                    promoted = cast("CursorResult[Any]", await session.execute(PROMOTE_STAGING_SQL))
                    rows_upserted = int(promoted.rowcount)
                await session.commit()

        metadata_end = await socrata.get_view_metadata(SOCRATA_DATASET_ID)
        source_as_of_end = parse_rows_updated_at(metadata_end)
        if source_as_of_start != source_as_of_end:
            logger.warning(
                "pluto rowsUpdatedAt changed during ingest (%s → %s); rows may mix versions",
                source_as_of_start,
                source_as_of_end,
            )

        source_version = _summarise_pluto_versions(all_versions)
        source_as_of = source_as_of_end or source_as_of_start
        freshness = source_as_of.isoformat() if source_as_of else "unknown"
        logger.info(
            "pluto ingest complete dry_run=%s slice=%s rows_fetched=%s rows_upserted=%s "
            "rows_skipped=%s far_unparsed=%s source_freshness=%s",
            dry_run,
            ",".join(bbls) or "-",
            rows_fetched,
            rows_upserted,
            rows_skipped,
            far_unparsed,
            freshness,
        )
        if dry_run and rows_fetched > rows_skipped:
            logger.info(
                "dry-run: would upsert %s row(s)",
                rows_fetched - rows_skipped,
            )

        # A slice must not claim the dataset's freshness or release. (A --limit run still
        # does: a known gap, left as it is, see docs/track6/demo-seed.md.)
        claims_release = not dry_run and not bbls
        finished_run_id = run_id
        if finished_run_id is None:
            msg = "ingest run was not started"
            raise RuntimeError(msg)
        async with sessionmaker() as session:
            await finish_ingest_run(
                session,
                run_id=finished_run_id,
                status="succeeded",
                rows_fetched=rows_fetched,
                rows_upserted=rows_upserted,
                rows_skipped=rows_skipped,
                source_as_of=source_as_of if claims_release else None,
                source_version=source_version if claims_release else None,
            )
        return 0
    except Exception as exc:
        logger.exception("pluto ingest failed")
        if run_id is not None:
            async with sessionmaker() as session:
                await finish_ingest_run(
                    session,
                    run_id=run_id,
                    status="failed",
                    rows_fetched=rows_fetched,
                    rows_upserted=0,
                    rows_skipped=rows_skipped,
                    source_as_of=None,
                    source_version=None,
                    error=str(exc),
                )
        return 1
    finally:
        await engine.dispose()
        if owns_client:
            await http.aclose()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Ingest NYC PLUTO into Postgres")
    parser.add_argument(
        "--dry-run",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Fetch and validate without writing rows (default: true)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="Stop after N source rows (for local testing)",
    )
    parser.add_argument(
        "--bbl",
        action="append",
        metavar="BBL",
        help="Load only this lot (repeatable). A slice does not record the source date",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=get_settings().log_level, format="%(levelname)s %(message)s")
    args = _build_parser().parse_args(argv)
    if args.limit is not None and args.limit < 1:
        print("--limit must be >= 1", file=sys.stderr)
        raise SystemExit(2)
    try:
        bbls = parse_bbls(args.bbl)
    except ValueError as exc:
        print(f"--bbl: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    code = asyncio.run(run_ingest(dry_run=args.dry_run, limit=args.limit, bbls=bbls))
    raise SystemExit(code)


if __name__ == "__main__":
    main()
