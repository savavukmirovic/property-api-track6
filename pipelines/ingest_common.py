"""Shared helpers for bulk Socrata ingests (ingest_runs bookkeeping)."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def parse_rows_updated_at(metadata: dict[str, Any]) -> datetime | None:
    """Socrata view metadata ``rowsUpdatedAt`` (epoch ms) → timezone-aware UTC."""
    raw = metadata.get("rowsUpdatedAt")
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        ms = int(raw)
    elif isinstance(raw, str) and raw.strip().isdigit():
        ms = int(raw.strip())
    else:
        return None
    return datetime.fromtimestamp(ms / 1000.0, tz=UTC)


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
