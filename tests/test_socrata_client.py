import httpx

from app.clients.socrata import SocrataClient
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
