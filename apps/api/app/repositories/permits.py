"""dob_permits for one lot: replace-the-set per source, and the combined section read.

Business key: (bbl, source, permit_id), per lot since migration 0010, so a permit matched by
two lots (shared BINs) is kept for both. See app/fetchers/permits.py for how permit_id is
formed.
"""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.property import Permit

_UPSERT = text(
    """
    INSERT INTO dob_permits (
        source, permit_id, bbl, bin, work_type, status, issued_date, description, raw,
        fetched_at
    )
    VALUES (
        :source, :permit_id, :bbl, :bin, :work_type, :status, :issued_date, :description,
        CAST(:raw AS jsonb), :fetched_at
    )
    ON CONFLICT (bbl, source, permit_id) DO UPDATE SET
        bin = EXCLUDED.bin,
        work_type = EXCLUDED.work_type,
        status = EXCLUDED.status,
        issued_date = EXCLUDED.issued_date,
        description = EXCLUDED.description,
        raw = EXCLUDED.raw,
        fetched_at = EXCLUDED.fetched_at
    """
)


async def _replace(
    session: AsyncSession, bbl: str, source: str, rows: list[dict[str, Any]]
) -> None:
    await session.execute(
        text("DELETE FROM dob_permits WHERE bbl = :bbl AND source = :source"),
        {"bbl": bbl, "source": source},
    )
    if rows:
        await session.execute(_UPSERT, rows)


async def replace_bis(session: AsyncSession, bbl: str, rows: list[dict[str, Any]]) -> None:
    await _replace(session, bbl, "bis", rows)


async def replace_dob_now(session: AsyncSession, bbl: str, rows: list[dict[str, Any]]) -> None:
    await _replace(session, bbl, "dob_now", rows)


class PermitsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def for_lot(self, bbl: str) -> list[Permit]:
        """BIS and DOB NOW together, newest first (undated last)."""
        result = await self._session.execute(
            text(
                """
                SELECT source, permit_id, bin, work_type, status, issued_date, description
                FROM dob_permits WHERE bbl = :bbl
                ORDER BY issued_date DESC NULLS LAST, source, permit_id
                """
            ),
            {"bbl": bbl},
        )
        return [Permit.model_validate(dict(r._mapping)) for r in result]
