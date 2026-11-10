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
        previous = records.get(key)
        if isinstance(result, BaseException):
            if not isinstance(result, Exception):
                raise result
            logger.warning("lot fetch failed bbl=%s fetch_key=%s: %s", lot.bbl, key, result)
            error = f"{type(result).__name__}: {result}"
            outcomes[key] = await _record_failure(session, lot.bbl, key, error, now, dry_run)
            continue
        problem = _suspect(result, previous)
        if problem is not None:
            logger.warning("lot fetch rejected bbl=%s fetch_key=%s: %s", lot.bbl, key, problem)
            outcomes[key] = await _record_failure(session, lot.bbl, key, problem, now, dry_run)
            continue
        if dry_run:
            outcomes[key] = FetchOutcome(
                key, result.status, True, len(result.rows), result.source_as_of
            )
            continue
        outcomes[key] = await _write(session, fetcher, lot.bbl, result, now)
    return outcomes


def _suspect(result: FetchResult, previous: FetchRecord | None) -> str | None:
    """Why a successful fetch must not replace the cached set, or None if it may.

    An empty lot-query result is a suspected bug, not a finding: when the lot had rows
    before, an empty answer (a renamed column, a new borough spelling) would delete them
    and make the building look clean. A first-ever empty result is accepted.
    """
    if result.status is SourceStatus.UNAVAILABLE:
        return "fetcher reported the source unavailable"
    if (
        result.status is SourceStatus.OK
        and not result.rows
        and previous is not None
        and previous.row_count > 0
    ):
        return f"suspect empty result: the lot had {previous.row_count} row(s) before"
    return None


async def _newer_attempt(
    repo: FetchRepository, bbl: str, fetch_key: str, now: datetime
) -> FetchRecord | None:
    """The current record if a request that started after ``now`` already wrote it."""
    current = (await repo.get_many(bbl, [fetch_key])).get(fetch_key)
    if current is not None and current.last_attempt_at > now:
        return current
    return None


async def _write(
    session: AsyncSession,
    fetcher: LotFetcher,
    bbl: str,
    result: FetchResult,
    now: datetime,
) -> FetchOutcome:
    """Replace the lot's set under the lock, unless a newer request already did."""
    repo = FetchRepository(session)
    key = fetcher.fetch_key
    try:
        await repo.lock(bbl, key)
        newer = await _newer_attempt(repo, bbl, key, now)
        if newer is not None:
            await session.rollback()
            return _from_record(newer)
        await fetcher.replace(session, bbl, result.rows)
        await repo.record_success(
            bbl,
            key,
            status=result.status,
            source_as_of=result.source_as_of,
            row_count=len(result.rows),
            at=now,
        )
        await session.commit()
    except Exception as exc:
        await _safe_rollback(session)
        logger.exception("lot write failed bbl=%s fetch_key=%s", bbl, key)
        error = f"{type(exc).__name__}: {exc}"
        return await _record_failure(session, bbl, key, error, now, dry_run=False)
    return FetchOutcome(key, result.status, True, len(result.rows), result.source_as_of)


async def _record_failure(
    session: AsyncSession,
    bbl: str,
    fetch_key: str,
    error: str,
    now: datetime,
    dry_run: bool,
) -> FetchOutcome:
    """Mark the source unavailable, unless a newer request already recorded its own result.

    The outcome carries the last good capture (``source_as_of``, ``row_count``) still in
    ``bbl_fetches``, so an unavailable section can still say how old its data is.
    """
    repo = FetchRepository(session)
    retained: FetchRecord | None = None
    try:
        if not dry_run:
            await repo.lock(bbl, fetch_key)
            newer = await _newer_attempt(repo, bbl, fetch_key, now)
            if newer is not None:
                await session.rollback()
                return _from_record(newer)
            await repo.record_failure(bbl, fetch_key, error=error, at=now)
        retained = (await repo.get_many(bbl, [fetch_key])).get(fetch_key)
        await session.commit()
    except Exception:
        await _safe_rollback(session)
        logger.exception("could not record failure bbl=%s fetch_key=%s", bbl, fetch_key)
    return FetchOutcome(
        fetch_key,
        SourceStatus.UNAVAILABLE,
        True,
        retained.row_count if retained is not None else 0,
        retained.source_as_of if retained is not None else None,
        error,
    )


async def _safe_rollback(session: AsyncSession) -> None:
    """Roll back without letting a broken connection escape ``refresh_lot``."""
    try:
        await session.rollback()
    except Exception:
        logger.exception("rollback failed")
