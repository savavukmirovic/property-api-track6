"""Read-only checks against the dev database after the bulk jobs ran (`make test-data`)."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.canary import CANARY_BBL, CANARY_BIN
from app.db import create_engine, create_sessionmaker
from app.repositories.identity import IdentityRepository
from app.settings import get_settings

pytestmark = pytest.mark.data


@pytest.fixture
async def dev_session() -> AsyncIterator[AsyncSession]:
    engine = create_engine(get_settings())
    async with create_sessionmaker(engine)() as session:
        yield session
    await engine.dispose()


async def test_canary_crosswalk_returns_its_bin(dev_session: AsyncSession) -> None:
    bins = await IdentityRepository(dev_session).bins_for_bbl(CANARY_BBL)
    assert CANARY_BIN in bins


async def test_footprints_have_no_placeholder_bins(dev_session: AsyncSession) -> None:
    count = (
        await dev_session.execute(
            text("SELECT count(*) FROM building_footprints WHERE bin ~ '^[1-5]000000$'")
        )
    ).scalar_one()
    assert count == 0


async def test_footprint_count_is_plausible(dev_session: AsyncSession) -> None:
    """Socrata had 1,082,972 footprints on 2026-11-10 (17 with placeholder BINs)."""
    count = (
        await dev_session.execute(text("SELECT count(*) FROM building_footprints"))
    ).scalar_one()
    assert 1_000_000 <= count <= 1_200_000


async def test_acris_codes_label_deed_and_mortgage_parties(dev_session: AsyncSession) -> None:
    rows: dict[str, str] = dict(
        (
            await dev_session.execute(
                text(
                    "SELECT doc_type, party1_type || ' | ' || party2_type FROM acris_codes "
                    "WHERE doc_type IN ('DEED', 'MTGE')"
                )
            )
        ).tuples()
    )
    assert "GRANTOR" in rows["DEED"]
    assert "GRANTEE" in rows["DEED"]
    assert "BORROWER" in rows["MTGE"]
