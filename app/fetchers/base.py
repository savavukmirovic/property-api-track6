"""The lot query every per-lot fetcher shares, and the paging loop that runs it.

A lot is matched by borough + block + lot in the dataset's own padding style, OR by any of
the lot's BINs. All formatting goes through ``normalise_bbl`` and ``normalise_bin``; the
literals interpolated into ``$where`` are therefore digits or fixed borough names only.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.clients.socrata import SocrataClient
from app.datasets.registry import DatasetConfig, LotColumns
from app.identity import normalise_bbl, normalise_bin, parse_bbl

PER_LOT_PAGE_SIZE = 5_000
# A lot with more rows than this in one dataset is treated as a failed fetch, not served
# truncated (the largest canary-class buildings have a few thousand HPD rows).
PER_LOT_MAX_ROWS = 50_000

BOROUGH_NAMES = {
    "1": "MANHATTAN",
    "2": "BRONX",
    "3": "BROOKLYN",
    "4": "QUEENS",
    "5": "STATEN ISLAND",
}
# Legacy single-letter boroughs in DOB BIS violations. 'B' (Bronx or Brooklyn) is ambiguous
# and deliberately absent: those rows are only matched by BIN.
_UNAMBIGUOUS_LETTERS = {"1": "M", "4": "Q", "5": "S"}


class LotTooLargeError(Exception):
    """A per-lot query returned more rows than PER_LOT_MAX_ROWS."""


@dataclass(frozen=True, slots=True)
class Lot:
    """The identity a per-lot fetch needs: the BBL and every BIN on it."""

    bbl: str
    bins: tuple[str, ...] = ()
    condono: str | None = field(default=None)


def _borough_clause(columns: LotColumns, digit: str) -> str:
    col = columns.borough
    if columns.borough_format == "name":
        return f"upper({col}) = '{BOROUGH_NAMES[digit]}'"
    if columns.borough_format == "digit_or_letter" and digit in _UNAMBIGUOUS_LETTERS:
        return f"{col} IN ('{digit}', '{_UNAMBIGUOUS_LETTERS[digit]}')"
    return f"{col} = '{digit}'"


def lot_where(config: DatasetConfig, lot: Lot) -> str:
    """Socrata ``$where`` for one lot in ``config``'s padding style, OR any of its BINs."""
    columns = config.lot_columns
    if columns is None:
        msg = f"{config.fetch_key} has no lot columns"
        raise ValueError(msg)
    if config.padding not in ("unpadded", "bis5"):
        msg = f"{config.fetch_key}: lot queries need 'unpadded' or 'bis5', got {config.padding}"
        raise ValueError(msg)
    borough, block, lot_number = parse_bbl(lot.bbl)
    block_s, lot_s = normalise_bbl(borough, block, lot_number, config.padding)
    clause = (
        f"({_borough_clause(columns, borough)} "
        f"AND {columns.block} = '{block_s}' AND {columns.lot} = '{lot_s}')"
    )
    if columns.bin is None or not lot.bins:
        return clause
    bins: set[str] = set()
    for raw in lot.bins:
        bin_value = normalise_bin(raw)
        if bin_value is None:
            msg = f"invalid BIN {raw!r} in {lot.bins!r}"
            raise ValueError(msg)
        bins.add(bin_value)
    quoted = ", ".join(f"'{b}'" for b in sorted(bins))
    return f"{clause} OR {columns.bin} IN ({quoted})"


async def fetch_rows(
    client: SocrataClient,
    dataset_id: str,
    where: str,
    *,
    page_size: int = PER_LOT_PAGE_SIZE,
    max_rows: int = PER_LOT_MAX_ROWS,
    select: str | None = None,
) -> list[dict[str, Any]]:
    """Every row matching ``where``, paged with the mandatory ``$order=:id``.

    No retries: this runs on the request path, and a failure marks the section
    unavailable instead of holding the request.
    """
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        params = {
            "$where": where,
            "$order": ":id",
            "$limit": str(page_size),
            "$offset": str(offset),
        }
        if select is not None:
            params["$select"] = select
        page = await client.get_rows(dataset_id, params)
        rows.extend(page)
        if len(rows) > max_rows:
            msg = f"{dataset_id}: more than {max_rows} rows for {where!r}"
            raise LotTooLargeError(msg)
        if len(page) < page_size:
            return rows
        offset += len(page)


def chunked(values: Sequence[str], size: int) -> list[list[str]]:
    """Split ``values`` for ``IN (...)`` lists that must stay under Socrata's URL limit."""
    return [list(values[i : i + size]) for i in range(0, len(values), size)]
