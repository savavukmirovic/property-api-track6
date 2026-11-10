"""Ingest ACRIS Document Control Codes (Socrata 7isb-wh4c).

A row is one ACRIS document type. Business key: ``doc_type`` (source ``doc__type``).
``party{1,2,3}_type`` are the role labels for ``acris_parties.party_type`` 1, 2 and 3 on
that document type: party 1 is GRANTOR/SELLER on a DEED but MORTGAGOR/BORROWER on a
MTGE, so roles are always resolved through this table, never hardcoded.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import text

from app.schemas.property import Dataset
from pipelines.ingest_common import BulkIngestSpec, bulk_main

SOCRATA_DATASET_ID = "7isb-wh4c"


def _text(row: dict[str, Any], key: str) -> str | None:
    value = row.get(key)
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def acris_code_row_from_socrata(
    row: dict[str, Any], ingested_at: datetime
) -> dict[str, Any] | None:
    """Map one control code to bind params. None (skipped) without a doc type."""
    doc_type = _text(row, "doc__type")
    if doc_type is None:
        return None
    return {
        "doc_type": doc_type,
        "doc_type_description": _text(row, "doc__type_description"),
        "class_code_description": _text(row, "class_code_description"),
        "party1_type": _text(row, "party1_type"),
        "party2_type": _text(row, "party2_type"),
        "party3_type": _text(row, "party3_type"),
        "ingested_at": ingested_at,
    }


_COLUMNS = (
    "doc_type, doc_type_description, class_code_description, "
    "party1_type, party2_type, party3_type, ingested_at"
)
_UPDATE = """
        doc_type_description = EXCLUDED.doc_type_description,
        class_code_description = EXCLUDED.class_code_description,
        party1_type = EXCLUDED.party1_type,
        party2_type = EXCLUDED.party2_type,
        party3_type = EXCLUDED.party3_type,
        ingested_at = EXCLUDED.ingested_at
"""

SPEC = BulkIngestSpec(
    dataset=Dataset.ACRIS_CODES.value,
    socrata_id=SOCRATA_DATASET_ID,
    map_row=acris_code_row_from_socrata,
    create_staging_sql=text(
        """
        CREATE TEMP TABLE acris_codes_ingest_staging (
            LIKE acris_codes INCLUDING DEFAULTS INCLUDING CONSTRAINTS INCLUDING INDEXES
        ) ON COMMIT DROP
        """
    ),
    insert_staging_sql=text(
        f"""
        INSERT INTO acris_codes_ingest_staging ({_COLUMNS})
        VALUES (
            :doc_type, :doc_type_description, :class_code_description,
            :party1_type, :party2_type, :party3_type, :ingested_at
        )
        ON CONFLICT (doc_type) DO UPDATE SET {_UPDATE}
        """  # noqa: S608 - column lists are module constants, values are bound
    ),
    promote_sql=text(
        f"""
        INSERT INTO acris_codes ({_COLUMNS})
        SELECT {_COLUMNS} FROM acris_codes_ingest_staging
        ON CONFLICT (doc_type) DO UPDATE SET {_UPDATE}
        """  # noqa: S608 - column lists are module constants
    ),
)


def main(argv: list[str] | None = None) -> None:
    bulk_main(SPEC, "Ingest ACRIS document control codes into Postgres", argv)


if __name__ == "__main__":
    main()
