"""DOB permits: legacy BIS (ipu4-2q9a) and DOB NOW: Build (rbx6-tga4), one table.

Both systems go into ``dob_permits`` with a ``source`` discriminator. BIS stops being the
system of record around 2016-2019; querying it alone makes a busy building look as if all
work stopped then.

Business keys (checked against live canary rows, 2026-11-10):

- BIS: ``permit_si_no``, unique per permit record.
- DOB NOW: ``work_permit`` is NOT unique. A renewal keeps the permit number and gets a new
  ``sequence_number``, and the source also repeats some rows verbatim (the canary has 23 rows,
  19 distinct issuances). The key is (work_permit, sequence_number), stored as
  ``permit_id = "<work_permit>/<sequence_number>"``.

BIS dates are ``MM/DD/YYYY`` strings; DOB NOW dates are floating ISO timestamps. Both go
through ``parse_source_date`` (bounded to [1900, today + 1 year]).
"""

import json
from datetime import datetime
from typing import Any

from app.fetchers.socrata_lot import SocrataLotFetcher
from app.identity import normalise_bin
from app.parsing import parse_source_date, parse_text
from app.repositories import permits as repo
from app.schemas.property import Dataset, PermitSource


def _squeeze(raw: object) -> str | None:
    text = parse_text(raw)
    return " ".join(text.split()) if text is not None else None


def dob_now_permit_id(row: dict[str, Any]) -> str | None:
    work_permit = parse_text(row.get("work_permit"))
    if work_permit is None:
        return None
    sequence = parse_text(row.get("sequence_number"))
    return f"{work_permit}/{sequence}" if sequence is not None else work_permit


def map_bis_permit(row: dict[str, Any], bbl: str, fetched_at: datetime) -> dict[str, Any] | None:
    permit_id = parse_text(row.get("permit_si_no"))
    if permit_id is None:
        return None
    return {
        "source": PermitSource.BIS.value,
        "permit_id": permit_id,
        "bbl": bbl,
        "bin": normalise_bin(row.get("bin__")),
        # work_type is missing on some BIS rows; permit_type (EW, PL, AL, ...) is always set.
        "work_type": _squeeze(row.get("work_type")) or _squeeze(row.get("permit_type")),
        "status": _squeeze(row.get("permit_status")),
        "issued_date": parse_source_date(row.get("issuance_date")),
        # BIS publishes no job description in this dataset.
        "description": None,
        "raw": json.dumps(row, sort_keys=True),
        "fetched_at": fetched_at,
    }


def map_dob_now_permit(
    row: dict[str, Any], bbl: str, fetched_at: datetime
) -> dict[str, Any] | None:
    permit_id = dob_now_permit_id(row)
    if permit_id is None:
        return None
    return {
        "source": PermitSource.DOB_NOW.value,
        "permit_id": permit_id,
        "bbl": bbl,
        "bin": normalise_bin(row.get("bin")),
        "work_type": _squeeze(row.get("work_type")),
        "status": _squeeze(row.get("permit_status")),
        "issued_date": parse_source_date(row.get("issued_date")),
        "description": _squeeze(row.get("job_description")),
        "raw": json.dumps(row, sort_keys=True),
        "fetched_at": fetched_at,
    }


BIS_PERMITS_FETCHER = SocrataLotFetcher(
    Dataset.DOB_PERMITS_BIS.value, "permit_id", map_bis_permit, repo.replace_bis
)
DOB_NOW_PERMITS_FETCHER = SocrataLotFetcher(
    Dataset.DOB_PERMITS_NOW.value, "permit_id", map_dob_now_permit, repo.replace_dob_now
)

PERMIT_FETCHERS = (BIS_PERMITS_FETCHER, DOB_NOW_PERMITS_FETCHER)
