import httpx
import pytest

from tests.factories.search import make_search_result


async def test_returns_canary_for_canary_address(client: httpx.AsyncClient) -> None:
    response = await client.get("/search", params={"q": "1493 York Avenue"})

    assert response.status_code == 200
    assert response.json() == {"results": [make_search_result().model_dump(mode="json")]}


async def test_matches_abbreviated_address(client: httpx.AsyncClient) -> None:
    response = await client.get("/search", params={"q": "1493 York Ave"})

    assert response.status_code == 200
    assert [r["bbl"] for r in response.json()["results"]] == [make_search_result().bbl]


async def test_returns_empty_list_when_nothing_matches(client: httpx.AsyncClient) -> None:
    response = await client.get("/search", params={"q": "350 Fifth Avenue"})

    assert response.status_code == 200
    assert response.json() == {"results": []}


async def test_rejects_missing_q(client: httpx.AsyncClient) -> None:
    response = await client.get("/search")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"


async def test_rejects_q_too_short_after_trimming(client: httpx.AsyncClient) -> None:
    response = await client.get("/search", params={"q": "  a "})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"


@pytest.mark.parametrize("limit", [0, 11])
async def test_rejects_limit_out_of_range(client: httpx.AsyncClient, limit: int) -> None:
    response = await client.get("/search", params={"q": "1493 York Avenue", "limit": limit})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"


async def test_openapi_documents_search_endpoint(client: httpx.AsyncClient) -> None:
    spec = (await client.get("/openapi.json")).json()

    responses = spec["paths"]["/search"]["get"]["responses"]
    assert responses["200"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/SearchResponse"
    )
    for code in ("422", "502"):
        assert responses[code]["content"]["application/json"]["schema"]["$ref"].endswith(
            "/ErrorResponse"
        )
    assert set(spec["components"]["schemas"]["SearchResult"]["properties"]) == {
        "bbl",
        "bin",
        "label",
        "confidence",
    }
