"""Refresh the per-lot datasets whose cache window has expired.

Each fetcher owns one ``fetch_key`` (see ``app/datasets/registry.py``). Stale fetchers hit
Socrata in parallel; each result then replaces that lot's set in its own transaction under
an advisory lock, and ``bbl_fetches`` records the status and the payload as-of date
captured at fetch time.

A first fetch for a lot can take several seconds and blocks the request. This is the
documented exception to the "work over one second goes to a task queue" rule: the profile
cannot be served without it, and later requests are answered from the cache.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.socrata import SocrataClient
from app.datasets.registry import cache_ttl
from app.fetchers.base import Lot
from app.repositories.fetches import FetchRecord, FetchRepository, is_fresh
from app.schemas.property import SourceStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class FetchResult:
    """Mapped rows for one lot, ready for the fetcher's repository."""

    rows: list[dict[str, Any]]
    source_as_of: datetime | None
    status: SourceStatus = SourceStatus.OK


class LotFetcher(Protocol):
    @property
    def fetch_key(self) -> str: ...

    async def fetch(self, socrata: SocrataClient, lot: Lot) -> FetchResult: ...

    async def replace(self, session: AsyncSession, bbl: str, rows: list[dict[str, Any]]) -> None:
        """Delete the lot's previous set and upsert ``rows`` on the business key."""
        ...


@dataclass(frozen=True, slots=True)
class FetchOutcome:
    fetch_key: str
    status: SourceStatus
    refreshed: bool
    row_count: int
    source_as_of: datetime | None
    error: str | None = field(default=None)


def _from_record(record: FetchRecord) -> FetchOutcome:
    return FetchOutcome(
        fetch_key=record.fetch_key,
        status=record.status,
        refreshed=False,
        row_count=record.row_count,
        source_as_of=record.source_as_of,
        error=record.error,
    )


async def refresh_lot(
    session: AsyncSession,
    socrata: SocrataClient,
    lot: Lot,
    fetchers: list[LotFetcher],
    *,
    force: bool = False,
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict[str, FetchOutcome]:
    """Bring every fetcher's data for ``lot`` within its cache window. Never raises for a
    source failure: that source's outcome is ``unavailable`` and the others carry on.

    ``dry_run`` fetches and maps but writes nothing (not even ``bbl_fetches``).
    """
    now = now or datetime.now(tz=UTC)
    repo = FetchRepository(session)
    records = await repo.get_many(lot.bbl, [f.fetch_key for f in fetchers])
    await session.commit()

    outcomes: dict[str, FetchOutcome] = {}
    stale: list[LotFetcher] = []
    for fetcher in fetchers:
        record = records.get(fetcher.fetch_key)
        if not force and record is not None and is_fresh(record, cache_ttl(fetcher.fetch_key), now):
            outcomes[fetcher.fetch_key] = _from_record(record)
        else:
            stale.append(fetcher)

    results = await asyncio.gather(*(f.fetch(socrata, lot) for f in stale), return_exceptions=True)
    for fetcher, result in zip(stale, results, strict=True):
        key = fetcher.fetch_key
        if isinstance(result, BaseException):
            if not isinstance(result, Exception):
                raise result
            logger.warning("lot fetch failed bbl=%s fetch_key=%s: %s", lot.bbl, key, result)
            outcomes[key] = await _record_failure(repo, session, lot.bbl, key, result, now, dry_run)
            continue
        if dry_run:
            outcomes[key] = FetchOutcome(
                key, result.status, True, len(result.rows), result.source_as_of
            )
            continue
        try:
            await repo.lock(lot.bbl, key)
            await fetcher.replace(session, lot.bbl, result.rows)
            await repo.record_success(
                lot.bbl,
                key,
                status=result.status,
                source_as_of=result.source_as_of,
                row_count=len(result.rows),
                at=now,
            )
            await session.commit()
        except Exception as exc:
            await session.rollback()
            logger.exception("lot write failed bbl=%s fetch_key=%s", lot.bbl, key)
            outcomes[key] = await _record_failure(repo, session, lot.bbl, key, exc, now, dry_run)
            continue
        outcomes[key] = FetchOutcome(
            key, result.status, True, len(result.rows), result.source_as_of
        )
    return outcomes


async def _record_failure(
    repo: FetchRepository,
    session: AsyncSession,
    bbl: str,
    fetch_key: str,
    exc: Exception,
    now: datetime,
    dry_run: bool,
) -> FetchOutcome:
    error = f"{type(exc).__name__}: {exc}"
    if not dry_run:
        try:
            await repo.lock(bbl, fetch_key)
            await repo.record_failure(bbl, fetch_key, error=error, at=now)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("could not record failure bbl=%s fetch_key=%s", bbl, fetch_key)
    return FetchOutcome(fetch_key, SourceStatus.UNAVAILABLE, True, 0, None, error)
