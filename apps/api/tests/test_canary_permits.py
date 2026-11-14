"""Permits: BIS and DOB NOW unioned with a source discriminator, deduped on the real key."""

import dataclasses
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.canary import CANARY_BBL, CANARY_BIN
from app.clients.socrata import SocrataClient, clear_metadata_cache
from app.datasets.registry import get_config
from app.fetchers.base import Lot, fetch_rows, lot_where
from app.fetchers.permits import (
    PERMIT_FETCHERS,
    dob_now_permit_id,
    map_bis_permit,
    map_dob_now_permit,
)
from app.identity import PaddingStyle
from app.repositories.permits import PermitsRepository
from app.schemas.property import Dataset, PermitSource
from app.services.lot_fetch import refresh_lot
from tests.conftest import make_settings
from tests.factories.canary_socrata import canary_rows, canary_socrata_transport

NOW = datetime(2026, 11, 10, tzinfo=UTC)
CANARY = Lot(bbl=CANARY_BBL, bins=(CANARY_BIN,))
SHARED_BIN_LOT = Lot(bbl="1015597501", bins=(CANARY_BIN,))  # e.g. a condo's billing lot
SWAPPED: dict[str | None, PaddingStyle] = {"bis5": "unpadded", "unpadded": "bis5"}


@pytest.fixture
async def socrata() -> AsyncIterator[SocrataClient]:
    clear_metadata_cache()
    async with httpx.AsyncClient(transport=canary_socrata_transport()) as http:
        yield SocrataClient(http, make_settings())
    clear_metadata_cache()


@pytest.fixture
async def clean(db_session: AsyncSession) -> AsyncIterator[None]:
    async def wipe() -> None:
        lots = {"b": [CANARY_BBL, SHARED_BIN_LOT.bbl]}
        await db_session.execute(text("DELETE FROM dob_permits WHERE bbl = ANY(:b)"), lots)
        await db_session.execute(text("DELETE FROM bbl_fetches WHERE bbl = ANY(:b)"), lots)
        await db_session.commit()

    await wipe()
    yield
    await db_session.rollback()
    await wipe()


def test_dob_now_key_includes_the_renewal_sequence() -> None:
    assert dob_now_permit_id({"work_permit": "M00622248-I1-GC-CX", "sequence_number": "2"}) == (
        "M00622248-I1-GC-CX/2"
    )
    assert dob_now_permit_id({"work_permit": "M00622248-I1-GC-CX"}) == "M00622248-I1-GC-CX"
    assert dob_now_permit_id({"sequence_number": "1"}) is None


def test_recorded_dob_now_rows_are_19_issuances_not_23() -> None:
    rows = canary_rows("rbx6-tga4")
    assert len(rows) == 23
    assert len({dob_now_permit_id(r) for r in rows}) == 19
    assert len({r["work_permit"] for r in rows}) < 19  # work_permit alone would collapse renewals


def test_bis_permit_dates_are_mm_dd_yyyy_and_bounded() -> None:
    row = canary_rows("ipu4-2q9a")[0]
    mapped = map_bis_permit({**row, "issuance_date": "04/17/2007"}, CANARY_BBL, NOW)
    assert mapped is not None
    assert mapped["issued_date"] == date(2007, 4, 17)
    mapped = map_bis_permit({**row, "issuance_date": "04/17/2999"}, CANARY_BBL, NOW)
    assert mapped is not None
    assert mapped["issued_date"] is None


def test_bis_work_type_falls_back_to_permit_type() -> None:
    row = {**canary_rows("ipu4-2q9a")[0], "permit_type": "EW"}
    row.pop("work_type", None)
    mapped = map_bis_permit(row, CANARY_BBL, NOW)
    assert mapped is not None
    assert mapped["work_type"] == "EW"


def test_every_recorded_permit_row_maps() -> None:
    assert all(map_bis_permit(r, CANARY_BBL, NOW) for r in canary_rows("ipu4-2q9a"))
    assert all(map_dob_now_permit(r, CANARY_BBL, NOW) for r in canary_rows("rbx6-tga4"))


@pytest.mark.usefixtures("clean")
async def test_canary_permits_union_both_systems_and_work_continues_after_2019(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    await refresh_lot(db_session, socrata, CANARY, list(PERMIT_FETCHERS))
    permits = await PermitsRepository(db_session).for_lot(CANARY_BBL)

    by_source = {s: [p for p in permits if p.source is s] for s in PermitSource}
    assert len(by_source[PermitSource.BIS]) == len(canary_rows("ipu4-2q9a"))
    assert len(by_source[PermitSource.DOB_NOW]) == 19
    latest_now = max(p.issued_date for p in by_source[PermitSource.DOB_NOW] if p.issued_date)
    assert latest_now.year > 2019, "only BIS would make work look as if it stopped in 2019"
    dated = [p.issued_date for p in permits if p.issued_date is not None]
    assert dated == sorted(dated, reverse=True), "newest first across both systems"


@pytest.mark.usefixtures("clean")
async def test_two_lots_sharing_a_bin_both_keep_their_permits(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    repo = PermitsRepository(db_session)
    await refresh_lot(db_session, socrata, CANARY, list(PERMIT_FETCHERS))
    canary = len(await repo.for_lot(CANARY_BBL))
    await refresh_lot(db_session, socrata, SHARED_BIN_LOT, list(PERMIT_FETCHERS))

    assert len(await repo.for_lot(CANARY_BBL)) == canary, "the second lot took the permits"
    assert len(await repo.for_lot(SHARED_BIN_LOT.bbl)) > 0
    await db_session.commit()


@pytest.mark.usefixtures("clean")
async def test_permit_refetch_is_idempotent(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    await refresh_lot(db_session, socrata, CANARY, list(PERMIT_FETCHERS))
    first = len(await PermitsRepository(db_session).for_lot(CANARY_BBL))
    await refresh_lot(db_session, socrata, CANARY, list(PERMIT_FETCHERS), force=True)
    assert len(await PermitsRepository(db_session).for_lot(CANARY_BBL)) == first


@pytest.mark.parametrize(
    "fetch_key", [Dataset.DOB_PERMITS_BIS.value, Dataset.DOB_PERMITS_NOW.value]
)
async def test_permit_lot_query_fails_if_padding_is_swapped(
    fetch_key: str, socrata: SocrataClient
) -> None:
    config = get_config(fetch_key)
    lot_only = Lot(bbl=CANARY_BBL)
    assert await fetch_rows(socrata, config.socrata_id, lot_where(config, lot_only))
    swapped = dataclasses.replace(config, padding=SWAPPED[config.padding])
    assert await fetch_rows(socrata, config.socrata_id, lot_where(swapped, lot_only)) == []
