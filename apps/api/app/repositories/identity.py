"""BBL → BIN crosswalk, from building_footprints."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class IdentityRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def bins_for_bbl(self, bbl: str) -> list[str]:
        """Every building on the lot, as sorted 7-digit BINs. Empty for a vacant lot.

        Matches the tax lot (``base_bbl``) and the MapPLUTO lot (``mappluto_bbl``, the
        condo billing lot for condo buildings). Placeholder BINs are never stored; the
        filter here is a second guard.
        """
        result = await self._session.execute(
            text(
                """
                SELECT DISTINCT bin
                FROM building_footprints
                WHERE (base_bbl = :bbl OR mappluto_bbl = :bbl)
                  AND bin !~ '^[1-5]000000$'
                ORDER BY bin
                """
            ),
            {"bbl": bbl},
        )
        return [str(row[0]) for row in result]
