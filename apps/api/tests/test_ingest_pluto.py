from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.socrata import SocrataClient
from app.schemas.property import Dataset
from app.settings import Settings
from pipelines.ingest_common import parse_rows_updated_at
from pipelines.ingest_pluto import (
    SOCRATA_DATASET_ID,
    iter_pluto_pages,
    pluto_row_from_socrata,
    run_ingest,
)
from tests.conftest import make_settings
from tests.factories.pluto import pluto_socrata_row
from tests.factories.property import CANARY_BBL

CANARY_SOURCE_BBL = "1015590019.00000000"


@asynccontextmanager
async def _pluto_rows(session: AsyncSession, *bbls: str) -> AsyncIterator[int]:
    """Delete the given PLUTO rows and any ingest_runs this test creates."""
    before_id = int(
        (await session.execute(text("SELECT COALESCE(MAX(id), 0) FROM ingest_runs"))).scalar_one()
    )
    for bbl in bbls:
        await session.execute(text("DELETE FROM pluto WHERE bbl = :bbl"), {"bbl": bbl})
    await session.commit()
    try:
        yield before_id
    finally:
        await session.rollback()
        for bbl in bbls:
            await session.execute(text("DELETE FROM pluto WHERE bbl = :bbl"), {"bbl": bbl})
        await session.execute(
            text(
                """
                DELETE FROM ingest_runs
                WHERE dataset = :dataset AND id > :before_id
                """
            ),
            {"dataset": Dataset.PLUTO.value, "before_id": before_id},
        )
        await session.commit()


