"""What the Track 6 agents know about a lot's violations: the API's cache, never the sources.

The profile (``app.services.property``) refetches a source whose copy is past its TTL. This
read never does: it runs offline, and a report must cite the records as they were stored.
Each source says instead how old its records are, and whether they are stale.
"""

from collections.abc import Mapping
from datetime import UTC, datetime

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.datasets.registry import DOB_SAFETY_VIOLATIONS_KEY, cache_ttl
from app.db import begin_snapshot
from app.errors import AppError
from app.repositories.fetches import FetchRecord, FetchRepository, is_fresh
from app.repositories.violations import ViolationsRepository
from app.schemas.errors import ErrorCode
from app.schemas.property import Dataset, SourceStatus
from app.schemas.violation_records import SourceSnapshot, ViolationRecords, ViolationSource

# The bbl_fetches key behind each source, in the order the response lists them.
FETCH_KEYS: Mapping[ViolationSource, str] = {
    ViolationSource.DOB_BIS: Dataset.DOB_VIOLATIONS.value,
    ViolationSource.DOB_NOW: DOB_SAFETY_VIOLATIONS_KEY,
    ViolationSource.ECB: Dataset.ECB_VIOLATIONS.value,
    ViolationSource.HPD: Dataset.HPD_VIOLATIONS.value,
}


def source_snapshot(
    source: ViolationSource, record: FetchRecord | None, now: datetime
) -> SourceSnapshot:
    """How old a source's records are, from its fetch record (None: never fetched)."""
    if record is None:
        return SourceSnapshot(
            source=source,
            status=SourceStatus.UNAVAILABLE,
            as_of=None,
            source_as_of=None,
            stale=True,
        )
    return SourceSnapshot(
        source=source,
        status=record.status,
        as_of=record.last_success_at,
        source_as_of=record.source_as_of,
        stale=not is_fresh(record, cache_ttl(FETCH_KEYS[source]), now),
    )


async def get_violation_records(
    session: AsyncSession, bbl: str, *, now: datetime | None = None
) -> ViolationRecords:
    """Every cached violation of the lot and each source's age, from one snapshot.

    A lot that no violation source was ever fetched for successfully is ``not_found``:
    there is nothing to read, and this read will not fetch it.
    """
    read_at = now or datetime.now(UTC)
    try:
        await begin_snapshot(session)
        fetches = await FetchRepository(session).get_many(bbl, list(FETCH_KEYS.values()))
        if not any(record.last_success_at is not None for record in fetches.values()):
            raise AppError(
                ErrorCode.NOT_FOUND,
                f"No violations have been fetched for BBL {bbl}. Open its profile once "
                "while online; this endpoint never fetches.",
            )
        records = await ViolationsRepository(session).records(bbl)
    except (OSError, SQLAlchemyError) as exc:
        # asyncpg raises a refused connection as a plain OSError, which SQLAlchemy does not wrap.
        raise AppError(ErrorCode.DB_UNAVAILABLE, "Database is not reachable or not ready") from exc
    return ViolationRecords(
        bbl=bbl,
        read_at=read_at,
        sources=[source_snapshot(s, fetches.get(key), read_at) for s, key in FETCH_KEYS.items()],
        records=records,
    )
