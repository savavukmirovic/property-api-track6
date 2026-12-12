"""Shared helpers for bulk Socrata ingests: paging, retries, ingest_runs bookkeeping.

``run_bulk_ingest`` is the stage-then-promote skeleton used by every bulk job except
PLUTO, which keeps its own copy because it also tracks FAR parse failures and the
PLUTO release version.

``--bbl`` (repeatable) loads a slice: only the rows for those lots, through a ``$where``
the spec builds. Like a ``--limit`` run, a slice never records ``source_as_of``, so the
dataset's freshness stays "not loaded" until a full load.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

import httpx
from sqlalchemy import TextClause, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.socrata import SocrataClient
from app.clients.socrata import parse_rows_updated_at as parse_rows_updated_at  # re-export
from app.db import create_engine, create_sessionmaker
from app.errors import AppError
from app.identity import normalise_bbl_string
from app.settings import Settings, get_settings

if TYPE_CHECKING:
    from sqlalchemy.engine import CursorResult

logger = logging.getLogger(__name__)

PAGE_SIZE = 50_000
MAX_GET_ROWS_RETRIES = 5
INITIAL_BACKOFF_SECONDS = 1.0


async def get_rows_with_retry(
    client: SocrataClient,
    dataset_id: str,
    params: dict[str, str],
) -> list[dict[str, Any]]:
    """One Socrata page, retried with exponential backoff on upstream errors."""
    backoff = INITIAL_BACKOFF_SECONDS
    for attempt in range(MAX_GET_ROWS_RETRIES):
        try:
            return await client.get_rows(dataset_id, params)
        except AppError:
            if attempt + 1 >= MAX_GET_ROWS_RETRIES:
                raise
            logger.warning(
                "socrata page fetch failed dataset=%s attempt=%s/%s; retry in %ss",
                dataset_id,
                attempt + 1,
                MAX_GET_ROWS_RETRIES,
                backoff,
            )
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30.0)
    return []


async def iter_pages(
    client: SocrataClient,
    dataset_id: str,
    *,
    limit: int | None,
    page_size: int = PAGE_SIZE,
    select: str | None = None,
    where: str | None = None,
) -> AsyncIterator[list[dict[str, Any]]]:
    """Yield pages with the mandatory ``$order=:id`` (without it paging drops/repeats rows)."""
    offset = 0
    fetched = 0
    while True:
        remaining = None if limit is None else max(limit - fetched, 0)
        if remaining == 0:
            return
        page_limit = page_size if remaining is None else min(page_size, remaining)
        params = {"$limit": str(page_limit), "$offset": str(offset), "$order": ":id"}
        if select is not None:
            params["$select"] = select
        if where is not None:
            params["$where"] = where
        page = await get_rows_with_retry(client, dataset_id, params)
        if not page:
            return
        if limit is not None and fetched + len(page) > limit:
            page = page[: limit - fetched]
        yield page
        fetched += len(page)
        if limit is not None and fetched >= limit:
            return
        if len(page) < page_limit:
            return
        offset += len(page)


async def start_ingest_run(
    session: AsyncSession,
    *,
    dataset: str,
    dry_run: bool,
) -> int:
    now = datetime.now(tz=UTC)
    result = await session.execute(
        text(
            """
            INSERT INTO ingest_runs (dataset, started_at, dry_run, status)
            VALUES (:dataset, :started_at, :dry_run, 'running')
            RETURNING id
            """
        ),
        {"dataset": dataset, "started_at": now, "dry_run": dry_run},
    )
    run_id = result.scalar_one()
    await session.commit()
    return int(run_id)


async def finish_ingest_run(
    session: AsyncSession,
    *,
    run_id: int,
    status: str,
    rows_fetched: int,
    rows_upserted: int,
    rows_skipped: int,
    source_as_of: datetime | None,
    source_version: str | None,
    error: str | None = None,
) -> None:
    now = datetime.now(tz=UTC)
    await session.execute(
        text(
            """
            UPDATE ingest_runs
            SET finished_at = :finished_at,
                status = :status,
                rows_fetched = :rows_fetched,
                rows_upserted = :rows_upserted,
                rows_skipped = :rows_skipped,
                source_as_of = :source_as_of,
                source_version = :source_version,
                error = :error
            WHERE id = :run_id
            """
        ),
        {
            "run_id": run_id,
            "finished_at": now,
            "status": status,
            "rows_fetched": rows_fetched,
            "rows_upserted": rows_upserted,
            "rows_skipped": rows_skipped,
            "source_as_of": source_as_of,
            "source_version": source_version,
            "error": error,
        },
    )
    await session.commit()


RowMapper = Callable[[dict[str, Any], datetime], dict[str, Any] | None]


def bbl_in(column: str, bbls: Sequence[str], *, numeric: bool) -> str:
    """SoQL ``column in (...)`` for these lots. Each must already be a 10-digit BBL, so
    only digits are interpolated; ``numeric`` for a number column, else quoted text."""
    if not bbls:
        msg = "a slice needs at least one BBL"
        raise ValueError(msg)
    for bbl in bbls:
        if len(bbl) != 10 or not bbl.isdigit():
            msg = f"not a 10-digit BBL: {bbl!r}"
            raise ValueError(msg)
    values = ", ".join(bbls if numeric else (f"'{bbl}'" for bbl in bbls))
    return f"{column} in ({values})"


def parse_bbls(raw: Sequence[str] | None) -> tuple[str, ...]:
    """``--bbl`` values as 10-digit BBLs, each once, in the order given."""
    bbls: list[str] = []
    for value in raw or ():
        bbl = normalise_bbl_string(value)
        if bbl not in bbls:
            bbls.append(bbl)
    return tuple(bbls)


@dataclass(frozen=True, slots=True)
class BulkIngestSpec:
    """One bulk Socrata → warehouse job.

    ``insert_staging_sql`` and ``promote_sql`` both upsert ON CONFLICT on the business
    key, so a key repeated across pages keeps one row and a re-run updates in place.

    A row that ``map_row`` rejects but that still carries a business key (``skipped_key``)
    is deleted from the target by ``delete_skipped_sql`` (bound as ``:keys``). Otherwise a
    record whose upstream value turned to junk would keep its old value forever, and a
    re-run would not match a fresh load of the same snapshot.
    """

    dataset: str
    socrata_id: str
    create_staging_sql: TextClause
    insert_staging_sql: TextClause
    promote_sql: TextClause
    map_row: RowMapper
    select: str | None = None
    skipped_key: Callable[[dict[str, Any]], str | None] | None = None
    delete_skipped_sql: TextClause | None = None
    # The ``$where`` for a slice of lots; None when the dataset has no BBL to slice by.
    slice_where: Callable[[Sequence[str]], str] | None = None


async def run_bulk_ingest(
    spec: BulkIngestSpec,
    *,
    dry_run: bool,
    limit: int | None,
    http: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
    page_size: int = PAGE_SIZE,
    bbls: Sequence[str] = (),
) -> int:
    """Fetch, stage, then promote in one transaction. Returns an exit code (0 ok, 1 failed).

    ``bbls`` loads only those lots (a slice), which never records ``source_as_of``.
    """
    if bbls and spec.slice_where is None:
        msg = f"{spec.dataset} cannot be sliced by BBL"
        raise ValueError(msg)
    where = spec.slice_where(bbls) if bbls and spec.slice_where is not None else None
    settings = settings or get_settings()
    if not dry_run:
        logger.info(
            "%s ingest will write to postgres db=%s host=%s port=%s",
            spec.dataset,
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
    rows_fetched = rows_upserted = rows_skipped = rows_deleted = 0
    skipped_keys: list[str] = []
    ingested_at = datetime.now(tz=UTC)

    try:
        async with sessionmaker() as session:
            run_id = await start_ingest_run(session, dataset=spec.dataset, dry_run=dry_run)
        source_as_of_start = parse_rows_updated_at(await socrata.get_view_metadata(spec.socrata_id))

        async with sessionmaker() as session:
            if not dry_run:
                await session.execute(spec.create_staging_sql)
            staged = False
            async for page in iter_pages(
                socrata,
                spec.socrata_id,
                limit=limit,
                page_size=page_size,
                select=spec.select,
                where=where,
            ):
                rows_fetched += len(page)
                mapped: list[dict[str, Any]] = []
                for row in page:
                    m = spec.map_row(row, ingested_at)
                    if m is not None:
                        mapped.append(m)
                        continue
                    rows_skipped += 1
                    key = spec.skipped_key(row) if spec.skipped_key is not None else None
                    if key is not None:
                        skipped_keys.append(key)
                if not dry_run and mapped:
                    await session.execute(spec.insert_staging_sql, mapped)
                    staged = True
            if not dry_run:
                if staged:
                    promoted = cast("CursorResult[Any]", await session.execute(spec.promote_sql))
                    rows_upserted = int(promoted.rowcount)
                if spec.delete_skipped_sql is not None and skipped_keys:
                    deleted = cast(
                        "CursorResult[Any]",
                        await session.execute(spec.delete_skipped_sql, {"keys": skipped_keys}),
                    )
                    rows_deleted = int(deleted.rowcount)
                await session.commit()

        source_as_of_end = parse_rows_updated_at(await socrata.get_view_metadata(spec.socrata_id))
        if source_as_of_start != source_as_of_end:
            logger.warning(
                "%s rowsUpdatedAt changed during ingest (%s → %s); rows may mix versions",
                spec.dataset,
                source_as_of_start,
                source_as_of_end,
            )
        source_as_of = source_as_of_end or source_as_of_start
        logger.info(
            "%s ingest complete dry_run=%s limit=%s slice=%s rows_fetched=%s rows_upserted=%s "
            "rows_skipped=%s rows_deleted=%s source_freshness=%s",
            spec.dataset,
            dry_run,
            limit,
            ",".join(bbls) or "-",
            rows_fetched,
            rows_upserted,
            rows_skipped,
            rows_deleted,
            source_as_of.isoformat() if source_as_of else "unknown",
        )
        if dry_run:
            logger.info("dry-run: would upsert %s row(s)", rows_fetched - rows_skipped)
        # A --limit or --bbl run loads a slice, so it must not claim the dataset's freshness:
        # the profile's sources[].as_of reads source_as_of from the latest succeeded run.
        full_load = not dry_run and limit is None and not bbls
        async with sessionmaker() as session:
            await finish_ingest_run(
                session,
                run_id=run_id,
                status="succeeded",
                rows_fetched=rows_fetched,
                rows_upserted=rows_upserted,
                rows_skipped=rows_skipped,
                source_as_of=source_as_of if full_load else None,
                source_version=None,
            )
        return 0
    except Exception as exc:
        logger.exception("%s ingest failed", spec.dataset)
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


def build_parser(description: str, *, sliceable: bool = False) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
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
    if sliceable:
        parser.add_argument(
            "--bbl",
            action="append",
            metavar="BBL",
            help="Load only this lot (repeatable). A slice does not record the source date",
        )
    return parser


def bulk_main(spec: BulkIngestSpec, description: str, argv: list[str] | None = None) -> None:
    logging.basicConfig(level=get_settings().log_level, format="%(levelname)s %(message)s")
    args = build_parser(description, sliceable=spec.slice_where is not None).parse_args(argv)
    if args.limit is not None and args.limit < 1:
        print("--limit must be >= 1", file=sys.stderr)
        raise SystemExit(2)
    try:
        bbls = parse_bbls(getattr(args, "bbl", None))
    except ValueError as exc:
        print(f"--bbl: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    raise SystemExit(
        asyncio.run(run_bulk_ingest(spec, dry_run=args.dry_run, limit=args.limit, bbls=bbls))
    )
