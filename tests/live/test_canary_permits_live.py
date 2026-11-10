"""Permits against live NYC Open Data (`make test-live`). Read-only, no database."""

from collections.abc import AsyncIterator

import httpx
import pytest

from app.canary import CANARY_BBL, CANARY_BIN
from app.clients.socrata import SocrataClient
from app.fetchers.base import Lot
from app.fetchers.permits import BIS_PERMITS_FETCHER, DOB_NOW_PERMITS_FETCHER
from app.settings import Settings

pytestmark = pytest.mark.live


@pytest.fixture
async def socrata() -> AsyncIterator[SocrataClient]:
    async with httpx.AsyncClient(timeout=60) as http:
        yield SocrataClient(http, Settings())


async def test_canary_has_bis_and_dob_now_permits_and_recent_work(socrata: SocrataClient) -> None:
    lot = Lot(CANARY_BBL, (CANARY_BIN,))
    bis = await BIS_PERMITS_FETCHER.fetch(socrata, lot)
    now = await DOB_NOW_PERMITS_FETCHER.fetch(socrata, lot)

    assert bis.rows, "no live BIS permits for the canary"
    assert now.rows, "no live DOB NOW permits for the canary (padding? rbx6-tga4 is unpadded)"
    latest = max(r["issued_date"] for r in now.rows if r["issued_date"] is not None)
    assert latest.year > 2019
