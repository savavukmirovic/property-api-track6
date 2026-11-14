from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Any

import httpx
import pytest

from app.canary import CANARY_BBL, CANARY_LABEL
from tests.factories.search import make_search_result
from tests.factories.upstream import (
    geosearch_body,
    geosearch_feature,
    geosearch_fixture,
    upstream_transport,
)

UpstreamClient = Callable[
    [httpx.AsyncBaseTransport], AbstractAsyncContextManager[httpx.AsyncClient]
]

# The canary address as GeoSearch answered for it when it was recorded.
RECORDED_CANARY = geosearch_fixture()["features"][0]["properties"]


def test_canary_label_is_the_recorded_geosearch_label() -> None:
    assert RECORDED_CANARY["label"] == CANARY_LABEL


async def test_returns_canary_for_canary_address(client: httpx.AsyncClient) -> None:
    response = await client.get("/search", params={"q": "1493 York Avenue"})

    assert response.status_code == 200
    canary = make_search_result(
        label=RECORDED_CANARY["label"], confidence=RECORDED_CANARY["confidence"]
    )
    assert response.json()["results"][0] == canary.model_dump(mode="json")


async def test_drops_repeats_of_the_same_bbl_and_bin(client: httpx.AsyncClient) -> None:
    """The recorded response has two features for 1129 and 1133 York Avenue: one lot, one BIN."""
    response = await client.get("/search", params={"q": "1493 York Avenue", "limit": 5})

    pairs = [(r["bbl"], r["bin"]) for r in response.json()["results"]]
    assert len(pairs) == len(set(pairs))
    assert len(pairs) == len(geosearch_fixture()["features"]) - 1


async def test_asks_geosearch_for_the_query_text_and_the_limit(
    upstream_client: UpstreamClient,
) -> None:
    sent: list[dict[str, str]] = []

    async with upstream_client(upstream_transport(geosearch_params=sent)) as client:
        response = await client.get("/search", params={"q": "1493 York Avenue", "limit": 3})

    assert response.status_code == 200
    assert sent == [{"text": "1493 York Avenue", "size": "3"}]
    assert len(response.json()["results"]) == 3


async def test_returns_empty_list_when_nothing_matches(client: httpx.AsyncClient) -> None:
    response = await client.get("/search", params={"q": "350 Fifth Avenue"})

    assert response.status_code == 200
    assert response.json() == {"results": []}


@pytest.mark.parametrize(
    "transport",
    [
        upstream_transport(geosearch_status=503),
        upstream_transport(geosearch_raw=b"<html>Bad gateway</html>"),
    ],
    ids=["error_status", "body_is_not_json"],
)
async def test_returns_502_upstream_unavailable_when_geosearch_fails(
    upstream_client: UpstreamClient, transport: httpx.AsyncBaseTransport
) -> None:
    async with upstream_client(transport) as client:
        response = await client.get("/search", params={"q": "1493 York Avenue"})

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "upstream_unavailable"


async def test_skips_a_feature_without_a_bbl(upstream_client: UpstreamClient) -> None:
    body = geosearch_body([geosearch_feature(0, drop_pad=("bbl",)), geosearch_feature(1)])

    async with upstream_client(upstream_transport(geosearch_body=body)) as client:
        response = await client.get("/search", params={"q": "1493 York Avenue"})

    assert response.status_code == 200
    expected = geosearch_feature(1)["properties"]["addendum"]["pad"]["bbl"]
    assert [r["bbl"] for r in response.json()["results"]] == [expected]


async def test_skips_a_feature_without_a_confidence(upstream_client: UpstreamClient) -> None:
    body = geosearch_body([geosearch_feature(0, drop_properties=("confidence",))])

    async with upstream_client(upstream_transport(geosearch_body=body)) as client:
        response = await client.get("/search", params={"q": "1493 York Avenue"})

    assert response.status_code == 200
    assert response.json() == {"results": []}


@pytest.mark.parametrize(
    "overrides",
    [{"pad": {"bin": "1000000"}}, {"drop_pad": ("bin",)}],
    ids=["placeholder_bin", "missing_bin"],
)
async def test_a_placeholder_or_missing_bin_becomes_null(
    upstream_client: UpstreamClient, overrides: dict[str, Any]
) -> None:
    body = geosearch_body([geosearch_feature(0, **overrides)])

    async with upstream_client(upstream_transport(geosearch_body=body)) as client:
        response = await client.get("/search", params={"q": "1493 York Avenue"})

    assert response.status_code == 200
    [result] = response.json()["results"]
    assert result["bbl"] == CANARY_BBL
    assert result["bin"] is None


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
