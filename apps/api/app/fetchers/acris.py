"""ACRIS ownership and sale history: Legals → Master → Parties, per lot.

No ACRIS dataset has a BBL column, so the chain is built in order:

1. Legals ``8h5j-fqxa``: borough/block/lot (unpadded; number columns) → document IDs.
   A condo billing lot (7501-7599, or PLUTO ``condono`` set) queries the block and keeps the
   billing lot plus the unit range 1001-6999: unit sales are recorded on the unit lots.
2. Master ``bnx9-e6tj``: document ID → doc_type, date, amount (DECIMAL), percent_trans.
3. Parties ``636b-3b5g``: document ID → names, one-to-many, with ``party_type`` 1/2/3.
4. Codes ``7isb-wh4c`` are the bulk ``acris_codes`` table: doc_type → role labels. Roles are
   resolved when the section is read (``app/repositories/acris.py``), never here.

Staten Island is in ACRIS, but only as transfer-tax returns (RPTT, RPTT&RET): its deeds and
mortgages are recorded with the Richmond County Clerk (live sample, 2026-11-10).

One fetch writes all three tables, so a single fetch key (``acris_legals``) tracks it. Its
payload as-of date is the dataset's ``max(good_through_date)``: the date ACRIS is loaded
through (2026-09-30 on 2026-11-10, about six weeks behind). A row's own good_through_date is
when that record was last loaded, so the minimum over a lot's rows is just its oldest record
(2015-07-31 for the canary), not the data's freshness.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.socrata import SocrataClient
from app.datasets.registry import get_config
from app.fetchers.base import Lot, chunked, fetch_rows, lot_where
from app.identity import is_condo_billing_lot, parse_bbl
from app.parsing import parse_decimal, parse_source_date, parse_text, parse_utc
from app.repositories import acris as repo
from app.schemas.property import Dataset
from app.services.lot_fetch import FetchResult

LEGALS_ID = "8h5j-fqxa"
MASTER_ID = "bnx9-e6tj"
PARTIES_ID = "636b-3b5g"
# Document IDs per IN (...) list: keeps the request URL well under Socrata's limit.
DOCUMENT_CHUNK = 100
CONDO_UNIT_LOTS = (1001, 6999)
_PERCENT_MAX = 100


def legals_where(lot: Lot) -> str:
    """The Legals query: the lot itself, or for a condo billing lot the block's unit range."""
    if not is_condo_billing_lot(lot.bbl, condono=lot.condono):
        return lot_where(get_config(Dataset.ACRIS_LEGALS.value), lot)
    borough, block, lot_number = parse_bbl(lot.bbl)
    low, high = CONDO_UNIT_LOTS
    return (
        f"borough = '{int(borough)}' AND block = '{int(block)}' AND "
        f"(lot = {int(lot_number)} OR (lot >= {low} AND lot <= {high}))"
    )


def _as_datetime(value: date | None) -> datetime | None:
    return datetime.combine(value, time.min, tzinfo=UTC) if value is not None else None


def map_legal(row: dict[str, Any], bbl: str, fetched_at: datetime) -> dict[str, Any] | None:
    document_id = parse_text(row.get("document_id"))
    if document_id is None:
        return None
    return {
        "kind": "legal",
        "document_id": document_id,
        "bbl": bbl,
        "easement": parse_text(row.get("easement")),
        "partial_lot": parse_text(row.get("partial_lot")),
        "property_type": parse_text(row.get("property_type")),
        "good_through_date": parse_source_date(row.get("good_through_date")),
        "fetched_at": fetched_at,
    }


def map_master(row: dict[str, Any], fetched_at: datetime) -> dict[str, Any] | None:
    document_id = parse_text(row.get("document_id"))
    doc_type = parse_text(row.get("doc_type"))
    if document_id is None or doc_type is None:
        return None
    percent = parse_decimal(row.get("percent_trans"))
    if percent is not None and not 0 <= percent <= _PERCENT_MAX:
        percent = None
    return {
        "kind": "master",
        "document_id": document_id,
        "doc_type": doc_type,
        "document_date": parse_source_date(row.get("document_date")),
        # document_amt is the loan amount on a mortgage, not a price: only the sales query
        # decides what counts as a sale.
        "document_amt": parse_decimal(row.get("document_amt")),
        "percent_trans": percent,
        "recorded_datetime": parse_utc(row.get("recorded_datetime")),
        "good_through_date": parse_source_date(row.get("good_through_date")),
        "fetched_at": fetched_at,
    }


