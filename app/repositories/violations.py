"""DOB, ECB and HPD violations for one lot: replace-the-set writes and section reads.

Business keys: dob_violations (source, violation_id); ecb_violations ecb_violation_number;
hpd_violations violationid. A refetch deletes the lot's previous set for that source and
upserts the new one, so re-fetching never duplicates and resolved-then-removed records go.
"""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.property import DobViolation, EcbViolation, HpdViolation

_DOB_UPSERT = text(
    """
    INSERT INTO dob_violations (
        source, violation_id, bbl, bin, issued_date, status_raw, status,
        violation_type, description, raw, fetched_at
    )
    VALUES (
        :source, :violation_id, :bbl, :bin, :issued_date, :status_raw, :status,
        :violation_type, :description, CAST(:raw AS jsonb), :fetched_at
    )
    ON CONFLICT (source, violation_id) DO UPDATE SET
        bbl = EXCLUDED.bbl,
        bin = EXCLUDED.bin,
        issued_date = EXCLUDED.issued_date,
        status_raw = EXCLUDED.status_raw,
        status = EXCLUDED.status,
        violation_type = EXCLUDED.violation_type,
        description = EXCLUDED.description,
        raw = EXCLUDED.raw,
        fetched_at = EXCLUDED.fetched_at
    """
)

_ECB_UPSERT = text(
    """
    INSERT INTO ecb_violations (
        ecb_violation_number, bbl, bin, issued_date, status_raw, status, description,
        penalty_imposed, balance_due, raw, fetched_at
    )
    VALUES (
        :ecb_violation_number, :bbl, :bin, :issued_date, :status_raw, :status, :description,
        :penalty_imposed, :balance_due, CAST(:raw AS jsonb), :fetched_at
    )
    ON CONFLICT (ecb_violation_number) DO UPDATE SET
        bbl = EXCLUDED.bbl,
        bin = EXCLUDED.bin,
        issued_date = EXCLUDED.issued_date,
        status_raw = EXCLUDED.status_raw,
        status = EXCLUDED.status,
        description = EXCLUDED.description,
        penalty_imposed = EXCLUDED.penalty_imposed,
        balance_due = EXCLUDED.balance_due,
        raw = EXCLUDED.raw,
        fetched_at = EXCLUDED.fetched_at
    """
)

_HPD_UPSERT = text(
    """
    INSERT INTO hpd_violations (
        violationid, bbl, bin, violation_class, issued_date, status_raw, status,
        description, raw, fetched_at
    )
    VALUES (
        :violationid, :bbl, :bin, :violation_class, :issued_date, :status_raw, :status,
        :description, CAST(:raw AS jsonb), :fetched_at
    )
    ON CONFLICT (violationid) DO UPDATE SET
        bbl = EXCLUDED.bbl,
        bin = EXCLUDED.bin,
        violation_class = EXCLUDED.violation_class,
        issued_date = EXCLUDED.issued_date,
        status_raw = EXCLUDED.status_raw,
        status = EXCLUDED.status,
        description = EXCLUDED.description,
        raw = EXCLUDED.raw,
        fetched_at = EXCLUDED.fetched_at
    """
)


async def _replace_dob(
    session: AsyncSession, bbl: str, source: str, rows: list[dict[str, Any]]
) -> None:
    await session.execute(
        text("DELETE FROM dob_violations WHERE bbl = :bbl AND source = :source"),
        {"bbl": bbl, "source": source},
    )
    if rows:
        await session.execute(_DOB_UPSERT, rows)


async def replace_dob_bis(session: AsyncSession, bbl: str, rows: list[dict[str, Any]]) -> None:
    await _replace_dob(session, bbl, "bis", rows)


async def replace_dob_now(session: AsyncSession, bbl: str, rows: list[dict[str, Any]]) -> None:
    await _replace_dob(session, bbl, "dob_now", rows)


async def replace_ecb(session: AsyncSession, bbl: str, rows: list[dict[str, Any]]) -> None:
    await session.execute(text("DELETE FROM ecb_violations WHERE bbl = :bbl"), {"bbl": bbl})
    if rows:
        await session.execute(_ECB_UPSERT, rows)


async def replace_hpd(session: AsyncSession, bbl: str, rows: list[dict[str, Any]]) -> None:
    await session.execute(text("DELETE FROM hpd_violations WHERE bbl = :bbl"), {"bbl": bbl})
    if rows:
        await session.execute(_HPD_UPSERT, rows)


class ViolationsRepository:
    """Section reads, newest first (undated last), then by ID for a stable order."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def dob(self, bbl: str) -> list[DobViolation]:
        result = await self._session.execute(
            text(
                """
                SELECT violation_id, bin, issued_date, status, description, violation_type
                FROM dob_violations WHERE bbl = :bbl
                ORDER BY issued_date DESC NULLS LAST, source, violation_id
                """
            ),
            {"bbl": bbl},
        )
        return [DobViolation.model_validate(dict(r._mapping)) for r in result]

    async def ecb(self, bbl: str) -> list[EcbViolation]:
        result = await self._session.execute(
            text(
                """
                SELECT ecb_violation_number AS violation_id, bin, issued_date, status,
                       description, penalty_imposed, balance_due
                FROM ecb_violations WHERE bbl = :bbl
                ORDER BY issued_date DESC NULLS LAST, ecb_violation_number
                """
            ),
            {"bbl": bbl},
        )
        return [EcbViolation.model_validate(dict(r._mapping)) for r in result]

    async def hpd(self, bbl: str) -> list[HpdViolation]:
        result = await self._session.execute(
            text(
                """
                SELECT violationid AS violation_id, bin, issued_date, status, description,
                       violation_class
                FROM hpd_violations WHERE bbl = :bbl
                ORDER BY issued_date DESC NULLS LAST, violationid
                """
            ),
            {"bbl": bbl},
        )
        return [HpdViolation.model_validate(dict(r._mapping)) for r in result]
