"""building_footprints: drop mpluto_bbl, superseded by mappluto_bbl (added in 0008)

Contract step. Apply only once no running pod or job reads or writes mpluto_bbl.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("building_footprints_mpluto_bbl_idx", table_name="building_footprints")
    op.drop_constraint("building_footprints_mpluto_bbl_check", "building_footprints", type_="check")
    op.drop_column("building_footprints", "mpluto_bbl")


def downgrade() -> None:
    op.add_column(
        "building_footprints",
        sa.Column("mpluto_bbl", sa.CHAR(length=10), nullable=True),
    )
    op.create_check_constraint(
        "building_footprints_mpluto_bbl_check",
        "building_footprints",
        "mpluto_bbl IS NULL OR mpluto_bbl ~ '^[1-5][0-9]{9}$'",
    )
    op.execute("UPDATE building_footprints SET mpluto_bbl = mappluto_bbl")
    op.create_index("building_footprints_mpluto_bbl_idx", "building_footprints", ["mpluto_bbl"])
