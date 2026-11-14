"""``GET /properties/{bbl}`` end to end: PLUTO, the per-lot fetches, the sections and the risk.

Everything runs through the endpoint against the recorded canary rows (1493 York Avenue,
``canary_loaded``); the only fake is the upstream transport, which serves those recordings.
A section is ``None`` when its source failed and ``[]`` when the source answered with
nothing, so the tests assert ``== []`` and truthiness separately, never ``not section``.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.canary import CANARY_BBL
from app.datasets.registry import get_config
from app.schemas.property import Dataset, PermitSource, PropertyProfile, RiskBand, SourceStatus
from pipelines.ingest_pluto import pluto_row_from_socrata
from tests.conftest import _INSERT_PLUTO
from tests.factories.canary_socrata import canary_rows
from tests.factories.pluto import pluto_socrata_row
from tests.factories.upstream import upstream_transport

UpstreamClient = Callable[
    [httpx.AsyncBaseTransport], AbstractAsyncContextManager[httpx.AsyncClient]
]

TRANSFER_2024 = "2024011100236004"  # RPTT&RET, $125,000,000, recorded 2024-01-11
# A lot PLUTO knows but no upstream dataset has a row for (its block matches no recording).
EMPTY_LOT_BBL = "1077770001"


async def _get_profile(client: httpx.AsyncClient, bbl: str) -> PropertyProfile:
    response = await client.get(f"/properties/{bbl}")
    assert response.status_code == 200, response.text
    return PropertyProfile.model_validate(response.json())


@pytest.fixture
async def canary_profile(canary_loaded: None, client: httpx.AsyncClient) -> PropertyProfile:
    """The canary's profile, fetched through the endpoint with every upstream answering."""
    return await _get_profile(client, CANARY_BBL)


@pytest.fixture
async def profile_with_ecb_down(
    canary_loaded: None, upstream_client: UpstreamClient
) -> PropertyProfile:
    """The canary's profile while the ECB dataset answers 503 (the others answer)."""
    ecb_dataset_id = get_config(Dataset.ECB_VIOLATIONS.value).socrata_id
    async with upstream_client(upstream_transport(fail={ecb_dataset_id})) as client:
        return await _get_profile(client, CANARY_BBL)


@pytest.fixture
async def empty_lot_profile(
    canary_loaded: None, client: httpx.AsyncClient, db_session: AsyncSession
) -> AsyncIterator[PropertyProfile]:
    """A second PLUTO lot that no upstream dataset has a row for, fetched through the endpoint.

    The row is the recorded PLUTO row with another BBL, loaded the way ``canary_loaded``
    loads the canary's. ``canary_loaded`` clears everything the request writes.
    """
    row, _ = pluto_row_from_socrata(
        pluto_socrata_row(bbl=EMPTY_LOT_BBL, block="7777", lot="1"),
        ingested_at=datetime.now(tz=UTC),
    )
    assert row is not None
    delete = text("DELETE FROM pluto WHERE bbl = :bbl")
    await db_session.execute(delete, {"bbl": EMPTY_LOT_BBL})
    await db_session.execute(_INSERT_PLUTO, row)
    await db_session.commit()
    try:
        yield await _get_profile(client, EMPTY_LOT_BBL)
    finally:
        await db_session.rollback()
        await db_session.execute(delete, {"bbl": EMPTY_LOT_BBL})
        await db_session.commit()


# --- the canary building, every source answering ---


async def test_canary_has_violations_from_dob_ecb_and_hpd(canary_profile: PropertyProfile) -> None:
    violations = canary_profile.violations
    assert violations.dob, "DOB violations empty for the canary: suspect padding or query"
    assert violations.ecb, "ECB violations empty for the canary: suspect padding or query"
    assert violations.hpd, "HPD violations empty for the canary: suspect padding or query"


async def test_canary_latest_sale_is_the_2024_transfer_to_bldg_holdings(
    canary_profile: PropertyProfile,
) -> None:
    assert canary_profile.sales, "sales empty for the canary: ACRIS chain or codes broken"
    latest = canary_profile.sales[0]
    assert latest.document_id == TRANSFER_2024
    assert {p.name for p in latest.grantees} == {"BLDG HOLDINGS II LLC"}


