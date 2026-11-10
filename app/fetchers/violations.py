"""DOB (BIS + DOB NOW Safety), ECB and HPD violation mappers and fetchers.

Status vocabularies (live distinct values, 2026-11-10), normalised to open / closed, or
None when the source cannot tell:

- DOB BIS ``violation_category``: "...ACTIVE" → open; "...DISMISSED" / "...Resolved" →
  closed; "V%-DOB VIOLATION" (no state) → None.
- DOB NOW Safety ``violation_status``: Active → open; Dismissed, Disputed Successfully,
  Cured → closed; "...Pending Dismissal" → None (not yet dismissed, not active either).
- ECB ``ecb_violation_status``: ACTIVE → open; RESOLVE → closed; Unknown → None.
- HPD ``violationstatus``: Open → open; Close → closed.

Every row is stored against the lot's BBL, including rows matched only by BIN whose own
block/lot is written differently (ECB has the canary under both lot '00019' and '0019').
"""

import json
from datetime import datetime
from typing import Any

from app.datasets.registry import DOB_SAFETY_VIOLATIONS_KEY
from app.fetchers.socrata_lot import SocrataLotFetcher
from app.identity import normalise_bin
from app.parsing import parse_decimal, parse_source_date, parse_text
from app.repositories import violations as repo
from app.schemas.property import Dataset, ViolationStatus

OPEN = ViolationStatus.OPEN.value
CLOSED = ViolationStatus.CLOSED.value

_DOB_NOW_STATUS = {
    "ACTIVE": OPEN,
    "DISMISSED": CLOSED,
    "DISPUTED SUCCESSFULLY": CLOSED,
    "CURED": CLOSED,
}
_ECB_STATUS = {"ACTIVE": OPEN, "RESOLVE": CLOSED}
_HPD_STATUS = {"OPEN": OPEN, "CLOSE": CLOSED}
HPD_CLASSES = frozenset({"A", "B", "C", "I"})


def _squeeze(raw: object) -> str | None:
    """Text with internal runs of whitespace collapsed.

    DOB BIS ``violation_type`` is a fixed-width field: 'E-ELEVATOR' + 50 spaces + 'ELEVATOR
    REQUIRED'.
    """
    text = parse_text(raw)
    return " ".join(text.split()) if text is not None else None


def _upper(raw: object) -> str | None:
    text = parse_text(raw)
    return " ".join(text.upper().split()) if text is not None else None


def dob_bis_status(category: object) -> str | None:
    text = _upper(category)
    if text is None:
        return None
    if "DISMISSED" in text or "RESOLVED" in text:
        return CLOSED
    if "ACTIVE" in text:
        return OPEN
    return None


def _base(row: dict[str, Any], bbl: str, fetched_at: datetime) -> dict[str, Any]:
    return {
        "bbl": bbl,
        "bin": normalise_bin(row.get("bin")),
        "raw": json.dumps(row, sort_keys=True),
        "fetched_at": fetched_at,
    }


def map_dob_bis(row: dict[str, Any], bbl: str, fetched_at: datetime) -> dict[str, Any] | None:
    violation_id = parse_text(row.get("number"))
    if violation_id is None:
        return None
    return {
        **_base(row, bbl, fetched_at),
        "source": "bis",
        "violation_id": violation_id,
        "issued_date": parse_source_date(row.get("issue_date")),
        "status_raw": parse_text(row.get("violation_category")),
        "status": dob_bis_status(row.get("violation_category")),
        "violation_type": _squeeze(row.get("violation_type")),
        "description": _squeeze(row.get("description")),
    }


def map_dob_now_safety(
    row: dict[str, Any], bbl: str, fetched_at: datetime
) -> dict[str, Any] | None:
    violation_id = parse_text(row.get("violation_number"))
    if violation_id is None:
        return None
    status_raw = parse_text(row.get("violation_status"))
    return {
        **_base(row, bbl, fetched_at),
        "source": "dob_now",
        "violation_id": violation_id,
        "issued_date": parse_source_date(row.get("violation_issue_date")),
        "status_raw": status_raw,
        "status": _DOB_NOW_STATUS.get(_upper(status_raw) or ""),
        "violation_type": _squeeze(row.get("violation_type")),
        "description": _squeeze(row.get("violation_remarks")),
    }


def map_ecb(row: dict[str, Any], bbl: str, fetched_at: datetime) -> dict[str, Any] | None:
    number = parse_text(row.get("ecb_violation_number"))
    if number is None:
        return None
    status_raw = parse_text(row.get("ecb_violation_status"))
    return {
        **_base(row, bbl, fetched_at),
        "ecb_violation_number": number,
        "issued_date": parse_source_date(row.get("issue_date")),
        "status_raw": status_raw,
        "status": _ECB_STATUS.get(_upper(status_raw) or ""),
        "description": _squeeze(row.get("violation_description")),
        # Socrata's column name is misspelled upstream: penality_imposed.
        "penalty_imposed": parse_decimal(row.get("penality_imposed")),
        "balance_due": parse_decimal(row.get("balance_due")),
    }


def map_hpd(row: dict[str, Any], bbl: str, fetched_at: datetime) -> dict[str, Any] | None:
    violation_id = parse_text(row.get("violationid"))
    if violation_id is None:
        return None
    status_raw = parse_text(row.get("violationstatus"))
    violation_class = _upper(row.get("class"))
    return {
        **_base(row, bbl, fetched_at),
        "violationid": violation_id,
        "violation_class": violation_class if violation_class in HPD_CLASSES else None,
        "issued_date": parse_source_date(row.get("novissueddate")),
        "status_raw": status_raw,
        "status": _HPD_STATUS.get(_upper(status_raw) or ""),
        "description": _squeeze(row.get("novdescription")),
    }


DOB_BIS_FETCHER = SocrataLotFetcher(
    Dataset.DOB_VIOLATIONS.value, "violation_id", map_dob_bis, repo.replace_dob_bis
)
DOB_NOW_SAFETY_FETCHER = SocrataLotFetcher(
    DOB_SAFETY_VIOLATIONS_KEY, "violation_id", map_dob_now_safety, repo.replace_dob_now
)
ECB_FETCHER = SocrataLotFetcher(
    Dataset.ECB_VIOLATIONS.value, "ecb_violation_number", map_ecb, repo.replace_ecb
)
HPD_FETCHER = SocrataLotFetcher(
    Dataset.HPD_VIOLATIONS.value, "violationid", map_hpd, repo.replace_hpd
)

VIOLATION_FETCHERS = (DOB_BIS_FETCHER, DOB_NOW_SAFETY_FETCHER, ECB_FETCHER, HPD_FETCHER)