def _party_hash(fields: list[str | None]) -> bytes:
    return hashlib.sha256("\x1f".join(f or "" for f in fields).encode()).digest()


def map_party(row: dict[str, Any], fetched_at: datetime) -> dict[str, Any] | None:
    document_id = parse_text(row.get("document_id"))
    name = parse_text(row.get("name"))
    party_type = parse_text(row.get("party_type"))
    if document_id is None or name is None or party_type not in ("1", "2", "3"):
        return None
    address = [
        parse_text(row.get(k))
        for k in ("address_1", "address_2", "city", "state", "zip", "country")
    ]
    return {
        "kind": "party",
        "document_id": document_id,
        "row_hash": _party_hash([party_type, " ".join(name.split()), *address]),
        "party_type": int(party_type),
        "name": " ".join(name.split()),
        "address_1": address[0],
        "address_2": address[1],
        "city": address[2],
        "state": address[3],
        "zip": address[4],
        "country": address[5],
        "fetched_at": fetched_at,
    }


_DOCUMENT_ID = re.compile(r"^[A-Za-z0-9_]+$")


def _quote_document_id(document_id: str) -> str:
    """A Socrata string literal for an ACRIS document ID ('2024011100236004', 'FT_16...').

    An ID outside that alphabet fails the fetch (the section reports unavailable) rather
    than being dropped silently or interpolated into ``$where``.
    """
    if not _DOCUMENT_ID.match(document_id):
        msg = f"unexpected ACRIS document_id {document_id!r}"
        raise ValueError(msg)
    return f"'{document_id}'"


def _dedupe(rows: list[dict[str, Any]], *key: str) -> list[dict[str, Any]]:
    return list({tuple(r[k] for k in key): r for r in rows}.values())


@dataclass(frozen=True, slots=True)
class AcrisFetcher:
    fetch_key: str = Dataset.ACRIS_LEGALS.value

    async def fetch(self, socrata: SocrataClient, lot: Lot) -> FetchResult:
        # Captured before the rows, so the payload is never older than its as-of date.
        good_through = parse_source_date(await socrata.column_max(LEGALS_ID, "good_through_date"))
        captured = await socrata.rows_updated_at(LEGALS_ID)
        fetched_at = datetime.now(tz=UTC)
        legal_rows = await fetch_rows(socrata, LEGALS_ID, legals_where(lot))
        legals = _dedupe(
            [m for r in legal_rows if (m := map_legal(r, lot.bbl, fetched_at)) is not None],
            "document_id",
        )
        masters: list[dict[str, Any]] = []
        parties: list[dict[str, Any]] = []
        for chunk in chunked(sorted({r["document_id"] for r in legals}), DOCUMENT_CHUNK):
            where = f"document_id IN ({', '.join(_quote_document_id(d) for d in chunk)})"
            for row in await fetch_rows(socrata, MASTER_ID, where):
                if (m := map_master(row, fetched_at)) is not None:
                    masters.append(m)
            for row in await fetch_rows(socrata, PARTIES_ID, where):
                if (p := map_party(row, fetched_at)) is not None:
                    parties.append(p)
        masters = _dedupe(masters, "document_id")
        parties = _dedupe(parties, "document_id", "row_hash")
        source_as_of = _as_datetime(good_through) or captured
        return FetchResult(rows=[*legals, *masters, *parties], source_as_of=source_as_of)

    async def replace(self, session: AsyncSession, bbl: str, rows: list[dict[str, Any]]) -> None:
        await repo.replace_for_lot(
            session,
            bbl,
            legals=[r for r in rows if r["kind"] == "legal"],
            masters=[r for r in rows if r["kind"] == "master"],
            parties=[r for r in rows if r["kind"] == "party"],
        )


ACRIS_FETCHER = AcrisFetcher()
