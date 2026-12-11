"""GET /properties/{bbl}/violation-records: the Track 6 agents' read of the cache (D2).

The canary's profile is opened once with the recorded upstream, which caches its violations.
Every read of the new route then runs on a transport with no network that records any
call, so "never calls a source" is a count, not an assumption.
"""

from collections import Counter
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.datasets.registry import DOB_SAFETY_VIOLATIONS_KEY
from app.repositories.fetches import FetchRepository
from app.schemas.property import Dataset, SourceStatus
from app.schemas.violation_records import ViolationRecords, ViolationSource
from app.security import AGENTS_TOKEN_HEADER
from app.services.violation_records import get_violation_records
from tests.conftest import UNREACHABLE_PORT
from tests.factories.property import CANARY_BBL
from tests.factories.upstream import offline_transport, upstream_transport

UpstreamClient = Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]

TOKEN = "a" * 64
PATH = f"/properties/{CANARY_BBL}/violation-records"
HEADERS = {AGENTS_TOKEN_HEADER: TOKEN}
# A lot no test fetches.
UNFETCHED_BBL = "1000010001"

pytestmark = pytest.mark.usefixtures("canary_loaded")


@pytest.fixture
async def canary_cached(
    canary_loaded: None, upstream_client: UpstreamClient
) -> AsyncIterator[None]:
    """Open the canary's profile once, online: the API caches every violation source."""
    async with upstream_client(upstream_transport()) as client:
        response = await client.get(f"/properties/{CANARY_BBL}")
    assert response.status_code == 200
    yield


def agents_client(
    upstream_client: UpstreamClient, calls: list[str], **overrides: Any
) -> AbstractAsyncContextManager[httpx.AsyncClient]:
    """The app with the agents' token configured, and no network at all."""
    settings: dict[str, Any] = {"agents_api_token": SecretStr(TOKEN), **overrides}
    return upstream_client(offline_transport(calls), **settings)


async def read(
    upstream_client: UpstreamClient, path: str = PATH, headers: dict[str, str] | None = None
) -> tuple[httpx.Response, list[str]]:
    calls: list[str] = []
    async with agents_client(upstream_client, calls) as client:
        response = await client.get(path, headers=HEADERS if headers is None else headers)
    return response, calls


async def cached_counts(session: AsyncSession) -> Counter[ViolationSource]:
    counts: Counter[ViolationSource] = Counter()
    for source, query in (
        (ViolationSource.DOB_BIS, "SELECT count(*) FROM dob_violations WHERE source = 'bis'"),
        (ViolationSource.DOB_NOW, "SELECT count(*) FROM dob_violations WHERE source = 'dob_now'"),
        (ViolationSource.ECB, "SELECT count(*) FROM ecb_violations"),
        (ViolationSource.HPD, "SELECT count(*) FROM hpd_violations"),
    ):
        counts[source] = (await session.execute(text(query))).scalar_one()
    return counts


@pytest.mark.usefixtures("canary_cached")
async def test_reads_every_cached_record_and_never_calls_a_source(
    upstream_client: UpstreamClient, db_session: AsyncSession
) -> None:
    response, calls = await read(upstream_client)

    assert response.status_code == 200
    assert calls == []
    body = ViolationRecords.model_validate(response.json())
    assert body.bbl == CANARY_BBL
    assert [s.source for s in body.sources] == list(ViolationSource)
    assert all(s.status is SourceStatus.OK and not s.stale for s in body.sources)
    assert all(s.as_of is not None for s in body.sources)
    expected = await cached_counts(db_session)
    assert all(expected[source] > 0 for source in ViolationSource)
    assert Counter(r.source for r in body.records) == expected


@pytest.mark.usefixtures("canary_cached")
async def test_records_come_by_source_then_newest_first(upstream_client: UpstreamClient) -> None:
    response, _ = await read(upstream_client)

    records = ViolationRecords.model_validate(response.json()).records
    order = list(ViolationSource)
    assert [order.index(r.source) for r in records] == sorted(
        order.index(r.source) for r in records
    )
    for source in ViolationSource:
        dates = [r.issued_date for r in records if r.source is source]
        dated = [d for d in dates if d is not None]
        assert dated == sorted(dated, reverse=True)
        assert dates == dated + [None] * (len(dates) - len(dated))


