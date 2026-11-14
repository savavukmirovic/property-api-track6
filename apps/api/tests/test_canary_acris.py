"""Module 3 acceptance: the canary's ACRIS sale history, parties labelled through codes.

Recorded canary chain (tests/fixtures/socrata/canary): 93 legals, 93 master documents,
219 parties, and all 126 control codes.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.canary import CANARY_BBL
from app.clients.socrata import SocrataClient, clear_metadata_cache
from app.fetchers.acris import ACRIS_FETCHER, legals_where
from app.fetchers.base import Lot
from app.parsing import parse_source_date
from app.repositories.acris import (
    CONVEYANCE_CLASS,
    TRANSFER_TAX_RETURNS,
    AcrisRepository,
    party_role,
    replace_for_lot,
)
from app.schemas.property import SourceStatus
from app.services.lot_fetch import refresh_lot
from pipelines.ingest_acris_codes import acris_code_row_from_socrata
from tests.conftest import make_settings
from tests.factories.canary_socrata import canary_rows, canary_socrata_transport

CANARY = Lot(bbl=CANARY_BBL)
TRANSFER_2024 = "2024011100236004"  # RPTT&RET, $125,000,000, recorded 2024-01-11
DEED_2017 = "2017033101027001"  # DEED, $34,340,699.08
NOW = datetime(2026, 11, 10, tzinfo=UTC)


@pytest.fixture
async def socrata() -> AsyncIterator[SocrataClient]:
    clear_metadata_cache()
    async with httpx.AsyncClient(transport=canary_socrata_transport()) as http:
        yield SocrataClient(http, make_settings())
    clear_metadata_cache()


async def _wipe(session: AsyncSession) -> None:
    for sql in (
        "DELETE FROM acris_parties",
        "DELETE FROM acris_master",
        "DELETE FROM acris_legals",
        "DELETE FROM acris_codes",
        "DELETE FROM bbl_fetches WHERE fetch_key = 'acris_legals'",
    ):
        await session.execute(text(sql))
    await session.commit()


@pytest.fixture
async def codes(db_session: AsyncSession) -> AsyncIterator[None]:
    """The canary tables empty, and acris_codes loaded from the recorded codes."""
    await _wipe(db_session)
    rows = [acris_code_row_from_socrata(r, NOW) for r in canary_rows("7isb-wh4c")]
    await db_session.execute(
        text(
            """
            INSERT INTO acris_codes (doc_type, doc_type_description, class_code_description,
                                     party1_type, party2_type, party3_type, ingested_at)
            VALUES (:doc_type, :doc_type_description, :class_code_description,
                    :party1_type, :party2_type, :party3_type, :ingested_at)
            """
        ),
        [r for r in rows if r is not None],
    )
    await db_session.commit()
    yield
    await db_session.rollback()
    await _wipe(db_session)


async def _load_canary(session: AsyncSession, socrata: SocrataClient) -> None:
    outcome = (await refresh_lot(session, socrata, CANARY, [ACRIS_FETCHER], force=True))[
        ACRIS_FETCHER.fetch_key
    ]
    assert outcome.status is SourceStatus.OK, outcome.error


def _mortgage_ids() -> set[str]:
    return {r["document_id"] for r in canary_rows("bnx9-e6tj") if r["doc_type"] == "MTGE"}


# --- party roles come from the control codes, never from the party_type number ---

DEED = ("GRANTOR/SELLER", "GRANTEE/BUYER", None)
MTGE = ("MORTGAGOR/BORROWER", "MORTGAGEE/LENDER", None)


def test_party_1_is_grantor_on_a_deed_but_not_on_a_mortgage() -> None:
    assert party_role(1, DEED) == "grantor"
    assert party_role(2, DEED) == "grantee"
    assert party_role(1, MTGE) is None
    assert party_role(2, MTGE) is None


def test_roles_follow_the_label_not_the_position() -> None:
    """Fails if party_type 1 were hardcoded as the seller."""
    swapped = ("GRANTEE/BUYER", "GRANTOR/SELLER", None)
    assert party_role(1, swapped) == "grantee"
    assert party_role(2, swapped) == "grantor"
    assert party_role(3, DEED) is None
    assert party_role(4, DEED) is None


# --- Legals query: the lot, or a condo billing lot's unit range on the block ---


def test_legals_query_for_an_ordinary_lot_is_unpadded() -> None:
    assert legals_where(CANARY) == "(borough = '1' AND block = '1559' AND lot = '19')"


@pytest.mark.parametrize(
    ("lot", "condono"),
    [(Lot("1015597501"), None), (Lot("1015590019", condono="1234"), "1234")],
)
def test_condo_billing_lot_queries_the_block_unit_range(lot: Lot, condono: str | None) -> None:
    where = legals_where(Lot(lot.bbl, condono=condono))
    assert where.startswith("borough = '1' AND block = '1559' AND (lot = ")
    assert where.endswith("OR (lot >= 1001 AND lot <= 6999))")


# --- the canary's sale history ---


@pytest.mark.usefixtures("codes")
async def test_canary_2024_transfer_has_labelled_grantors_and_grantee(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    await _load_canary(db_session, socrata)
    sales = await AcrisRepository(db_session).sales(CANARY_BBL)

    latest = sales[0]
    assert latest.document_id == TRANSFER_2024, "newest first: the 2024 transfer leads"
    assert latest.doc_type == "RPTT&RET"
    assert latest.amount == Decimal("125000000")
    assert {p.name for p in latest.grantees} == {"BLDG HOLDINGS II LLC"}
    assert "BLDG ASSOCIATES, INC." in {p.name for p in latest.grantors}
    assert not {p.name for p in latest.grantors} & {p.name for p in latest.grantees}


@pytest.mark.usefixtures("codes")
async def test_canary_2017_deed_is_a_sale_with_a_decimal_price(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    await _load_canary(db_session, socrata)
    sales = {s.document_id: s for s in await AcrisRepository(db_session).sales(CANARY_BBL)}

    deed = sales[DEED_2017]
    assert deed.class_code_description == CONVEYANCE_CLASS
    assert deed.amount == Decimal("34340699.08")
    assert isinstance(deed.amount, Decimal)
    assert deed.grantors
    assert deed.grantees


@pytest.mark.usefixtures("codes")
async def test_a_mortgage_on_the_same_lot_is_not_a_sale(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    await _load_canary(db_session, socrata)
    sales = await AcrisRepository(db_session).sales(CANARY_BBL)

    mortgages = _mortgage_ids()
    assert mortgages, "the recorded canary chain has mortgages; the test needs them"
    assert not {s.document_id for s in sales} & mortgages
    for sale in sales:
        assert sale.class_code_description == CONVEYANCE_CLASS or (
            sale.doc_type in TRANSFER_TAX_RETURNS
        ), sale.document_id


PARTIAL_LOT_RETURN = "2015112301397001"  # RPTT $1,670,403, legals partial_lot 'P'


@pytest.mark.usefixtures("codes")
async def test_a_partial_lot_tax_return_is_not_a_sale_of_the_property(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    """E.g. one co-op apartment's share transfer, filed against the building's lot."""
    legal = next(r for r in canary_rows("8h5j-fqxa") if r["document_id"] == PARTIAL_LOT_RETURN)
    assert legal["partial_lot"] == "P"
    await _load_canary(db_session, socrata)
    sales = {s.document_id for s in await AcrisRepository(db_session).sales(CANARY_BBL)}
    assert PARTIAL_LOT_RETURN not in sales
    assert TRANSFER_2024 in sales  # the entire-lot return still is


@pytest.mark.usefixtures("codes")
async def test_payload_as_of_is_the_datasets_good_through_date_not_the_oldest_row(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    """A row's good_through_date is when that record was loaded; the minimum over a lot is
    just its oldest record. Freshness is the dataset-wide max (the mock serves the
    fixture's max for Socrata's ``max(good_through_date)``)."""
    outcomes = await refresh_lot(db_session, socrata, CANARY, [ACRIS_FETCHER])
    recorded = [parse_source_date(r.get("good_through_date")) for r in canary_rows("8h5j-fqxa")]
    dated = [d for d in recorded if d is not None]
    as_of = outcomes[ACRIS_FETCHER.fetch_key].source_as_of
    assert as_of is not None
    assert as_of.date() == max(dated)
    assert as_of.date() > min(dated)


@pytest.mark.usefixtures("codes")
async def test_acris_refetch_is_idempotent(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    async def counts() -> tuple[int, ...]:
        row = (
            await db_session.execute(
                text(
                    "SELECT (SELECT count(*) FROM acris_legals),"
                    " (SELECT count(*) FROM acris_master),"
                    " (SELECT count(*) FROM acris_parties)"
                )
            )
        ).one()
        await db_session.commit()
        return tuple(row)

    await _load_canary(db_session, socrata)
    first = await counts()
    await _load_canary(db_session, socrata)
    assert await counts() == first
    assert first[0] == len(canary_rows("8h5j-fqxa"))
    assert first[1] == len(canary_rows("bnx9-e6tj"))


@pytest.mark.usefixtures("codes")
async def test_another_lot_sharing_a_document_does_not_take_the_canarys_sales(
    db_session: AsyncSession, socrata: SocrataClient
) -> None:
    """One deed can cover many lots: master and parties are shared, never deleted by lot."""
    await _load_canary(db_session, socrata)
    before = await AcrisRepository(db_session).sales(CANARY_BBL)
    await replace_for_lot(
        db_session,
        "1015590020",
        legals=[
            {
                "document_id": TRANSFER_2024,
                "bbl": "1015590020",
                "easement": None,
                "partial_lot": "E",
                "property_type": None,
                "good_through_date": None,
                "fetched_at": NOW,
            }
        ],
        masters=[],
        parties=[],
    )
    await db_session.commit()

    assert await AcrisRepository(db_session).sales(CANARY_BBL) == before
    neighbour = await AcrisRepository(db_session).sales("1015590020")
    assert [s.document_id for s in neighbour] == [TRANSFER_2024]


@pytest.mark.usefixtures("codes")
async def test_codes_loaded(db_session: AsyncSession) -> None:
    assert await AcrisRepository(db_session).codes_loaded()
    await db_session.execute(text("DELETE FROM acris_codes"))
    assert not await AcrisRepository(db_session).codes_loaded()
    await db_session.rollback()
