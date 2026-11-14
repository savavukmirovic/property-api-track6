"""Module 2 acceptance: the canary building is dirty in DOB, ECB and HPD.

Runs the real fetchers and repositories against the recorded canary rows, served by a
mock that matches block/lot as exact strings (Socrata's behaviour on text columns).
"""

import dataclasses
from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.canary import CANARY_BBL, CANARY_BIN
from app.clients.socrata import SocrataClient, clear_metadata_cache
from app.datasets.registry import DOB_SAFETY_VIOLATIONS_KEY, get_config
from app.fetchers.base import Lot, fetch_rows, lot_where
from app.fetchers.violations import VIOLATION_FETCHERS
from app.identity import PaddingStyle
from app.repositories.violations import ViolationsRepository
from app.schemas.property import Dataset, SourceStatus
from app.services.lot_fetch import refresh_lot
from tests.conftest import make_settings
from tests.factories.canary_socrata import canary_rows, canary_socrata_transport

CANARY = Lot(bbl=CANARY_BBL, bins=(CANARY_BIN,))
# A second lot resolving to the canary's BIN, as a condo's billing lot does for its tax lot
# (bins_for_bbl matches base_bbl OR mappluto_bbl). Its own block/lot matches nothing, so
# every record reaches it through the BIN.
SHARED_BIN_LOT = Lot(bbl="1015597501", bins=(CANARY_BIN,))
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
        for table in ("dob_violations", "ecb_violations", "hpd_violations", "bbl_fetches"):
            await db_session.execute(
                text(f"DELETE FROM {table} WHERE bbl = ANY(:bbls)"),  # noqa: S608 - fixed names
                {"bbls": [CANARY_BBL, SHARED_BIN_LOT.bbl]},
            )
        await db_session.commit()

    await wipe()
    yield
    await db_session.rollback()
    await wipe()


async def _sections(session: AsyncSession) -> tuple[int, int, int]:
    repo = ViolationsRepository(session)
    counts = (len(await repo.dob(CANARY_BBL)), len(await repo.ecb(CANARY_BBL)))
    result = (*counts, len(await repo.hpd(CANARY_BBL)))
    await session.commit()
    return result


