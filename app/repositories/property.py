"""Stub property repository.

Step 1 of track1-plan.md: the data below is hardcoded and illustrative, not captured from
the sources. Step 7 replaces this with queries against Postgres.
"""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.canary import CANARY_ADDRESS, CANARY_BBL, CANARY_BIN
from app.schemas.property import Dataset, PropertyProfile


def _canary_data() -> dict[str, Any]:
    return {
        "bbl": CANARY_BBL,
        "bin_list": [CANARY_BIN],
        "address": CANARY_ADDRESS,
        "borough": "manhattan",
        "zoning": {"district": "R10A", "overlay": "C1-5", "far_built": 8.92, "far_max": 10.0},
        "ownership": {
            "source": "acris_parties",
            "name": "NEW IG 79TH LLC",
            "as_of": "2024-04-10",
        },
        "sales": [
            {
                "document_id": "2024041500123001",
                "doc_type": "DEED",
                "class_code_description": "DEEDS AND OTHER CONVEYANCES",
                "document_date": "2024-04-10",
                "amount": "18500000.00",
                "percent_trans": 100,
                "grantors": [{"name": "OLD OWNER LLC"}],
                "grantees": [{"name": "NEW IG 79TH LLC"}],
            }
        ],
        "permits": [
            {
                "source": "dob_now",
                "permit_id": "M00123456-I1",
                "bin": CANARY_BIN,
                "work_type": "ALTERATION",
                "status": "ISSUED",
                "issued_date": "2025-09-02",
                "description": "Interior renovation",
            }
        ],
        "violations": {
            "dob": [
                {
                    "violation_id": "V091524LL1100001",
                    "bin": CANARY_BIN,
                    "issued_date": "2024-09-15",
                    "status": "open",
                    "description": "Failure to file facade inspection report",
                    "violation_type": "LL11/98-FACADE",
                }
            ],
            "ecb": [
                {
                    "violation_id": "35512345X",
                    "bin": CANARY_BIN,
                    "issued_date": "2023-06-01",
                    "status": "closed",
                    "description": "Work without a permit",
                    "penalty_imposed": "2500.00",
                    "balance_due": "0.00",
                }
            ],
            "hpd": [
                {
                    "violation_id": "15012345",
                    "bin": CANARY_BIN,
                    "issued_date": "2025-01-20",
                    "status": "open",
                    "description": "Repair broken window",
                    "violation_class": "B",
                }
            ],
        },
        "risk": {
            "score": 42,
            "band": "medium",
            "drivers": [
                {
                    "label": "1 open HPD class B violation",
                    "evidence": "HPD violation 15012345",
                    "source": "hpd_violations",
                    "contribution": 15,
                }
            ],
        },
        "sources": [
            {"dataset": "pluto", "as_of": "2026-08-01", "status": "ok"},
            {"dataset": "acris_master", "as_of": "2026-10-09", "status": "ok"},
            {"dataset": "dob_permits_now", "as_of": "2026-11-03", "status": "ok"},
            {"dataset": "dob_violations", "as_of": "2026-11-04", "status": "ok"},
            {"dataset": "ecb_violations", "as_of": "2026-11-04", "status": "ok"},
            {"dataset": "hpd_violations", "as_of": "2026-11-05", "status": "ok"},
        ],
    }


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

    async def get_profile(self, bbl: str) -> PropertyProfile | None:
        if bbl != CANARY_BBL:
            return None
        return PropertyProfile.model_validate(_canary_data())
