"""building_footprints table

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-09
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


class _Geometry(sa.types.UserDefinedType[Any]):
    cache_ok = True

    def __init__(self, spec: str) -> None:
        self.spec = spec

    def get_col_spec(self, **kw: Any) -> str:
        return f"geometry({self.spec})"


def upgrade() -> None:
    op.create_table(
        "building_footprints",
        sa.Column("footprint_id", sa.Text(), nullable=False),
        sa.Column("bin", sa.CHAR(length=7), nullable=False),
        sa.Column("base_bbl", sa.CHAR(length=10), nullable=True),
        sa.Column("mpluto_bbl", sa.CHAR(length=10), nullable=True),
        sa.Column("geom", _Geometry("MultiPolygon, 4326"), nullable=True),
        sa.Column("raw", JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("bin ~ '^[1-5][0-9]{6}$'", name="building_footprints_bin_check"),
        sa.CheckConstraint(
            "base_bbl IS NULL OR base_bbl ~ '^[1-5][0-9]{9}$'",
            name="building_footprints_base_bbl_check",
        ),
        sa.CheckConstraint(
            "mpluto_bbl IS NULL OR mpluto_bbl ~ '^[1-5][0-9]{9}$'",
            name="building_footprints_mpluto_bbl_check",
        ),
        sa.PrimaryKeyConstraint("footprint_id"),
    )
    op.create_index("building_footprints_bin_idx", "building_footprints", ["bin"])
    op.create_index("building_footprints_base_bbl_idx", "building_footprints", ["base_bbl"])
    op.create_index("building_footprints_mpluto_bbl_idx", "building_footprints", ["mpluto_bbl"])
    op.create_index(
        "building_footprints_geom_idx",
        "building_footprints",
        ["geom"],
        postgresql_using="gist",
    )


def downgrade() -> None:
    op.drop_index(
        "building_footprints_geom_idx",
        table_name="building_footprints",
        postgresql_using="gist",
    )
    op.drop_index("building_footprints_mpluto_bbl_idx", table_name="building_footprints")
    op.drop_index("building_footprints_base_bbl_idx", table_name="building_footprints")
    op.drop_index("building_footprints_bin_idx", table_name="building_footprints")
    op.drop_table("building_footprints")
