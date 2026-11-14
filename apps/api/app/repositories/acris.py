"""ACRIS for one lot: writes for the Legals → Master → Parties chain, and the sales read.

Legals are per lot (PK document_id, bbl) and replaced as a set. Master and Parties are
document-level and shared by every lot a document covers, so they are never deleted by
lot: Master upserts on document_id, and a document's parties are replaced as a whole.

Sales (decided 2026-11-10, see the track plan):
- documents whose control code class is DEEDS AND OTHER CONVEYANCES, plus
- standalone transfer-tax returns (RPTT, RETT, RPTT&RET) with an amount above zero, filed
  for the entire lot (legals partial_lot 'E'), and no conveyance on the lot recorded the
  same day. The canary's 2024 transfer is one: an entity-interest transfer with no deed.
  Partial-lot returns (partial_lot 'P', e.g. one co-op apartment's share transfer filed
  against the building's lot) are not sales of the property. Staten Island's ACRIS
  records are only transfer-tax returns.

Mortgages and every other document type are never sales; their document_amt is a loan.
Party roles come from the control codes (party_type n → party{n}_type), never hardcoded:
party 1 is GRANTOR/SELLER on a DEED but MORTGAGOR/BORROWER on a MTGE.
"""

from collections import defaultdict
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.property import Party, Sale

CONVEYANCE_CLASS = "DEEDS AND OTHER CONVEYANCES"
TRANSFER_TAX_RETURNS = ("RPTT", "RETT", "RPTT&RET")

Role = Literal["grantor", "grantee"]


def party_role(party_type: int, labels: tuple[str | None, str | None, str | None]) -> Role | None:
    """The role of ``party_type`` (1-3) on a document, from its control-code labels."""
    if not 1 <= party_type <= len(labels):
        return None
    label = (labels[party_type - 1] or "").upper()
    if "GRANTOR" in label:
        return "grantor"
    if "GRANTEE" in label:
        return "grantee"
    return None


async def replace_for_lot(
    session: AsyncSession,
    bbl: str,
    *,
    legals: list[dict[str, Any]],
    masters: list[dict[str, Any]],
    parties: list[dict[str, Any]],
) -> None:
    await session.execute(text("DELETE FROM acris_legals WHERE bbl = :bbl"), {"bbl": bbl})
    if legals:
        await session.execute(
            text(
                """
                INSERT INTO acris_legals (
                    document_id, bbl, easement, partial_lot, property_type,
                    good_through_date, fetched_at
                )
                VALUES (
                    :document_id, :bbl, :easement, :partial_lot, :property_type,
                    :good_through_date, :fetched_at
                )
                ON CONFLICT (document_id, bbl) DO UPDATE SET
                    easement = EXCLUDED.easement,
                    partial_lot = EXCLUDED.partial_lot,
                    property_type = EXCLUDED.property_type,
                    good_through_date = EXCLUDED.good_through_date,
                    fetched_at = EXCLUDED.fetched_at
                """
            ),
            [{k: v for k, v in r.items() if k != "kind"} for r in legals],
        )
    if masters:
        await session.execute(
            text(
                """
                INSERT INTO acris_master (
                    document_id, doc_type, document_date, document_amt, percent_trans,
                    recorded_datetime, good_through_date, fetched_at
                )
                VALUES (
                    :document_id, :doc_type, :document_date, :document_amt, :percent_trans,
                    :recorded_datetime, :good_through_date, :fetched_at
                )
                ON CONFLICT (document_id) DO UPDATE SET
                    doc_type = EXCLUDED.doc_type,
                    document_date = EXCLUDED.document_date,
                    document_amt = EXCLUDED.document_amt,
                    percent_trans = EXCLUDED.percent_trans,
                    recorded_datetime = EXCLUDED.recorded_datetime,
                    good_through_date = EXCLUDED.good_through_date,
                    fetched_at = EXCLUDED.fetched_at
                """
            ),
            [{k: v for k, v in r.items() if k != "kind"} for r in masters],
        )
    # Parties are replaced only for documents refetched in this call (their master rows came
    # back with them). A lot's legals alone never touch parties: another lot sharing the
    # document must not lose its grantors and grantees.
    documents = sorted({r["document_id"] for r in masters})
    if documents:
        await session.execute(
            text("DELETE FROM acris_parties WHERE document_id = ANY(CAST(:ids AS text[]))"),
            {"ids": documents},
        )
    if parties:
        await session.execute(
            text(
                """
                INSERT INTO acris_parties (
                    document_id, row_hash, party_type, name, address_1, address_2, city,
                    state, zip, country, fetched_at
                )
                VALUES (
                    :document_id, :row_hash, :party_type, :name, :address_1, :address_2,
                    :city, :state, :zip, :country, :fetched_at
                )
                ON CONFLICT (document_id, row_hash) DO NOTHING
                """
            ),
            [{k: v for k, v in r.items() if k != "kind"} for r in parties],
        )


class AcrisRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def codes_loaded(self) -> bool:
        """Without control codes no role can be resolved, so ACRIS is unavailable."""
        result = await self._session.execute(text("SELECT EXISTS (SELECT 1 FROM acris_codes)"))
        return bool(result.scalar_one())

    async def sales(self, bbl: str) -> list[Sale]:
        """The lot's conveyances (see module docstring), newest first, roles resolved."""
        result = await self._session.execute(
            text(
                """
                WITH docs AS (
                    SELECT m.document_id, m.doc_type, m.document_date, m.document_amt,
                           m.percent_trans, m.recorded_datetime,
                           c.class_code_description, c.party1_type, c.party2_type,
                           c.party3_type, l.entire_lot
                    FROM acris_master m
                    JOIN (
                        SELECT document_id, bool_or(partial_lot = 'E') AS entire_lot
                        FROM acris_legals WHERE bbl = :bbl GROUP BY document_id
                    ) l USING (document_id)
                    JOIN acris_codes c ON c.doc_type = m.doc_type
                )
                SELECT * FROM docs d
                WHERE d.class_code_description = :conveyance
                   OR (
                       d.doc_type = ANY(CAST(:tax_returns AS text[]))
                       AND d.document_amt > 0
                       AND d.entire_lot
                       AND NOT EXISTS (
                           SELECT 1 FROM docs x
                           WHERE x.class_code_description = :conveyance
                             AND x.recorded_datetime::date = d.recorded_datetime::date
                       )
                   )
                ORDER BY COALESCE(d.document_date, d.recorded_datetime::date) DESC NULLS LAST,
                         d.document_id
                """
            ),
            {
                "bbl": bbl,
                "conveyance": CONVEYANCE_CLASS,
                "tax_returns": list(TRANSFER_TAX_RETURNS),
            },
        )
        docs = result.mappings().all()
        if not docs:
            return []
        parties = await self._session.execute(
            text(
                """
                SELECT document_id, party_type, name FROM acris_parties
                WHERE document_id = ANY(CAST(:ids AS text[]))
                ORDER BY document_id, party_type, name
                """
            ),
            {"ids": [d["document_id"] for d in docs]},
        )
        by_document: dict[str, list[tuple[int, str]]] = defaultdict(list)
        for p in parties:
            by_document[p.document_id].append((p.party_type, p.name))

        sales: list[Sale] = []
        for d in docs:
            labels = (d["party1_type"], d["party2_type"], d["party3_type"])
            grantors: list[Party] = []
            grantees: list[Party] = []
            for party_type, name in by_document[d["document_id"]]:
                role = party_role(party_type, labels)
                if role == "grantor":
                    grantors.append(Party(name=name))
                elif role == "grantee":
                    grantees.append(Party(name=name))
            sales.append(
                Sale(
                    document_id=d["document_id"],
                    doc_type=d["doc_type"],
                    class_code_description=d["class_code_description"],
                    document_date=d["document_date"],
                    amount=d["document_amt"],
                    percent_trans=d["percent_trans"],
                    grantors=grantors,
                    grantees=grantees,
                )
            )
        return sales
