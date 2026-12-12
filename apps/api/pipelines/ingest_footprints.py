"""Ingest NYC Building Footprints (Socrata 5zhs-2jue): the BBL↔BIN crosswalk.

A row is one building footprint. Business key: ``footprint_id`` (the source ``doitt_id``).
A lot can have several buildings, so the crosswalk is BBL → set of BINs, never one BIN.

Only the identity columns are fetched (``$select``). The footprint polygons are not needed
by any profile section, and leaving them out cuts the payload by more than an order of
magnitude, so ``geom`` stays NULL.

``--bbl`` loads the footprints of those lots only (by ``base_bbl`` or ``mappluto_bbl``).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import text

from app.identity import is_test_lot, normalise_bbl_string, normalise_bin, parse_bbl
from app.schemas.property import Dataset
from pipelines.ingest_common import BulkIngestSpec, bbl_in, bulk_main

SOCRATA_DATASET_ID = "5zhs-2jue"
SELECT = "doitt_id,bin,base_bbl,mappluto_bbl,last_status_type"


def clean_bbl(raw: object) -> str | None:
    """A 10-digit BBL, or None for missing, malformed and test lots (block/lot 99999)."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        bbl = normalise_bbl_string(raw)
    except ValueError:
        return None
    _, block, lot = parse_bbl(bbl)
    if is_test_lot(block, lot):
        return None
    return bbl


def footprint_row_from_socrata(row: dict[str, Any], ingested_at: datetime) -> dict[str, Any] | None:
    """Map one footprint to bind params. None (skipped) without an ID or a real BIN."""
    footprint_id = footprint_key(row)
    if footprint_id is None:
        return None
    bin_value = normalise_bin(row.get("bin"))
    if bin_value is None:
        return None
    return {
        "footprint_id": footprint_id,
        "bin": bin_value,
        "base_bbl": clean_bbl(row.get("base_bbl")),
        "mappluto_bbl": clean_bbl(row.get("mappluto_bbl")),
        "raw": json.dumps(row),
        "ingested_at": ingested_at,
    }


_COLUMNS = "footprint_id, bin, base_bbl, mappluto_bbl, raw, ingested_at"
_UPDATE = """
        bin = EXCLUDED.bin,
        base_bbl = EXCLUDED.base_bbl,
        mappluto_bbl = EXCLUDED.mappluto_bbl,
        raw = EXCLUDED.raw,
        ingested_at = EXCLUDED.ingested_at
"""


def slice_where(bbls: Sequence[str]) -> str:
    """The footprints on these lots: both BBL columns are text in the source."""
    base = bbl_in("base_bbl", bbls, numeric=False)
    return f"{base} OR {bbl_in('mappluto_bbl', bbls, numeric=False)}"


def footprint_key(row: dict[str, Any]) -> str | None:
    raw_id = row.get("doitt_id")
    footprint_id = str(raw_id).strip() if raw_id is not None else ""
    return footprint_id or None


SPEC = BulkIngestSpec(
    dataset=Dataset.BUILDING_FOOTPRINTS.value,
    socrata_id=SOCRATA_DATASET_ID,
    select=SELECT,
    map_row=footprint_row_from_socrata,
    slice_where=slice_where,
    # A footprint whose BIN is now a placeholder or junk leaves the crosswalk.
    skipped_key=footprint_key,
    delete_skipped_sql=text(
        "DELETE FROM building_footprints WHERE footprint_id = ANY(CAST(:keys AS text[]))"
    ),
    create_staging_sql=text(
        """
        CREATE TEMP TABLE footprints_ingest_staging (
            LIKE building_footprints INCLUDING DEFAULTS INCLUDING CONSTRAINTS INCLUDING INDEXES
        ) ON COMMIT DROP
        """
    ),
    insert_staging_sql=text(
        f"""
        INSERT INTO footprints_ingest_staging ({_COLUMNS})
        VALUES (:footprint_id, :bin, :base_bbl, :mappluto_bbl, CAST(:raw AS jsonb), :ingested_at)
        ON CONFLICT (footprint_id) DO UPDATE SET {_UPDATE}
        """  # noqa: S608 - column lists are module constants, values are bound
    ),
    promote_sql=text(
        f"""
        INSERT INTO building_footprints ({_COLUMNS})
        SELECT {_COLUMNS} FROM footprints_ingest_staging
        ON CONFLICT (footprint_id) DO UPDATE SET {_UPDATE}
        """  # noqa: S608 - column lists are module constants
    ),
)


def main(argv: list[str] | None = None) -> None:
    bulk_main(SPEC, "Ingest NYC Building Footprints (BBL↔BIN crosswalk) into Postgres", argv)


if __name__ == "__main__":
    main()
