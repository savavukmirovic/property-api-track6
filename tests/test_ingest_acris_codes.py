from datetime import UTC, datetime

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.property import Dataset
from app.settings import Settings
from pipelines.ingest_acris_codes import SOCRATA_DATASET_ID, SPEC, acris_code_row_from_socrata
from pipelines.ingest_common import run_bulk_ingest
from tests.factories.bulk import acris_code_socrata_row, paging_transport

NOW = datetime(2026, 11, 10, tzinfo=UTC)


def _mortgage_row() -> dict[str, object]:
    return acris_code_socrata_row(
        **{
            "doc__type": "MTGE",
            "doc__type_description": "MORTGAGE",
            "class_code_description": "MORTGAGES & INSTRUMENTS",
            "party1_type": "MORTGAGOR/BORROWER",
            "party2_type": "MORTGAGEE/LENDER",
        }
    )


def test_maps_recorded_deed_code() -> None:
    mapped = acris_code_row_from_socrata(acris_code_socrata_row(), NOW)
    assert mapped is not None
    assert mapped["doc_type"] == "DEED"
    assert mapped["class_code_description"] == "DEEDS AND OTHER CONVEYANCES"
    assert (mapped["party1_type"], mapped["party2_type"]) == ("GRANTOR/SELLER", "GRANTEE/BUYER")
    assert mapped["party3_type"] is None


def test_skips_row_without_doc_type() -> None:
    assert acris_code_row_from_socrata(acris_code_socrata_row(**{"doc__type": " "}), NOW) is None
    row = acris_code_socrata_row()
    del row["doc__type"]
    assert acris_code_row_from_socrata(row, NOW) is None


async def test_ingest_is_idempotent_and_party1_role_depends_on_doc_type(
    db_session: AsyncSession, migrated_test_db: Settings
) -> None:
    before_id = int(
        (
            await db_session.execute(text("SELECT COALESCE(MAX(id), 0) FROM ingest_runs"))
        ).scalar_one()
    )
    try:
        for _ in range(2):
            transport = paging_transport(
                SOCRATA_DATASET_ID, [[acris_code_socrata_row(), _mortgage_row()]]
            )
            async with httpx.AsyncClient(transport=transport) as http:
                code = await run_bulk_ingest(
                    SPEC, dry_run=False, limit=None, http=http, settings=migrated_test_db
                )
            assert code == 0

        rows = (
            await db_session.execute(
                text(
                    "SELECT doc_type, party1_type FROM acris_codes "
                    "WHERE doc_type IN ('DEED', 'MTGE') ORDER BY doc_type"
                )
            )
        ).all()
        assert [tuple(r) for r in rows] == [
            ("DEED", "GRANTOR/SELLER"),
            ("MTGE", "MORTGAGOR/BORROWER"),
        ]
    finally:
        await db_session.rollback()
        await db_session.execute(text("DELETE FROM acris_codes WHERE doc_type IN ('DEED', 'MTGE')"))
        await db_session.execute(
            text("DELETE FROM ingest_runs WHERE dataset = :dataset AND id > :id"),
            {"dataset": Dataset.ACRIS_CODES.value, "id": before_id},
        )
        await db_session.commit()
