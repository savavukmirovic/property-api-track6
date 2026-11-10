from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.canary import CANARY_BBL, CANARY_BIN
from app.fetchers.violations import (
    dob_bis_status,
    map_dob_bis,
    map_dob_now_safety,
    map_ecb,
    map_hpd,
)
from tests.factories.canary_socrata import canary_rows

NOW = datetime(2026, 11, 10, tzinfo=UTC)


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        ("V-DOB VIOLATION - ACTIVE", "open"),
        ("VW-VIOLATION WORK WITHOUT PERMIT - ACTIVE", "open"),
        ("VP-VIOLATION UNSERVED ECB-ACTIVE", "open"),
        ("V*-DOB VIOLATION - Resolved", "closed"),
        ("V*-DOB VIOLATION - DISMISSED", "closed"),
        ("VPW*-VIOLATION UNSERVED ECB-WORK WITHOUT PERMIT-DISMISSED", "closed"),
        ("V%-DOB VIOLATION", None),
        (None, None),
    ],
)
def test_dob_bis_status_vocabulary(category: str | None, expected: str | None) -> None:
    assert dob_bis_status(category) == expected


def test_every_recorded_canary_row_maps() -> None:
    """No recorded canary row is dropped by a mapper (each has its business key)."""
    for socrata_id, mapper in [
        ("3h2n-5cm9", map_dob_bis),
        ("855j-jady", map_dob_now_safety),
        ("6bgk-3dad", map_ecb),
        ("wvxf-dwi5", map_hpd),
    ]:
        rows = canary_rows(socrata_id)
        mapped = [mapper(r, CANARY_BBL, NOW) for r in rows]
        assert all(m is not None for m in mapped), socrata_id
        assert all(m["bbl"] == CANARY_BBL and m["bin"] == CANARY_BIN for m in mapped if m)


def test_dob_bis_row() -> None:
    row = next(r for r in canary_rows("3h2n-5cm9") if r["number"] == "V*102490E1300C1")
    mapped = map_dob_bis(row, CANARY_BBL, NOW)
    assert mapped is not None
    assert mapped["source"] == "bis"
    assert mapped["issued_date"] == date(1990, 10, 24)  # YYYYMMDD string
    assert mapped["status"] == "closed"
    assert mapped["violation_type"] == "E-ELEVATOR ELEVATORREQUIRED"


def test_dob_now_safety_row() -> None:
    row = canary_rows("855j-jady")[0]
    mapped = map_dob_now_safety(row, CANARY_BBL, NOW)
    assert mapped is not None
    assert mapped["source"] == "dob_now"
    assert mapped["violation_id"] == row["violation_number"]
    assert mapped["status"] == "closed"  # Dismissed
    assert isinstance(mapped["issued_date"], date)


@pytest.mark.parametrize(
    ("status", "expected"),
    [("Active", "open"), ("Cured", "closed"), ("Paid  - Pending Dismissal", None), (None, None)],
)
def test_dob_now_safety_status(status: str | None, expected: str | None) -> None:
    row = {**canary_rows("855j-jady")[0], "violation_status": status}
    mapped = map_dob_now_safety(row, CANARY_BBL, NOW)
    assert mapped is not None
    assert mapped["status"] == expected


def test_ecb_money_is_decimal_and_reads_the_misspelled_column() -> None:
    row = next(r for r in canary_rows("6bgk-3dad") if r.get("balance_due") == "800")
    mapped = map_ecb(row, CANARY_BBL, NOW)
    assert mapped is not None
    assert mapped["balance_due"] == Decimal("800.00")
    assert isinstance(mapped["penalty_imposed"], Decimal)
    assert mapped["status"] == "closed"  # RESOLVE


def test_ecb_active_is_open() -> None:
    row = {**canary_rows("6bgk-3dad")[0], "ecb_violation_status": "ACTIVE"}
    mapped = map_ecb(row, CANARY_BBL, NOW)
    assert mapped is not None
    assert mapped["status"] == "open"


def test_hpd_row() -> None:
    row = next(r for r in canary_rows("wvxf-dwi5") if r["class"] == "C")
    mapped = map_hpd(row, CANARY_BBL, NOW)
    assert mapped is not None
    assert mapped["violation_class"] == "C"
    assert mapped["status"] == "closed"  # Close
    assert isinstance(mapped["issued_date"], date)


@pytest.mark.parametrize("violation_class", ["X", "", None])
def test_hpd_unknown_class_is_null(violation_class: str | None) -> None:
    row = {**canary_rows("wvxf-dwi5")[0], "class": violation_class}
    mapped = map_hpd(row, CANARY_BBL, NOW)
    assert mapped is not None
    assert mapped["violation_class"] is None


def test_rows_without_a_business_key_are_skipped() -> None:
    assert map_dob_bis({"issue_date": "20200101"}, CANARY_BBL, NOW) is None
    assert map_dob_now_safety({}, CANARY_BBL, NOW) is None
    assert map_ecb({"ecb_violation_number": "  "}, CANARY_BBL, NOW) is None
    assert map_hpd({"class": "C"}, CANARY_BBL, NOW) is None


def test_placeholder_bin_and_bad_dates_become_null() -> None:
    row = {**canary_rows("wvxf-dwi5")[0], "bin": "1000000", "novissueddate": "1850-01-01"}
    mapped = map_hpd(row, CANARY_BBL, NOW)
    assert mapped is not None
    assert (mapped["bin"], mapped["issued_date"]) == (None, None)
