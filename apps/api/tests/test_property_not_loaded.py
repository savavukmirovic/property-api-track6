import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories.property import CANARY_BBL


@pytest.fixture
async def no_pluto_runs(db_session: AsyncSession) -> None:
    # Only counts as "never loaded" if no succeeded non-dry-run row exists.
    count = await db_session.scalar(
        text("SELECT count(*) FROM ingest_runs WHERE dataset = 'pluto' AND dry_run = false")
    )
    assert count == 0, "test db has real PLUTO ingest runs; point tests at property_api_test"


@pytest.mark.usefixtures("no_pluto_runs")
async def test_reports_data_not_loaded_when_pluto_never_ingested(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get(f"/properties/{CANARY_BBL}")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "data_not_loaded"


@pytest.mark.usefixtures("no_pluto_runs")
async def test_dry_run_does_not_count_as_loaded(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await db_session.execute(
        text(
            "INSERT INTO ingest_runs (dataset, started_at, dry_run, status) "
            "VALUES ('pluto', now(), true, 'succeeded')"
        )
    )
    await db_session.commit()
    try:
        response = await client.get(f"/properties/{CANARY_BBL}")
    finally:
        await db_session.execute(text("DELETE FROM ingest_runs WHERE dataset = 'pluto'"))
        await db_session.commit()

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "data_not_loaded"


@pytest.mark.usefixtures("pluto_loaded")
async def test_reports_not_found_when_pluto_loaded_but_bbl_missing(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/properties/1000010001")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