@pytest.mark.usefixtures("canary_cached")
async def test_ecb_law_texts_and_the_bis_link_to_ecb_come_from_raw(
    upstream_client: UpstreamClient, db_session: AsyncSession
) -> None:
    response, _ = await read(upstream_client)

    records = ViolationRecords.model_validate(response.json()).records
    ecb = {r.violation_id: r for r in records if r.source is ViolationSource.ECB}
    assert all(r.law_texts for r in ecb.values())
    two = (
        await db_session.execute(
            text(
                "SELECT ecb_violation_number, raw->>'section_law_description1', "
                "raw->>'section_law_description2' FROM ecb_violations "
                "WHERE raw->>'section_law_description2' IS NOT NULL"
            )
        )
    ).one()
    assert ecb[two[0]].law_texts == [two[1].strip(), two[2].strip()]
    linked = [r for r in records if r.ecb_violation_number is not None]
    assert linked
    assert all(r.source is ViolationSource.DOB_BIS for r in linked)
    assert all(r.ecb_violation_number in ecb for r in linked)


@pytest.mark.usefixtures("canary_cached")
async def test_each_source_fills_only_its_own_fields(upstream_client: UpstreamClient) -> None:
    response, _ = await read(upstream_client)

    for record in ViolationRecords.model_validate(response.json()).records:
        if record.source is not ViolationSource.ECB:
            assert record.law_texts == []
            assert record.penalty_imposed is None
            assert record.balance_due is None
        if record.source is not ViolationSource.HPD:
            assert record.violation_class is None
        if record.source not in (ViolationSource.DOB_BIS, ViolationSource.DOB_NOW):
            assert record.violation_type is None
        if record.source is not ViolationSource.DOB_BIS:
            assert record.ecb_violation_number is None


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="no header"),
        pytest.param({AGENTS_TOKEN_HEADER: "b" * 64}, id="wrong token"),
        pytest.param({AGENTS_TOKEN_HEADER: TOKEN[:-1]}, id="a prefix of the token"),
        pytest.param({AGENTS_TOKEN_HEADER: ""}, id="empty header"),
    ],
)
@pytest.mark.usefixtures("canary_cached")
async def test_refuses_a_caller_without_the_token(
    upstream_client: UpstreamClient, headers: dict[str, str]
) -> None:
    response, calls = await read(upstream_client, headers=headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert TOKEN not in response.text
    assert calls == []


@pytest.mark.usefixtures("canary_cached")
async def test_refuses_everyone_when_no_token_is_configured(
    upstream_client: UpstreamClient,
) -> None:
    calls: list[str] = []
    async with agents_client(upstream_client, calls, agents_api_token=None) as client:
        response = await client.get(PATH, headers=HEADERS)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_checks_the_token_before_the_bbl(upstream_client: UpstreamClient) -> None:
    response, _ = await read(upstream_client, path="/properties/12/violation-records", headers={})

    assert response.status_code == 401


async def test_a_malformed_bbl_is_422(upstream_client: UpstreamClient) -> None:
    response, _ = await read(upstream_client, path="/properties/12/violation-records")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"


async def test_a_lot_never_fetched_is_404(upstream_client: UpstreamClient) -> None:
    response, calls = await read(
        upstream_client, path=f"/properties/{UNFETCHED_BBL}/violation-records"
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert calls == []


async def test_a_lot_whose_every_fetch_failed_is_404(
    upstream_client: UpstreamClient, db_session: AsyncSession
) -> None:
    fetches = FetchRepository(db_session)
    for key in (Dataset.HPD_VIOLATIONS.value, Dataset.ECB_VIOLATIONS.value):
        await fetches.record_failure(CANARY_BBL, key, error="offline", at=datetime.now(UTC))
    await db_session.commit()

    response, _ = await read(upstream_client)

    assert response.status_code == 404


@pytest.mark.usefixtures("canary_cached")
async def test_a_failed_last_fetch_is_stale_and_keeps_the_last_good_records(
    upstream_client: UpstreamClient, db_session: AsyncSession
) -> None:
    before = ViolationRecords.model_validate((await read(upstream_client))[0].json())
    await FetchRepository(db_session).record_failure(
        CANARY_BBL, Dataset.ECB_VIOLATIONS.value, error="offline", at=datetime.now(UTC)
    )
    await db_session.commit()

    response, _ = await read(upstream_client)

    after = ViolationRecords.model_validate(response.json())
    ecb_before, ecb_after = (
        next(s for s in body.sources if s.source is ViolationSource.ECB) for body in (before, after)
    )
    assert ecb_after.status is SourceStatus.UNAVAILABLE
    assert ecb_after.stale
    assert ecb_after.as_of == ecb_before.as_of
    assert after.records == before.records


@pytest.mark.usefixtures("canary_cached")
async def test_a_source_never_fetched_is_unavailable_and_the_rest_is_served(
    upstream_client: UpstreamClient, db_session: AsyncSession
) -> None:
    await db_session.execute(
        text("DELETE FROM bbl_fetches WHERE fetch_key = :key"), {"key": DOB_SAFETY_VIOLATIONS_KEY}
    )
    await db_session.execute(text("DELETE FROM dob_violations WHERE source = 'dob_now'"))
    await db_session.commit()

    response, _ = await read(upstream_client)

    assert response.status_code == 200
    body = ViolationRecords.model_validate(response.json())
    dob_now = next(s for s in body.sources if s.source is ViolationSource.DOB_NOW)
    assert (dob_now.status, dob_now.as_of, dob_now.stale) == (SourceStatus.UNAVAILABLE, None, True)
    assert all(r.source is not ViolationSource.DOB_NOW for r in body.records)
    assert {r.source for r in body.records} == set(ViolationSource) - {ViolationSource.DOB_NOW}


@pytest.mark.usefixtures("canary_cached")
async def test_a_source_turns_stale_after_its_ttl(db_session: AsyncSession) -> None:
    fetched = await FetchRepository(db_session).get_many(CANARY_BBL, [Dataset.HPD_VIOLATIONS.value])
    success = fetched[Dataset.HPD_VIOLATIONS.value].last_success_at
    assert success is not None
    await db_session.rollback()

    within = await get_violation_records(
        db_session, CANARY_BBL, now=success + timedelta(days=1) - timedelta(seconds=1)
    )
    await db_session.rollback()
    past = await get_violation_records(db_session, CANARY_BBL, now=success + timedelta(days=1))
    await db_session.rollback()

    hpd_within, hpd_past = (
        next(s for s in body.sources if s.source is ViolationSource.HPD) for body in (within, past)
    )
    assert not hpd_within.stale
    assert hpd_past.stale
    assert past.records == within.records


async def test_an_unreachable_database_is_503(upstream_client: UpstreamClient) -> None:
    calls: list[str] = []
    async with agents_client(upstream_client, calls, postgres_port=UNREACHABLE_PORT) as client:
        response = await client.get(PATH, headers=HEADERS)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "db_unavailable"


async def test_openapi_documents_the_token_and_every_error(upstream_client: UpstreamClient) -> None:
    calls: list[str] = []
    async with agents_client(upstream_client, calls) as client:
        spec = (await client.get("/openapi.json")).json()

    operation = spec["paths"]["/properties/{bbl}/violation-records"]["get"]
    assert operation["security"] == [{"AgentsToken": []}]
    scheme = spec["components"]["securitySchemes"]["AgentsToken"]
    assert (scheme["type"], scheme["in"], scheme["name"]) == (
        "apiKey",
        "header",
        AGENTS_TOKEN_HEADER,
    )
    assert operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/ViolationRecords"
    )
    for status in ("401", "404", "422", "503"):
        schema = operation["responses"][status]["content"]["application/json"]["schema"]
        assert schema["$ref"].endswith("/ErrorResponse")
