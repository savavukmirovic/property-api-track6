"""PLUTO lot reads and the bulk-load freshness the profile is built on."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.property import Dataset


@dataclass(frozen=True, slots=True)
class PlutoLot:
    """The PLUTO columns a profile reads for one lot."""

    address: str | None
    zonedist1: str | None
    overlay1: str | None
    builtfar: float | None
    residfar: float | None
    commfar: float | None
    facilfar: float | None
    ownername: str | None
    condono: str | None


class PropertyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def pluto_loaded(self) -> bool:
        """True once a non-dry-run PLUTO ingest has succeeded."""
        result = await self._session.execute(
            text(
                """
                SELECT EXISTS (
                    SELECT 1 FROM ingest_runs
                    WHERE dataset = :dataset AND dry_run = false AND status = 'succeeded'
                )
                """
            ),
            {"dataset": Dataset.PLUTO.value},
        )
        return bool(result.scalar_one())

    async def get_lot(self, bbl: str) -> PlutoLot | None:
        """The lot's PLUTO row, or None when PLUTO has no row for this BBL."""
        result = await self._session.execute(
            text(
                """
                SELECT address, zonedist1, overlay1, builtfar, residfar, commfar, facilfar,
                       ownername, condono
                FROM pluto WHERE bbl = :bbl
                """
            ),
            {"bbl": bbl},
        )
        row = result.mappings().first()
        if row is None:
            return None
        return PlutoLot(
            address=row["address"],
            zonedist1=row["zonedist1"],
            overlay1=row["overlay1"],
            builtfar=row["builtfar"],
            residfar=row["residfar"],
            commfar=row["commfar"],
            facilfar=row["facilfar"],
            ownername=row["ownername"],
            condono=row["condono"],
        )

    async def bulk_as_of(self) -> dict[str, datetime | None]:
        """Per dataset, ``source_as_of`` of its latest full, succeeded, dated ingest run.

        Dry runs, runs that did not succeed and runs without a ``source_as_of`` are ignored,
        so a dataset that has never loaded is absent from the mapping (``build_sources``
        counts an absent key as not loaded). Keys are ``Dataset`` values.
        """
        result = await self._session.execute(
            text(
                """
                SELECT DISTINCT ON (dataset) dataset, source_as_of
                FROM ingest_runs
                WHERE dry_run = false AND status = 'succeeded' AND source_as_of IS NOT NULL
                ORDER BY dataset, started_at DESC, id DESC
                """
            )
        )
        return {str(row.dataset): row.source_as_of for row in result}