async def test_canary_sales_contain_no_mortgage(canary_profile: PropertyProfile) -> None:
    mortgage_ids = {r["document_id"] for r in canary_rows("bnx9-e6tj") if r["doc_type"] == "MTGE"}
    assert mortgage_ids, "the recorded canary chain has mortgages; the test needs them"
    assert canary_profile.sales
    assert "MTGE" not in {sale.doc_type for sale in canary_profile.sales}
    assert not {sale.document_id for sale in canary_profile.sales} & mortgage_ids


async def test_canary_permits_come_from_both_bis_and_dob_now(
    canary_profile: PropertyProfile,
) -> None:
    assert canary_profile.permits, "permits empty for the canary: suspect padding or query"
    assert {permit.source for permit in canary_profile.permits} == {
        PermitSource.BIS,
        PermitSource.DOB_NOW,
    }


async def test_sources_list_every_dataset_exactly_once(canary_profile: PropertyProfile) -> None:
    datasets = [source.dataset for source in canary_profile.sources]
    assert sorted(datasets) == sorted(Dataset)


async def test_every_source_is_ok_with_an_as_of_when_nothing_failed(
    canary_profile: PropertyProfile,
) -> None:
    not_ok = {s.dataset.value: s.status.value for s in canary_profile.sources}
    assert {s.status for s in canary_profile.sources} == {SourceStatus.OK}, not_ok
    undated = [s.dataset.value for s in canary_profile.sources if s.as_of is None]
    assert not undated, f"sources without an as_of: {undated}"


# --- one failing source: null, not empty, and the score says it cannot be trusted ---


async def test_failing_ecb_nulls_only_the_ecb_section(
    profile_with_ecb_down: PropertyProfile,
) -> None:
    violations = profile_with_ecb_down.violations
    assert violations.ecb is None
    assert violations.hpd, "HPD must still be served when only ECB failed"
    assert violations.dob, "DOB must still be served when only ECB failed"


async def test_failing_ecb_marks_only_the_ecb_source_unavailable(
    profile_with_ecb_down: PropertyProfile,
) -> None:
    status = {source.dataset: source.status for source in profile_with_ecb_down.sources}
    assert status[Dataset.ECB_VIOLATIONS] is SourceStatus.UNAVAILABLE
    assert status[Dataset.HPD_VIOLATIONS] is SourceStatus.OK
    assert status[Dataset.DOB_VIOLATIONS] is SourceStatus.OK


async def test_failing_ecb_makes_the_risk_band_unknown(
    profile_with_ecb_down: PropertyProfile,
) -> None:
    risk = profile_with_ecb_down.risk
    assert risk.band is RiskBand.UNKNOWN
    assert risk.score == 0
    assert [d.source for d in risk.drivers] == [Dataset.ECB_VIOLATIONS]


# --- a lot the sources answered for with nothing: empty, not null, and low risk ---


async def test_a_lot_with_no_upstream_rows_has_empty_sections_not_null(
    empty_lot_profile: PropertyProfile,
) -> None:
    assert empty_lot_profile.sales == []
    assert empty_lot_profile.permits == []
    assert empty_lot_profile.violations.dob == []
    assert empty_lot_profile.violations.ecb == []
    assert empty_lot_profile.violations.hpd == []


async def test_a_lot_with_no_upstream_rows_reports_its_sources_ok(
    empty_lot_profile: PropertyProfile,
) -> None:
    """Empty is a finding, failed is not: the same lot must not look like an outage."""
    assert {source.status for source in empty_lot_profile.sources} == {SourceStatus.OK}


async def test_a_lot_with_no_upstream_rows_is_low_risk(empty_lot_profile: PropertyProfile) -> None:
    assert empty_lot_profile.risk.band is RiskBand.LOW
    assert empty_lot_profile.risk.score == 0


# --- the per-lot cache ---


async def test_second_request_within_the_ttl_makes_no_upstream_calls(
    canary_loaded: None, upstream_client: UpstreamClient
) -> None:
    calls: list[str] = []
    async with upstream_client(upstream_transport(calls=calls)) as client:
        first = await _get_profile(client, CANARY_BBL)
        assert calls, "the first request must reach upstream, or this test proves nothing"
        calls_after_first = list(calls)

        second = await _get_profile(client, CANARY_BBL)

    assert calls == calls_after_first, "the second request went upstream"
    assert second == first, "the cached lot must be served whole, not blank"
