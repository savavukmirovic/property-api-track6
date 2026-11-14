from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.parsing import parse_decimal, parse_source_date, parse_text, parse_utc

TODAY = date(2026, 11, 10)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("19910410", date(1991, 4, 10)),  # DOB BIS / ECB issue_date
        ("04/10/2024", date(2024, 4, 10)),  # BIS permits
        ("4/1/2024", date(2024, 4, 1)),
        ("2024-04-10", date(2024, 4, 10)),
        ("2024-04-10T00:00:00.000", date(2024, 4, 10)),  # Socrata floating timestamp
        (" 2024-04-10 ", date(2024, 4, 10)),
        ("1900-01-01", date(1900, 1, 1)),
        ("2027-11-10", date(2027, 11, 10)),  # today + 365 days
    ],
)
def test_parse_source_date_formats(raw: str, expected: date) -> None:
    assert parse_source_date(raw, today=TODAY) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "18991231",  # before 1900
        "1899-12-31",
        "2027-11-11",  # more than a year ahead
        "29990101",  # typo year
        "20240231",  # no such day
        "13/01/2024",
        "0",
        "",
        "N/A",
        None,
        20240410,  # a number is not a date string
    ],
)
def test_parse_source_date_rejects_out_of_range_and_junk(raw: object) -> None:
    assert parse_source_date(raw, today=TODAY) is None


def test_parse_utc_is_timezone_aware() -> None:
    assert parse_utc("2024-04-10T12:30:00", today=TODAY) == datetime(
        2024, 4, 10, 12, 30, tzinfo=UTC
    )
    assert parse_utc("2024-04-10T12:30:00-04:00", today=TODAY) == datetime(
        2024, 4, 10, 16, 30, tzinfo=UTC
    )


@pytest.mark.parametrize(
    "raw",
    [
        "1850-01-01T00:00:00",
        "2999-01-01T00:00:00",
        "0001-01-01T00:00:00+01:00",  # astimezone overflows
        "9999-12-31T23:30:00-01:00",
        "nope",
        None,
    ],
)
def test_parse_utc_rejects_out_of_range_and_junk(raw: object) -> None:
    assert parse_utc(raw, today=TODAY) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("150", Decimal("150")),
        ("2500.00", Decimal("2500.00")),
        ("2,500.50", Decimal("2500.50")),
        ("$25", Decimal("25")),
        ("0", Decimal("0")),
        (18500000, Decimal("18500000")),
    ],
)
def test_parse_decimal(raw: object, expected: Decimal) -> None:
    value = parse_decimal(raw)
    assert value == expected
    assert isinstance(value, Decimal)


def test_parse_decimal_rounds_to_cents_like_the_column() -> None:
    assert parse_decimal("2500.005") == Decimal("2500.01")
    assert parse_decimal("999999999999.99") == Decimal("999999999999.99")


@pytest.mark.parametrize(
    "raw",
    ["", "abc", "NaN", "Infinity", "1e12", "999999999999.995", "1e30", 1.5, True, None],
)
def test_parse_decimal_rejects_floats_junk_and_overflow(raw: object) -> None:
    assert parse_decimal(raw) is None


def test_parse_text() -> None:
    assert parse_text("  ALTERATION ") == "ALTERATION"
    assert parse_text("   ") is None
    assert parse_text(5) is None
