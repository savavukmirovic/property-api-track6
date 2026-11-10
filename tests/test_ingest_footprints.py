from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.canary import CANARY_BBL, CANARY_BIN
from app.repositories.identity import IdentityRepository
from app.schemas.property import Dataset
from app.settings import Settings
from pipelines.ingest_common import run_bulk_ingest
from pipelines.ingest_footprints import (
    SELECT,
    SOCRATA_DATASET_ID,
    SPEC,
    clean_bbl,
    footprint_row_from_socrata,
)
from tests.factories.bulk import footprint_socrata_row, paging_transport

NOW = datetime(2026, 11, 10, tzinfo=UTC)
SECOND_BIN = "1050351"


@asynccontextmanager
async def _clean(session: AsyncSession) -> AsyncIterator[int]:
    """Remove the canary-lot footprints and the ingest_runs this test creates."""
    before_id = int(
        (await session.execute(text("SELECT COALESCE(MAX(id), 0) FROM ingest_runs"))).scalar_one()
    )

    async def wipe() -> None:
        await session.execute(
            text("DELETE FROM building_footprints WHERE base_bbl = :bbl OR mappluto_bbl = :bbl"),
            {"bbl": CANARY_BBL},
        )
        await session.execute(
            text("DELETE FROM ingest_runs WHERE dataset = :dataset AND id > :id"),
            {"dataset": Dataset.BUILDING_FOOTPRINTS.value, "id": before_id},
        )
        await session.commit()

    await wipe()
    try:
        yield before_id
    finally:
        await session.rollback()
        await wipe()


async def _count(session: AsyncSession) -> int:
    return int(
        (
            await session.execute(
                text("SELECT count(*) FROM building_footprints WHERE base_bbl = :bbl"),
                {"bbl": CANARY_BBL},
            )
        ).scalar_one()
    )


def test_maps_recorded_footprint() -> None:
    mapped = footprint_row_from_socrata(footprint_socrata_row(), NOW)
    assert mapped is not None
    assert mapped["footprint_id"] == "798073"
    assert mapped["bin"] == CANARY_BIN
    assert mapped["base_bbl"] == CANARY_BBL
    assert mapped["mappluto_bbl"] == CANARY_BBL


@pytest.mark.parametrize("bin_value", ["1000000", "5000000", "", None, "12345"])
def test_skips_placeholder_and_junk_bins(bin_value: str | None) -> None:
    assert footprint_row_from_socrata(footprint_socrata_row(bin=bin_value), NOW) is None


def test_skips_row_without_id() -> None:
    row = footprint_socrata_row()
    del row["doitt_id"]
    assert footprint_row_from_socrata(row, NOW) is None


def test_missing_bbl_fields_are_null_not_an_error() -> None:
    row = footprint_socrata_row()
    del row["base_bbl"]
    del row["mappluto_bbl"]
    mapped = footprint_row_from_socrata(row, NOW)
    assert mapped is not None
    assert (mapped["base_bbl"], mapped["mappluto_bbl"]) == (None, None)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1015590019", CANARY_BBL),
        ("1015590019.00000000", CANARY_BBL),
        ("1999990019", None),  # block 99999: test record
        ("1015599999", "1015599999"),  # lot 9999 is real; only 99999 is a test lot
        ("0000000000", None),
        ("abc", None),
        ("", None),
        (None, None),
    ],
)
def test_clean_bbl(raw: str | None, expected: str | None) -> None:
    assert clean_bbl(raw) == expected


async def test_fetches_only_identity_columns_ordered_by_id(
    migrated_test_db: Settings,
) -> None:
    calls: list[dict[str, str]] = []
    transport = paging_transport(SOCRATA_DATASET_ID, [[footprint_socrata_row()]], calls=calls)
    async with httpx.AsyncClient(transport=transport) as http:
        code = await run_bulk_ingest(
            SPEC, dry_run=True, limit=1, http=http, settings=migrated_test_db
        )
    assert code == 0
    assert calls[0]["$order"] == ":id"
    assert calls[0]["$select"] == SELECT


