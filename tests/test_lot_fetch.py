"""refresh_lot: TTL skip, parallel refetch, replace-the-set, failure → unavailable."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.canary import CANARY_BBL, CANARY_BIN
from app.clients.socrata import SocrataClient
from app.datasets.registry import cache_ttl
from app.errors import AppError
from app.fetchers.base import Lot
from app.repositories.fetches import FetchRecord, FetchRepository, is_fresh
from app.schemas.errors import ErrorCode
from app.schemas.property import Dataset, SourceStatus
from app.services.lot_fetch import FetchResult, refresh_lot
from tests.conftest import make_settings

KEY = Dataset.HPD_VIOLATIONS.value
OTHER_KEY = Dataset.ECB_VIOLATIONS.value
NOW = datetime(2026, 11, 10, 12, tzinfo=UTC)
AS_OF = datetime(2026, 11, 9, tzinfo=UTC)
LOT = Lot(bbl=CANARY_BBL, bins=(CANARY_BIN,))


@dataclass
class FakeFetcher:
    """Serves canned rows; ``replace`` keeps the latest set in memory."""

    fetch_key: str
    rows: list[dict[str, Any]] = field(default_factory=lambda: [{"id": "a"}, {"id": "b"}])
    fail_fetch: Exception | None = None
    fail_replace: Exception | None = None
    status: SourceStatus = SourceStatus.OK
    fetch_calls: int = 0
    stored: list[dict[str, Any]] | None = None

    async def fetch(self, socrata: SocrataClient, lot: Lot) -> FetchResult:
        self.fetch_calls += 1
        if self.fail_fetch is not None:
            raise self.fail_fetch
        return FetchResult(rows=list(self.rows), source_as_of=AS_OF, status=self.status)

    async def replace(self, session: AsyncSession, bbl: str, rows: list[dict[str, Any]]) -> None:
        await session.execute(text("SELECT 1"))
        if self.fail_replace is not None:
            raise self.fail_replace
        self.stored = list(rows)


@pytest.fixture
async def socrata() -> AsyncIterator[SocrataClient]:
    def no_network(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"fake fetchers must not call Socrata: {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as http:
        yield SocrataClient(http, make_settings())


@pytest.fixture
async def clean(db_session: AsyncSession) -> AsyncIterator[None]:
    async def wipe() -> None:
        await db_session.execute(text("DELETE FROM bbl_fetches WHERE bbl = :b"), {"b": CANARY_BBL})
        await db_session.commit()

    await wipe()
    yield
    await db_session.rollback()
    await wipe()


async def _record(session: AsyncSession, key: str = KEY) -> FetchRecord:
    records = await FetchRepository(session).get_many(CANARY_BBL, [key])
    await session.commit()
    return records[key]


@pytest.mark.usefixtures("clean")
async def test_first_fetch_writes_rows_and_records_payload_as_of(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    fetcher = FakeFetcher(KEY)
    outcomes = await refresh_lot(db_session, socrata, LOT, [fetcher], now=NOW)

    assert outcomes[KEY].status is SourceStatus.OK
    assert outcomes[KEY].refreshed
    assert outcomes[KEY].row_count == 2
    assert fetcher.stored == [{"id": "a"}, {"id": "b"}]
    record = await _record(db_session)
    assert (record.status, record.row_count, record.source_as_of) == (SourceStatus.OK, 2, AS_OF)
    assert record.last_success_at == NOW


@pytest.mark.usefixtures("clean")
async def test_fresh_cache_is_not_refetched(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    fetcher = FakeFetcher(KEY)
    await refresh_lot(db_session, socrata, LOT, [fetcher], now=NOW)
    later = NOW + cache_ttl(KEY) - timedelta(minutes=1)
    outcomes = await refresh_lot(db_session, socrata, LOT, [fetcher], now=later)

    assert fetcher.fetch_calls == 1
    assert not outcomes[KEY].refreshed
    assert outcomes[KEY].source_as_of == AS_OF


@pytest.mark.usefixtures("clean")
async def test_expired_cache_is_refetched_and_replaces_the_set(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    fetcher = FakeFetcher(KEY)
    await refresh_lot(db_session, socrata, LOT, [fetcher], now=NOW)
    fetcher.rows = [{"id": "c"}]
    later = NOW + cache_ttl(KEY)
    outcomes = await refresh_lot(db_session, socrata, LOT, [fetcher], now=later)

    assert fetcher.fetch_calls == 2
    assert fetcher.stored == [{"id": "c"}]
    assert outcomes[KEY].row_count == 1
    assert (await _record(db_session)).row_count == 1


@pytest.mark.usefixtures("clean")
async def test_failed_refetch_marks_only_that_source_unavailable(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    failing = FakeFetcher(KEY)
    healthy = FakeFetcher(OTHER_KEY)
    await refresh_lot(db_session, socrata, LOT, [failing, healthy], now=NOW)

    failing.fail_fetch = AppError(ErrorCode.UPSTREAM_UNAVAILABLE, "socrata down")
    later = NOW + cache_ttl(KEY)
    outcomes = await refresh_lot(db_session, socrata, LOT, [failing, healthy], now=later)

    assert outcomes[KEY].status is SourceStatus.UNAVAILABLE
    assert "socrata down" in (outcomes[KEY].error or "")
    assert outcomes[OTHER_KEY].status is SourceStatus.OK
    record = await _record(db_session)
    # Stale cache + failed refetch → unavailable, but the last good capture is kept.
    assert record.status is SourceStatus.UNAVAILABLE
    assert record.last_success_at == NOW
    assert record.source_as_of == AS_OF
    assert record.last_attempt_at == later


@pytest.mark.usefixtures("clean")
async def test_unavailable_source_is_retried_on_the_next_request(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    fetcher = FakeFetcher(KEY, fail_fetch=RuntimeError("boom"))
    await refresh_lot(db_session, socrata, LOT, [fetcher], now=NOW)
    fetcher.fail_fetch = None
    outcomes = await refresh_lot(
        db_session, socrata, LOT, [fetcher], now=NOW + timedelta(seconds=5)
    )

    assert fetcher.fetch_calls == 2
    assert outcomes[KEY].status is SourceStatus.OK


@pytest.mark.usefixtures("clean")
async def test_failed_write_rolls_back_and_reports_unavailable(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    fetcher = FakeFetcher(KEY, fail_replace=RuntimeError("constraint violated"))
    outcomes = await refresh_lot(db_session, socrata, LOT, [fetcher], now=NOW)

    assert outcomes[KEY].status is SourceStatus.UNAVAILABLE
    assert fetcher.stored is None
    assert (await _record(db_session)).status is SourceStatus.UNAVAILABLE


@pytest.mark.usefixtures("clean")
async def test_not_covered_is_recorded_as_such(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    fetcher = FakeFetcher(KEY, rows=[], status=SourceStatus.NOT_COVERED)
    outcomes = await refresh_lot(db_session, socrata, LOT, [fetcher], now=NOW)

    assert outcomes[KEY].status is SourceStatus.NOT_COVERED
    assert (await _record(db_session)).status is SourceStatus.NOT_COVERED


@pytest.mark.usefixtures("clean")
async def test_dry_run_writes_nothing(db_session: AsyncSession, socrata: SocrataClient) -> None:
    fetcher = FakeFetcher(KEY)
    outcomes = await refresh_lot(db_session, socrata, LOT, [fetcher], dry_run=True, now=NOW)

    assert outcomes[KEY].row_count == 2
    assert fetcher.stored is None
    records = await FetchRepository(db_session).get_many(CANARY_BBL, [KEY])
    assert records == {}


def _record_with(status: SourceStatus, success_age: timedelta | None) -> FetchRecord:
    return FetchRecord(
        bbl=CANARY_BBL,
        fetch_key=KEY,
        status=status,
        last_attempt_at=NOW,
        last_success_at=None if success_age is None else NOW - success_age,
        source_as_of=AS_OF,
        row_count=1,
        error=None,
    )


def test_is_fresh() -> None:
    ttl = timedelta(days=7)
    assert not is_fresh(None, ttl, NOW)
    assert is_fresh(_record_with(SourceStatus.OK, timedelta(days=6)), ttl, NOW)
    assert not is_fresh(_record_with(SourceStatus.OK, timedelta(days=7)), ttl, NOW)
    assert is_fresh(_record_with(SourceStatus.NOT_COVERED, timedelta(days=1)), ttl, NOW)
    assert not is_fresh(_record_with(SourceStatus.UNAVAILABLE, timedelta(days=1)), ttl, NOW)
    assert not is_fresh(_record_with(SourceStatus.OK, None), ttl, NOW)
