"""Record a lot's violations from NYC Open Data, for the golden sets.

Run by hand, online, on the host; never in the stack:

    uv run --locked python -m evals.record --bbl 1008370012 --bbl 1010540054

It writes evals/golden/rows/<bbl>.json: per source, the lot's most recent rows (up to
ROWS_PER_SOURCE) with only the fields the agents read, so no respondent's name or address
is kept. The lot is queried as app.fetchers.base.lot_where queries it, without the BIN
clause, and with every lot padding ECB and DOB BIS use: recent ECB rows carry a four-digit
lot ("0019") where older ones carry five ("00019").

This module never imports ``agents``: the local-only guard would refuse the connection.
"""

import argparse
import json
import re
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import httpx

ROWS_DIR: Final = Path(__file__).parent / "golden" / "rows"
SOCRATA: Final = "https://data.cityofnewyork.us/resource"
ROWS_PER_SOURCE: Final = 300
RETRY_AFTER: Final = (5.0, 20.0)  # seconds before each new attempt, after a 5xx or a timeout
BOROUGHS: Final = {
    "1": "MANHATTAN",
    "2": "BRONX",
    "3": "BROOKLYN",
    "4": "QUEENS",
    "5": "STATEN ISLAND",
}
# DOB BIS writes a few legacy rows' borough as a letter (app.datasets.registry).
_BOROUGH_LETTERS: Final = {"1": "M", "4": "Q", "5": "S"}
_BBL = re.compile(r"[1-5][0-9]{9}")


class Source:
    """A violation dataset: where a lot's rows are, which fields are kept, which is newest."""

    def __init__(self, dataset: str, fields: str, newest: str, where: str, *, padded: bool) -> None:
        self.dataset = dataset
        self.fields = re.compile(fields)
        self.newest = newest
        self.where = where
        self.padded = padded

    def lot_where(self, bbl: str) -> str:
        borough, block, lot = bbl[0], bbl[1:6], bbl[6:10]
        if self.padded:
            lots = sorted({lot.zfill(5), lot, lot.lstrip("0") or "0"})
            block_value = block
        else:
            lots = [lot.lstrip("0") or "0"]
            block_value = block.lstrip("0") or "0"
        boroughs = ", ".join(
            f"'{value}'" for value in (borough, *_BOROUGH_LETTERS.get(borough, ""))
        )
        quoted = ", ".join(f"'{value}'" for value in lots)
        return self.where.format(
            borough=borough,
            boroughs=boroughs,
            name=BOROUGHS[borough],
            block=block_value,
            lots=quoted,
        )

    def keep(self, row: dict[str, Any]) -> dict[str, Any]:
        return {field: value for field, value in row.items() if self.fields.fullmatch(field)}


# Keyed as the API's ViolationSource names them.
SOURCES: Final = {
    "hpd": Source(
        "wvxf-dwi5",
        r"violationid|class|novdescription|novissueddate|inspectiondate|currentstatus"
        r"|violationstatus",
        "novissueddate",
        "boroid = '{borough}' AND block = '{block}' AND lot IN ({lots})",
        padded=False,
    ),
    "ecb": Source(
        "6bgk-3dad",
        r"ecb_violation_number|issue_date|ecb_violation_status|violation_type"
        r"|violation_description|section_law_description[0-9]+",
        "issue_date",
        "boro = '{borough}' AND block = '{block}' AND lot IN ({lots})",
        padded=True,
    ),
    "dob_bis": Source(
        "3h2n-5cm9",
        r"number|issue_date|violation_type|violation_category|description|ecb_number",
        "issue_date",
        "boro IN ({boroughs}) AND block = '{block}' AND lot IN ({lots})",
        padded=True,
    ),
    "dob_now": Source(
        "855j-jady",
        r"violation_number|violation_issue_date|violation_type|violation_status"
        r"|violation_remarks",
        "violation_issue_date",
        "upper(borough) = '{name}' AND block = '{block}' AND lot IN ({lots})",
        padded=False,
    ),
}


def _get(client: httpx.Client, url: str, params: dict[str, str]) -> Any:
    for wait in (*RETRY_AFTER, None):
        try:
            response = client.get(url, params=params)
            if response.status_code < 500 or wait is None:
                response.raise_for_status()
                return response.json()
        except httpx.TimeoutException:
            if wait is None:
                raise
        time.sleep(wait)
    raise AssertionError("unreachable")


def record(client: httpx.Client, bbl: str) -> dict[str, Any]:
    """One lot's recording: the query per source, and the rows it returned."""
    queries: dict[str, str] = {}
    rows: dict[str, list[dict[str, Any]]] = {}
    for name, source in SOURCES.items():
        where = source.lot_where(bbl)
        found = _get(
            client,
            f"{SOCRATA}/{source.dataset}.json",
            {
                "$where": where,
                "$order": f"{source.newest} DESC, :id",
                "$limit": str(ROWS_PER_SOURCE),
            },
        )
        queries[name] = where
        rows[name] = [source.keep(row) for row in found]
    return {
        "bbl": bbl,
        "recorded_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "rows_per_source": ROWS_PER_SOURCE,
        "datasets": {name: source.dataset for name, source in SOURCES.items()},
        "queries": queries,
        "rows": rows,
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Record a lot's violations from NYC Open Data, for the golden sets."
    )
    parser.add_argument("--bbl", action="append", required=True, help="a 10-digit BBL")
    args = parser.parse_args(argv)
    bad = [bbl for bbl in args.bbl if not _BBL.fullmatch(bbl)]
    if bad:
        parser.error(f"not a BBL: {', '.join(bad)}")
    ROWS_DIR.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=180, headers={"User-Agent": "property-api-golden-sets"}) as client:
        for bbl in args.bbl:
            recorded = record(client, bbl)
            path = ROWS_DIR / f"{bbl}.json"
            path.write_text(json.dumps(recorded, indent=1, ensure_ascii=False) + "\n")
            counts = {name: len(rows) for name, rows in recorded["rows"].items()}
            print(f"{bbl}: {counts} -> {path.relative_to(ROWS_DIR.parents[2])}")


if __name__ == "__main__":
    main()