async def test_dry_run_writes_nothing(db_session: AsyncSession, migrated_test_db: Settings) -> None:
    async with _clean(db_session):
        transport = paging_transport(SOCRATA_DATASET_ID, [[footprint_socrata_row()]])
        async with httpx.AsyncClient(transport=transport) as http:
            await run_bulk_ingest(
                SPEC, dry_run=True, limit=None, http=http, settings=migrated_test_db
            )
        assert await _count(db_session) == 0


async def test_ingest_is_idempotent_and_keeps_every_building_on_the_lot(
    db_session: AsyncSession, migrated_test_db: Settings
) -> None:
    """Two buildings on one lot; the second page repeats the first footprint."""
    pages = [
        [footprint_socrata_row()],
        [footprint_socrata_row(doitt_id="798074", bin=SECOND_BIN)],
        [footprint_socrata_row(), footprint_socrata_row(doitt_id="798075", bin="1000000")],
    ]
    async with _clean(db_session) as before_id:
        for _ in range(2):
            transport = paging_transport(SOCRATA_DATASET_ID, pages)
            async with httpx.AsyncClient(transport=transport) as http:
                code = await run_bulk_ingest(
                    SPEC,
                    dry_run=False,
                    limit=None,
                    http=http,
                    settings=migrated_test_db,
                    page_size=1,
                )
            assert code == 0
            assert await _count(db_session) == 2

        repo = IdentityRepository(db_session)
        assert await repo.bins_for_bbl(CANARY_BBL) == [CANARY_BIN, SECOND_BIN]
        # A neighbouring lot on the same block has no buildings loaded: empty, not the canary's.
        assert await repo.bins_for_bbl("1015590001") == []

        runs = (
            await db_session.execute(
                text(
                    """
                    SELECT rows_fetched, rows_upserted, rows_skipped, source_as_of
                    FROM ingest_runs WHERE dataset = :dataset AND id > :id ORDER BY id
                    """
                ),
                {"dataset": Dataset.BUILDING_FOOTPRINTS.value, "id": before_id},
            )
        ).all()
        # 4 rows fetched; the placeholder-BIN row is skipped; the repeat upserts in place.
        assert [(r[0], r[1], r[2]) for r in runs] == [(4, 2, 1), (4, 2, 1)]
        assert all(r[3] is not None for r in runs)


async def _run(
    settings: Settings, pages: list[list[dict[str, Any]]], *, limit: int | None = None
) -> int:
    transport = paging_transport(SOCRATA_DATASET_ID, pages)
    async with httpx.AsyncClient(transport=transport) as http:
        return await run_bulk_ingest(SPEC, dry_run=False, limit=limit, http=http, settings=settings)


async def test_footprint_whose_bin_becomes_a_placeholder_leaves_the_crosswalk(
    db_session: AsyncSession, migrated_test_db: Settings
) -> None:
    async with _clean(db_session):
        assert await _run(migrated_test_db, [[footprint_socrata_row()]]) == 0
        assert await IdentityRepository(db_session).bins_for_bbl(CANARY_BBL) == [CANARY_BIN]

        assert await _run(migrated_test_db, [[footprint_socrata_row(bin="1000000")]]) == 0
        assert await IdentityRepository(db_session).bins_for_bbl(CANARY_BBL) == []
        assert await _count(db_session) == 0


async def test_limited_run_does_not_claim_dataset_freshness(
    db_session: AsyncSession, migrated_test_db: Settings
) -> None:
    async with _clean(db_session) as before_id:
        assert await _run(migrated_test_db, [[footprint_socrata_row()]], limit=1) == 0
        source_as_of = (
            await db_session.execute(
                text(
                    "SELECT source_as_of FROM ingest_runs "
                    "WHERE dataset = :dataset AND id > :id AND status = 'succeeded'"
                ),
                {"dataset": Dataset.BUILDING_FOOTPRINTS.value, "id": before_id},
            )
        ).scalar_one()
        assert source_as_of is None
        assert await _count(db_session) == 1
