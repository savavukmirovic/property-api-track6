"""One mock transport for every upstream the app calls, so no test can reach a live service.

``/v2/search`` is served from the recorded GeoSearch response
(tests/fixtures/geosearch/1493-york-avenue.json); everything else goes to
``canary_socrata_transport``. The recorded response answers the query it was recorded for.
Any other query gets the same envelope with no features, which is how GeoSearch answers
when nothing matches. Variants (a feature without a BBL, a placeholder BIN) are copies of
the recorded features with one field changed, never hand-written responses.
"""

import copy
import json
from pathlib import Path
from typing import Any

import httpx

from tests.factories.canary_socrata import canary_socrata_transport

GEOSEARCH_FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "geosearch" / "1493-york-avenue.json"
)
GEOSEARCH_PATH = "/v2/search"
GEOSEARCH_CALL = "geosearch"  # what a GeoSearch request appends to ``calls``


def geosearch_fixture() -> dict[str, Any]:
    """The recorded GeoSearch response for ``1493 York Avenue`` (a fresh copy)."""
    body: dict[str, Any] = json.loads(GEOSEARCH_FIXTURE.read_text(encoding="utf-8"))
    return body


def geosearch_body(features: list[dict[str, Any]]) -> dict[str, Any]:
    """The recorded response with its features replaced."""
    return {**geosearch_fixture(), "features": features}


def geosearch_feature(
    index: int = 0,
    *,
    pad: dict[str, Any] | None = None,
    drop_pad: tuple[str, ...] = (),
    drop_properties: tuple[str, ...] = (),
) -> dict[str, Any]:
    """A recorded feature with ``pad`` fields overridden and the named fields removed."""
    feature: dict[str, Any] = copy.deepcopy(geosearch_fixture()["features"][index])
    feature_pad = feature["properties"]["addendum"]["pad"]
    feature_pad.update(pad or {})
    for key in drop_pad:
        del feature_pad[key]
    for key in drop_properties:
        del feature["properties"][key]
    return feature


def _normalised(text: str) -> str:
    return " ".join(text.lower().split())


def _geosearch_response(
    request: httpx.Request, body: dict[str, Any] | None, status: int, raw: bytes | None
) -> httpx.Response:
    if raw is not None:
        return httpx.Response(status, content=raw)
    if status >= 400:
        return httpx.Response(status)
    recorded = geosearch_fixture()
    answer = body if body is not None else recorded
    params = request.url.params
    if body is None and _normalised(params.get("text", "")) != _normalised(
        recorded["geocoding"]["query"]["text"]
    ):
        answer = {**recorded, "features": []}
    size = int(params.get("size", len(answer["features"])))
    return httpx.Response(200, json={**answer, "features": answer["features"][:size]})


def upstream_transport(
    *,
    fail: set[str] | None = None,
    calls: list[str] | None = None,
    drop: dict[str, int] | None = None,
    geosearch_body: dict[str, Any] | None = None,
    geosearch_status: int = 200,
    geosearch_raw: bytes | None = None,
    geosearch_params: list[dict[str, str]] | None = None,
) -> httpx.MockTransport:
    """GeoSearch plus the recorded Socrata canary datasets.

    ``fail``, ``calls`` and ``drop`` go to ``canary_socrata_transport`` unchanged. GeoSearch
    requests are also appended to ``calls`` (as ``"geosearch"``) and their query parameters to
    ``geosearch_params``. ``geosearch_body`` is served for every query instead of the recorded
    response; ``geosearch_status`` of 400 or more makes GeoSearch fail; ``geosearch_raw`` is
    sent verbatim as the body (e.g. not JSON).
    """
    socrata = canary_socrata_transport(fail=fail, calls=calls, drop=drop)

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == GEOSEARCH_PATH:
            if calls is not None:
                calls.append(GEOSEARCH_CALL)
            if geosearch_params is not None:
                geosearch_params.append(dict(request.url.params))
            return _geosearch_response(request, geosearch_body, geosearch_status, geosearch_raw)
        return await socrata.handle_async_request(request)

    return httpx.MockTransport(handler)


def offline_transport(calls: list[str]) -> httpx.MockTransport:
    """No network: every request fails to connect, and its URL is appended to ``calls``."""

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        raise httpx.ConnectError("offline: no route to host", request=request)

    return httpx.MockTransport(handler)
