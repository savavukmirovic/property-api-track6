from datetime import UTC, datetime

import httpx
import pytest

from app.clients.socrata import SocrataClient, clear_metadata_cache
from app.errors import AppError
from app.schemas.errors import ErrorCode
from tests.conftest import make_settings


async def _captured_request(token: str | None) -> httpx.Request:
    captured: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json=[])

    async with httpx.AsyncClient(transport=httpx.MockTransport(record)) as http:
        client = SocrataClient(http, make_settings(socrata_app_token=token))
        await client.get_rows("64uk-42ks", {"$limit": "1", "$order": ":id"})
    return captured[0]


async def test_socrata_client_sends_app_token_when_configured() -> None:
    request = await _captured_request("token-under-test")

    assert request.headers["X-App-Token"] == "token-under-test"


async def test_socrata_client_omits_app_token_when_not_configured() -> None:
    request = await _captured_request(None)

    assert "X-App-Token" not in request.headers


async def test_socrata_client_raises_upstream_error_when_the_request_fails() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as http:
        client = SocrataClient(http, make_settings(socrata_app_token=None))
        with pytest.raises(AppError) as raised:
            await client.get_rows("64uk-42ks", {"$limit": "1"})

    assert raised.value.code is ErrorCode.UPSTREAM_UNAVAILABLE
    assert isinstance(raised.value.__cause__, httpx.ConnectError)


async def test_socrata_client_raises_upstream_error_when_status_is_not_ok() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as http:
        client = SocrataClient(http, make_settings(socrata_app_token=None))
        with pytest.raises(AppError) as raised:
            await client.get_rows("64uk-42ks", {"$limit": "1"})

    assert raised.value.code is ErrorCode.UPSTREAM_UNAVAILABLE
    assert isinstance(raised.value.__cause__, httpx.HTTPStatusError)


async def test_rows_updated_at_is_captured_once_per_cache_window() -> None:
    clear_metadata_cache()
    calls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"rowsUpdatedAt": 1794130746})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        first = await SocrataClient(http, make_settings()).rows_updated_at("5zhs-2jue")
        second = await SocrataClient(http, make_settings()).rows_updated_at("5zhs-2jue")
    clear_metadata_cache()

    assert first == second == datetime(2026, 11, 8, 9, 39, 6, tzinfo=UTC)
    assert calls == ["/api/views/5zhs-2jue.json"]


async def test_socrata_client_fetches_view_metadata() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/api/views/64uk-42ks.json")
        return httpx.Response(200, json={"rowsUpdatedAt": 1700000000000})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        client = SocrataClient(http, make_settings(socrata_app_token="t"))
        meta = await client.get_view_metadata("64uk-42ks")

    assert meta["rowsUpdatedAt"] == 1700000000000
