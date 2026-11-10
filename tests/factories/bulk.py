"""Recorded Socrata rows for the bulk jobs, with overrides, plus a paging mock transport."""

import json
from pathlib import Path
from typing import Any

import httpx

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "socrata"


def _recorded(dataset_id: str) -> dict[str, Any]:
    rows: list[dict[str, Any]] = json.loads(
        (_FIXTURES / f"{dataset_id}.json").read_text(encoding="utf-8")
    )
    return rows[0]


def footprint_socrata_row(**overrides: Any) -> dict[str, Any]:
    """The recorded canary footprint (BIN 1050350 on 1015590019), with overrides."""
    return {**_recorded("5zhs-2jue"), **overrides}


def acris_code_socrata_row(**overrides: Any) -> dict[str, Any]:
    """The recorded DEED control code, with overrides."""
    return {**_recorded("7isb-wh4c"), **overrides}


def paging_transport(
    dataset_id: str,
    pages: list[list[dict[str, Any]]],
    *,
    rows_updated_at: int = 1_700_000_000_000,
    calls: list[dict[str, str]] | None = None,
) -> httpx.MockTransport:
    """Serve view metadata and ``pages`` by page index (``$offset`` / ``$limit``)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(f"/api/views/{dataset_id}.json"):
            return httpx.Response(200, json={"rowsUpdatedAt": rows_updated_at})
        if request.url.path.endswith(f"/resource/{dataset_id}.json"):
            params = dict(request.url.params)
            if calls is not None:
                calls.append(params)
            index = int(params["$offset"]) // max(int(params["$limit"]), 1)
            return httpx.Response(200, json=pages[index] if index < len(pages) else [])
        raise AssertionError(f"unexpected request {request.url}")

    return httpx.MockTransport(handler)
