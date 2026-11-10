"""bbl_fetches: per-lot fetch bookkeeping (status, freshness, row counts) and its lock."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.property import SourceStatus


@dataclass(frozen=True, slots=True)
class FetchRecord:
    bbl: str
    fetch_key: str
    status: SourceStatus
    last_attempt_at: datetime
    last_success_at: datetime | None
    source_as_of: datetime | None
    row_count: int
    error: str | None


def is_fresh(record: FetchRecord | None, ttl: timedelta, now: datetime) -> bool:
    """True when the last attempt succeeded and its success is younger than ``ttl``.

    A failed last attempt is never fresh, even if an older success is: the next request
    retries, and until one succeeds the section reports ``unavailable``.
    """
    if record is None or record.last_success_at is None:
        return False
    if record.status is SourceStatus.UNAVAILABLE:
        return False
    return now - record.last_success_at < ttl


class FetchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_many(self, bbl: str, fetch_keys: list[str]) -> dict[str, FetchRecord]:
        result = await self._session.execute(
            text(
                """
                SELECT bbl, fetch_key, status, last_attempt_at, last_success_at,
                       source_as_of, row_count, error
                FROM bbl_fetches
                WHERE bbl = :bbl AND fetch_key = ANY(CAST(:keys AS text[]))
                """
            ),
            {"bbl": bbl, "keys": fetch_keys},
        )
        return {
            row.fetch_key: FetchRecord(
                bbl=row.bbl,
                fetch_key=row.fetch_key,
                status=SourceStatus(row.status),
                last_attempt_at=row.last_attempt_at,
                last_success_at=row.last_success_at,
                source_as_of=row.source_as_of,
                row_count=row.row_count,
                error=row.error,
            )
            for row in result
        }

    async def lock(self, bbl: str, fetch_key: str) -> None:
        """Serialise writers of one (lot, dataset) until the transaction ends.

        Two requests refreshing the same lot then replace the set one after the other
        instead of interleaving deletes and inserts.
        """
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"bbl_fetch:{bbl}:{fetch_key}"},
        )

    async def record_success(
        self,
        bbl: str,
        fetch_key: str,
        *,
        status: SourceStatus,
        source_as_of: datetime | None,
        row_count: int,
        at: datetime,
    ) -> None:
        await self._session.execute(
            text(
                """
                INSERT INTO bbl_fetches (
                    bbl, fetch_key, status, last_attempt_at, last_success_at,
                    source_as_of, row_count, error
                )
                VALUES (:bbl, :fetch_key, :status, :at, :at, :source_as_of, :row_count, NULL)
                ON CONFLICT (bbl, fetch_key) DO UPDATE SET
                    status = EXCLUDED.status,
                    last_attempt_at = EXCLUDED.last_attempt_at,
                    last_success_at = EXCLUDED.last_success_at,
                    source_as_of = EXCLUDED.source_as_of,
                    row_count = EXCLUDED.row_count,
                    error = NULL
                WHERE bbl_fetches.last_attempt_at <= EXCLUDED.last_attempt_at
                """
            ),
            {
                "bbl": bbl,
                "fetch_key": fetch_key,
                "status": status.value,
                "at": at,
                "source_as_of": source_as_of,
                "row_count": row_count,
            },
        )

    async def record_failure(self, bbl: str, fetch_key: str, *, error: str, at: datetime) -> None:
        """Mark the source unavailable. Keeps the last success and its payload date."""
        await self._session.execute(
            text(
                """
                INSERT INTO bbl_fetches (bbl, fetch_key, status, last_attempt_at, error)
                VALUES (:bbl, :fetch_key, 'unavailable', :at, :error)
                ON CONFLICT (bbl, fetch_key) DO UPDATE SET
                    status = 'unavailable',
                    last_attempt_at = EXCLUDED.last_attempt_at,
                    error = EXCLUDED.error
                WHERE bbl_fetches.last_attempt_at <= EXCLUDED.last_attempt_at
                """
            ),
            {"bbl": bbl, "fetch_key": fetch_key, "at": at, "error": error[:1000]},
        )