@pytest.mark.usefixtures("clean")
async def test_canary_has_violations_from_all_three_sources(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    outcomes = await refresh_lot(db_session, socrata, CANARY, list(VIOLATION_FETCHERS))

    assert {o.status for o in outcomes.values()} == {SourceStatus.OK}
    dob, ecb, hpd = await _sections(db_session)
    assert dob > 0, "DOB violations empty for the canary: suspect padding or query"
    assert ecb > 0, "ECB violations empty for the canary: suspect padding or query"
    assert hpd > 0, "HPD violations empty for the canary: suspect padding or query"
    # Every recorded row lands: DOB is BIS + DOB NOW Safety.
    assert (dob, ecb, hpd) == (
        len(canary_rows("3h2n-5cm9")) + len(canary_rows("855j-jady")),
        len(canary_rows("6bgk-3dad")),
        len(canary_rows("wvxf-dwi5")),
    )


@pytest.mark.usefixtures("clean")
async def test_refetch_replaces_the_set_without_duplicating(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    await refresh_lot(db_session, socrata, CANARY, list(VIOLATION_FETCHERS))
    first = await _sections(db_session)
    outcomes = await refresh_lot(db_session, socrata, CANARY, list(VIOLATION_FETCHERS), force=True)
    # The second write must succeed (a plain INSERT would hit the key and fail).
    assert {o.status for o in outcomes.values()} == {SourceStatus.OK}
    assert all(o.refreshed for o in outcomes.values())
    assert await _sections(db_session) == first


@pytest.mark.usefixtures("clean")
async def test_two_lots_sharing_a_bin_both_keep_their_violations(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    """A record matched by two lots is stored for each; fetching one never empties the other."""
    await refresh_lot(db_session, socrata, CANARY, list(VIOLATION_FETCHERS))
    canary_counts = await _sections(db_session)
    await refresh_lot(db_session, socrata, SHARED_BIN_LOT, list(VIOLATION_FETCHERS))

    assert await _sections(db_session) == canary_counts, "the second lot took the canary's rows"
    repo = ViolationsRepository(db_session)
    shared = (
        len(await repo.dob(SHARED_BIN_LOT.bbl)),
        len(await repo.ecb(SHARED_BIN_LOT.bbl)),
        len(await repo.hpd(SHARED_BIN_LOT.bbl)),
    )
    await db_session.commit()
    assert all(n > 0 for n in shared)

    # And back: refetching the canary must not empty the second lot.
    await refresh_lot(db_session, socrata, CANARY, list(VIOLATION_FETCHERS), force=True)
    assert len(await repo.hpd(SHARED_BIN_LOT.bbl)) == shared[2]
    await db_session.commit()


@pytest.mark.usefixtures("clean")
async def test_records_removed_upstream_leave_the_lot_on_refetch(
    db_session: AsyncSession,
) -> None:
    """Replace-the-set, not upsert-only: a record gone from the source goes from the lot."""
    clear_metadata_cache()
    async with httpx.AsyncClient(transport=canary_socrata_transport()) as http:
        await refresh_lot(
            db_session, SocrataClient(http, make_settings()), CANARY, list(VIOLATION_FETCHERS)
        )
    dob, ecb, hpd = await _sections(db_session)

    clear_metadata_cache()
    transport = canary_socrata_transport(drop={"6bgk-3dad": 2, "wvxf-dwi5": 1})
    async with httpx.AsyncClient(transport=transport) as http:
        outcomes = await refresh_lot(
            db_session,
            SocrataClient(http, make_settings()),
            CANARY,
            list(VIOLATION_FETCHERS),
            force=True,
        )
    clear_metadata_cache()

    assert {o.status for o in outcomes.values()} == {SourceStatus.OK}
    assert await _sections(db_session) == (dob, ecb - 2, hpd - 1)


@pytest.mark.usefixtures("clean")
async def test_sections_carry_normalised_fields(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    await refresh_lot(db_session, socrata, CANARY, list(VIOLATION_FETCHERS))
    repo = ViolationsRepository(db_session)
    hpd = await repo.hpd(CANARY_BBL)
    ecb = await repo.ecb(CANARY_BBL)
    dob = await repo.dob(CANARY_BBL)

    assert {v.violation_class for v in hpd} == {"A", "B", "C"}
    assert any(v.balance_due is not None and v.balance_due > 0 for v in ecb)
    dated = [v.issued_date for v in dob if v.issued_date is not None]
    assert dated == sorted(dated, reverse=True), "newest first"


@pytest.mark.parametrize(
    "fetch_key",
    [
        Dataset.DOB_VIOLATIONS.value,
        DOB_SAFETY_VIOLATIONS_KEY,
        Dataset.ECB_VIOLATIONS.value,
        Dataset.HPD_VIOLATIONS.value,
    ],
)
async def test_lot_query_is_non_empty_and_fails_if_padding_is_swapped(
    fetch_key: str, socrata: SocrataClient
) -> None:
    """Block/lot only (no BIN fallback), so the padding style alone decides the result."""
    config = get_config(fetch_key)
    lot_only = Lot(bbl=CANARY_BBL)
    rows = await fetch_rows(socrata, config.socrata_id, lot_where(config, lot_only))
    assert rows, f"{fetch_key}: canary lot query is empty with the registry padding"

    assert config.padding is not None
    swapped = dataclasses.replace(config, padding=SWAPPED[config.padding])
    rows = await fetch_rows(socrata, config.socrata_id, lot_where(swapped, lot_only))
    assert rows == [], f"{fetch_key}: swapped padding still matched, the test cannot detect it"


@pytest.mark.usefixtures("clean")
async def test_one_failing_source_leaves_the_others_served(db_session: AsyncSession) -> None:
    clear_metadata_cache()
    transport = canary_socrata_transport(fail={"6bgk-3dad"})
    async with httpx.AsyncClient(transport=transport) as http:
        outcomes = await refresh_lot(
            db_session, SocrataClient(http, make_settings()), CANARY, list(VIOLATION_FETCHERS)
        )
    clear_metadata_cache()

    assert outcomes[Dataset.ECB_VIOLATIONS.value].status is SourceStatus.UNAVAILABLE
    assert outcomes[Dataset.HPD_VIOLATIONS.value].status is SourceStatus.OK
    dob, ecb, hpd = await _sections(db_session)
    assert (dob > 0, ecb, hpd > 0) == (True, 0, True)
