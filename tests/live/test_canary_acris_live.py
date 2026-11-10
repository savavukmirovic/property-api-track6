"""ACRIS chain against live NYC Open Data (`make test-live`). Read-only, no database."""

from collections.abc import AsyncIterator

import httpx
import pytest

from app.canary import CANARY_BBL
from app.clients.socrata import SocrataClient
from app.fetchers.acris import ACRIS_FETCHER
from app.fetchers.base import Lot
from app.settings import Settings

pytestmark = pytest.mark.live


@pytest.fixture
async def socrata() -> AsyncIterator[SocrataClient]:
    async with httpx.AsyncClient(timeout=120) as http:
        yield SocrataClient(http, Settings())


async def test_canary_chain_has_the_2024_transfer_and_a_current_as_of(
    socrata: SocrataClient,
) -> None:
    result = await ACRIS_FETCHER.fetch(socrata, Lot(CANARY_BBL))
    masters = {r["document_id"]: r for r in result.rows if r["kind"] == "master"}
    parties = [r for r in result.rows if r["kind"] == "party"]

    assert masters["2024011100236004"]["doc_type"] == "RPTT&RET"
    assert any(
        p["document_id"] == "2024011100236004" and p["name"] == "BLDG HOLDINGS II LLC"
        for p in parties
    )
    assert any(m["doc_type"] == "MTGE" for m in masters.values())
    # ACRIS is loaded through roughly a month or two ago, never years.
    assert result.source_as_of is not None
    assert result.source_as_of.year >= 2026
