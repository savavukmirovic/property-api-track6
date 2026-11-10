"""per-lot record keys for violations and permits

The per-lot cache tables were keyed by the source ID alone, so a record matched by two lots
(a condo's tax lot and billing lot share BINs; an ECB record filed under a neighbouring lot
is matched by block/lot for one and by BIN for the other) moved to whichever lot was
fetched last, and the other lot silently showed fewer violations or none.

Each record is now unique per lot: a UNIQUE index on (bbl, <source key>) replaces the
source-only primary key. ``bbl`` stays nullable and is not altered (NULLS NOT DISTINCT keeps
NULL-bbl rows unique too). The cached bbl_fetches entries for these sources are cleared, so
every lot refetches on its next request and records that had moved away come back.

Deploy note: ship together with the repository change. The old code's ON CONFLICT targets
(the source-only keys) do not exist after this revision.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-10
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# table -> (old primary key columns, new per-lot unique key columns)
_KEYS: dict[str, tuple[list[str], list[str]]] = {
    "dob_violations": (["source", "violation_id"], ["bbl", "source", "violation_id"]),
    "ecb_violations": (["ecb_violation_number"], ["bbl", "ecb_violation_number"]),
    "hpd_violations": (["violationid"], ["bbl", "violationid"]),
    "dob_permits": (["source", "permit_id"], ["bbl", "source", "permit_id"]),
}

_FETCH_KEYS = (
    "dob_violations",
    "dob_safety_violations",
    "ecb_violations",
    "hpd_violations",
    "dob_permits_bis",
    "dob_permits_now",
)


def _clear_fetch_cache() -> None:
    keys = ", ".join(f"'{k}'" for k in _FETCH_KEYS)
    op.execute(f"DELETE FROM bbl_fetches WHERE fetch_key IN ({keys})")  # noqa: S608 - constants


def upgrade() -> None:
    for table, (_old_key, new_key) in _KEYS.items():
        op.drop_constraint(f"{table}_pkey", table, type_="primary")
        op.create_index(
            f"{table}_lot_key",
            table,
            new_key,
            unique=True,
            postgresql_nulls_not_distinct=True,
        )
    _clear_fetch_cache()


def downgrade() -> None:
    for table, (old_key, _new_key) in _KEYS.items():
        # One row per old key again: keep the most recently fetched copy.
        same_key = " AND ".join(f"a.{c} = b.{c}" for c in old_key)
        op.execute(
            f"""
            DELETE FROM {table} a USING {table} b
            WHERE {same_key}
              AND (a.fetched_at < b.fetched_at
                   OR (a.fetched_at = b.fetched_at AND a.ctid < b.ctid))
            """  # noqa: S608 - table and column names are module constants
        )
        op.drop_index(f"{table}_lot_key", table_name=table)
        op.create_primary_key(f"{table}_pkey", table, old_key)
    # The deduped sets are incomplete for the lots that lost rows: refetch them all.
    _clear_fetch_cache()
