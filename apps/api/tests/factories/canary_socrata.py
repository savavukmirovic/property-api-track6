"""Recorded canary rows (tests/fixtures/socrata/canary) and a Socrata mock that filters them.

The mock applies a lot query the way Socrata does on text columns: block and lot match
only as exact strings, so a wrong padding style returns nothing. (On HPD and ACRIS the real
columns are numbers and Socrata casts the literal, so this is stricter than live there.)
"""

import json
import re
from pathlib import Path
from typing import Any

import httpx

from app.datasets.registry import REGISTRY

CANARY_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "socrata" / "canary"
ROWS_UPDATED_AT = 1_794_130_746  # epoch seconds, as Socrata sends it (2026-11-08)

# Every per-lot dataset names its columns block and lot (see LotColumns in the registry).
_LOT = re.compile(r"\bblock = '(\d+)' AND lot = '(\d+)'")
_MAX = re.compile(r"max\((\w+)\) AS value")
_BINS = re.compile(r"(\w+) IN \(([^)]*)\)\s*$")


def canary_rows(socrata_id: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = json.loads(
        (CANARY_FIXTURES / f"{socrata_id}.json").read_text(encoding="utf-8")
    )
    return rows


def _matches(row: dict[str, Any], where: str) -> bool:
    lot = _LOT.search(where)
    if lot is not None:
        block, lot_value = lot.groups()
        if row.get("block") == block and row.get("lot") == lot_value:
            return True
    bins = _BINS.search(where)
    if bins is not None:
        column, values = bins.groups()
        wanted = {v.strip().strip("'") for v in values.split(",")}
        if row.get(column) in wanted:
            return True
    return False


def canary_socrata_transport(
    *,
    fail: set[str] | None = None,
    calls: list[str] | None = None,
    drop: dict[str, int] | None = None,
) -> httpx.MockTransport:
    """Serve every recorded canary dataset; datasets in ``fail`` answer 503.

    ``drop`` removes the first N matching rows of a dataset, as if upstream deleted them.
    """
    known = {
        c.socrata_id
        for c in REGISTRY.values()
        if (CANARY_FIXTURES / f"{c.socrata_id}.json").exists()
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        dataset = path.rsplit("/", 1)[-1].removesuffix(".json")
        if calls is not None:
            calls.append(dataset)
        if fail and dataset in fail:
            return httpx.Response(503)
        if path.startswith("/api/views/") and dataset in known:
            return httpx.Response(200, json={"rowsUpdatedAt": ROWS_UPDATED_AT})
        if path.startswith("/resource/") and dataset in known:
            params = dict(request.url.params)
            aggregate = _MAX.fullmatch(params.get("$select", ""))
            if aggregate is not None:  # column_max: a dataset-wide max(column)
                values = [str(r[aggregate[1]]) for r in canary_rows(dataset) if r.get(aggregate[1])]
                return httpx.Response(200, json=[{"value": max(values)}] if values else [{}])
            assert params["$order"] == ":id"
            matched = [r for r in canary_rows(dataset) if _matches(r, params["$where"])]
            if drop and dataset in drop:
                matched = matched[drop[dataset] :]
            offset, limit = int(params["$offset"]), int(params["$limit"])
            return httpx.Response(200, json=matched[offset : offset + limit])
        raise AssertionError(f"unexpected request {request.url}")

    return httpx.MockTransport(handler)
