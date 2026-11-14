"""building_footprints: add mappluto_bbl (the upstream column name) and backfill it

Expand step. mpluto_bbl is left in place so pods and jobs still reading it keep working
during a deploy. 0009 drops it once nothing reads it.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "building_footprints",
        sa.Column("mappluto_bbl", sa.CHAR(length=10), nullable=True),
    )
    op.create_check_constraint(
        "building_footprints_mappluto_bbl_check",
        "building_footprints",
        "mappluto_bbl IS NULL OR mappluto_bbl ~ '^[1-5][0-9]{9}$'",
    )
    op.execute("UPDATE building_footprints SET mappluto_bbl = mpluto_bbl")
    op.create_index("building_footprints_mappluto_bbl_idx", "building_footprints", ["mappluto_bbl"])


def downgrade() -> None:
    op.drop_index("building_footprints_mappluto_bbl_idx", table_name="building_footprints")
    op.drop_constraint(
        "building_footprints_mappluto_bbl_check", "building_footprints", type_="check"
    )
    op.drop_column("building_footprints", "mappluto_bbl")