def _view_or_pages(pages: list[list[dict[str, Any]]]) -> httpx.MockTransport:
    def transport(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(f"/api/views/{SOCRATA_DATASET_ID}.json"):
            return httpx.Response(200, json={"rowsUpdatedAt": 1700000000000})
        if request.url.path.endswith(f"/resource/{SOCRATA_DATASET_ID}.json"):
            offset = int(request.url.params.get("$offset", "0"))
            if 0 <= offset < len(pages):
                return httpx.Response(200, json=pages[offset])
            return httpx.Response(200, json=[])
        raise AssertionError(request.url)

    return httpx.MockTransport(transport)


def test_parse_rows_updated_at_epoch_ms() -> None:
    dt = parse_rows_updated_at({"rowsUpdatedAt": 1700000000000})
    assert dt is not None
    assert dt.tzinfo is not None
    assert dt.year == 2023


def test_parse_rows_updated_at_epoch_seconds_as_socrata_sends_it() -> None:
    """Live /api/views/5zhs-2jue.json value; read as ms it was 1970-01-21."""
    dt = parse_rows_updated_at({"rowsUpdatedAt": 1794130746})
    assert dt == datetime(2026, 11, 8, 9, 39, 6, tzinfo=UTC)


@pytest.mark.parametrize("raw", [None, True, 0, -5, "abc", 1.5e3j])
def test_parse_rows_updated_at_rejects_junk(raw: object) -> None:
    assert parse_rows_updated_at({"rowsUpdatedAt": raw}) is None


def test_pluto_row_from_socrata_normalises_bbl_and_far() -> None:
    mapped, far_unparsed = pluto_row_from_socrata(
        pluto_socrata_row(), ingested_at=datetime.now(tz=UTC)
    )
    assert mapped is not None
    assert far_unparsed == 0
    assert mapped["bbl"] == CANARY_BBL
    assert mapped["zonedist1"] == "R10A"
    assert mapped["builtfar"] == pytest.approx(8.92)
    assert mapped["has_geom"] is True
    assert mapped["lon"] == pytest.approx(-73.9505996)


def test_pluto_row_from_socrata_skips_missing_bbl() -> None:
    ingested_at = datetime.now(tz=UTC)
    assert pluto_row_from_socrata({}, ingested_at=ingested_at) == (None, 0)
    assert pluto_row_from_socrata({"bbl": "not-a-bbl"}, ingested_at=ingested_at) == (None, 0)


def test_pluto_row_from_socrata_skips_invalid_borough_digit() -> None:
    ingested_at = datetime.now(tz=UTC)
    assert pluto_row_from_socrata({"bbl": "0000000000"}, ingested_at=ingested_at) == (None, 0)
    assert pluto_row_from_socrata({"bbl": "9999999999"}, ingested_at=ingested_at) == (None, 0)


async def test_iter_pluto_pages_orders_by_id_and_offsets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pipelines.ingest_pluto.PAGE_SIZE", 1)
    calls: list[dict[str, str]] = []
    second = pluto_socrata_row(bbl="3037880040.00000000", zonedist1="R6B")

    def transport(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith(f"/resource/{SOCRATA_DATASET_ID}.json")
        params = dict(request.url.params)
        calls.append(params)
        offset = int(params.get("$offset", "0"))
        if offset == 0:
            return httpx.Response(200, json=[pluto_socrata_row()])
        if offset == 1:
            return httpx.Response(200, json=[second])
        return httpx.Response(200, json=[])

    pages: list[list[dict[str, object]]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
        client = SocrataClient(http, make_settings())
        async for page in iter_pluto_pages(client, limit=2):
            pages.append(page)

    assert len(pages) == 2
    assert len(pages[0]) == 1
    assert len(pages[1]) == 1
    assert calls[0]["$order"] == ":id"
    assert calls[0]["$limit"] == "1"
    assert calls[0]["$offset"] == "0"
    assert calls[1]["$order"] == ":id"
    assert calls[1]["$offset"] == "1"


async def test_run_ingest_dry_run_writes_nothing(
    db_session: AsyncSession,
    migrated_test_db: Settings,
) -> None:
    async with _pluto_rows(db_session, CANARY_BBL):
        async with httpx.AsyncClient(transport=_view_or_pages([[pluto_socrata_row()]])) as http:
            code = await run_ingest(
                dry_run=True,
                limit=1,
                http=http,
                settings=migrated_test_db,
            )

        assert code == 0
        count = (
            await db_session.execute(
                text("SELECT count(*) FROM pluto WHERE bbl = :bbl"), {"bbl": CANARY_BBL}
            )
        ).scalar_one()
        assert count == 0


async def test_run_ingest_dry_run_leaves_source_as_of_null(
    db_session: AsyncSession,
    migrated_test_db: Settings,
) -> None:
    async with _pluto_rows(db_session, CANARY_BBL) as before_id:
        async with httpx.AsyncClient(transport=_view_or_pages([[pluto_socrata_row()]])) as http:
            await run_ingest(
                dry_run=True,
                limit=1,
                http=http,
                settings=migrated_test_db,
            )

        source_as_of = (
            await db_session.execute(
                text(
                    """
                    SELECT source_as_of
                    FROM ingest_runs
                    WHERE dataset = :dataset
                      AND id > :before_id
                      AND dry_run IS TRUE
                      AND status = 'succeeded'
                    """
                ),
                {"dataset": Dataset.PLUTO.value, "before_id": before_id},
            )
        ).scalar_one()
        assert source_as_of is None


async def test_run_ingest_writes_one_row(
    db_session: AsyncSession,
    migrated_test_db: Settings,
) -> None:
    async with _pluto_rows(db_session, CANARY_BBL):
        async with httpx.AsyncClient(transport=_view_or_pages([[pluto_socrata_row()]])) as http:
            code = await run_ingest(
                dry_run=False,
                limit=1,
                http=http,
                settings=migrated_test_db,
            )

        assert code == 0
        row = (
            await db_session.execute(
                text("SELECT bbl, zonedist1 FROM pluto WHERE bbl = :bbl"),
                {"bbl": CANARY_BBL},
            )
        ).one()
        assert row[0] == CANARY_BBL
        assert row[1] == "R10A"


async def test_run_ingest_is_idempotent(
    db_session: AsyncSession,
    migrated_test_db: Settings,
) -> None:
    async with _pluto_rows(db_session, CANARY_BBL):
        async with httpx.AsyncClient(transport=_view_or_pages([[pluto_socrata_row()]])) as http:
            assert (
                await run_ingest(dry_run=False, limit=1, http=http, settings=migrated_test_db) == 0
            )
            assert (
                await run_ingest(dry_run=False, limit=1, http=http, settings=migrated_test_db) == 0
            )

        count = (
            await db_session.execute(
                text("SELECT count(*) FROM pluto WHERE bbl = :bbl"), {"bbl": CANARY_BBL}
            )
        ).scalar_one()
        assert count == 1


def _same_bbl_two_pages() -> list[list[dict[str, Any]]]:
    return [
        [pluto_socrata_row()],
        [pluto_socrata_row(bbl=CANARY_SOURCE_BBL, zonedist1="R6B")],
    ]


async def test_run_ingest_keeps_one_row_when_same_bbl_is_on_two_pages(
    db_session: AsyncSession,
    migrated_test_db: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("pipelines.ingest_pluto.PAGE_SIZE", 1)
    async with _pluto_rows(db_session, CANARY_BBL):
        async with httpx.AsyncClient(transport=_view_or_pages(_same_bbl_two_pages())) as http:
            await run_ingest(
                dry_run=False,
                limit=2,
                http=http,
                settings=migrated_test_db,
            )

        count = (
            await db_session.execute(
                text("SELECT count(*) FROM pluto WHERE bbl = :bbl"), {"bbl": CANARY_BBL}
            )
        ).scalar_one()
        assert count == 1


async def test_run_ingest_reports_promoted_rowcount_when_same_bbl_is_on_two_pages(
    db_session: AsyncSession,
    migrated_test_db: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("pipelines.ingest_pluto.PAGE_SIZE", 1)
    async with _pluto_rows(db_session, CANARY_BBL) as before_id:
        async with httpx.AsyncClient(transport=_view_or_pages(_same_bbl_two_pages())) as http:
            await run_ingest(
                dry_run=False,
                limit=2,
                http=http,
                settings=migrated_test_db,
            )

        counts = (
            await db_session.execute(
                text(
                    """
                    SELECT rows_fetched, rows_upserted
                    FROM ingest_runs
                    WHERE dataset = :dataset AND id > :before_id
                    ORDER BY id DESC
                    LIMIT 1
                    """
                ),
                {"dataset": Dataset.PLUTO.value, "before_id": before_id},
            )
        ).one()
        assert (counts[0], counts[1]) == (2, 1)
