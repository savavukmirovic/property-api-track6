"""Behaviour of the Step 1 GeoSearch stub, which matches only the canary address.

These tests assert that real addresses return nothing, which is only true while
GeoSearchClient.search is a stub. Delete this file in Step 7 when the real GeoSearch v2
call replaces it; the endpoint contract stays covered by test_search_endpoint.py.
"""

import httpx
import pytest

from tests.factories.search import make_search_result


@pytest.mark.parametrize("q", ["1493 York Av", "1493 york avenue", "1493 York Ave"])
async def test_stub_matches_canary_abbreviations(client: httpx.AsyncClient, q: str) -> None:
    response = await client.get("/search", params={"q": q})

    assert response.status_code == 200
    assert response.json() == {"results": [make_search_result().model_dump(mode="json")]}


@pytest.mark.parametrize("q", ["York", "York Avenue", "1493", "Manhattan"])
async def test_stub_does_not_match_a_query_that_only_shares_a_word(
    client: httpx.AsyncClient, q: str
) -> None:
    response = await client.get("/search", params={"q": q})

    assert response.status_code == 200
    assert response.json() == {"results": []}


async def test_stub_does_not_match_the_old_wrong_canary_address(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/search", params={"q": "1 East 79 Street"})

    assert response.status_code == 200
    assert response.json() == {"results": []}
