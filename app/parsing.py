"""Parsing for values read from Socrata rows. Never trust a source column's type.

Every mapper reads source values through these helpers. Each one returns None for missing,
malformed or out-of-range input instead of raising, so one bad record never aborts a fetch.
"""

import re
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

EARLIEST_SOURCE_DATE = date(1900, 1, 1)
# numeric(14, 2): at most 12 digits before the decimal point.
_MAX_MONEY = Decimal("1e12")
_CENTS = Decimal("0.01")

_YYYYMMDD = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_MM_DD_YYYY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$")


def latest_source_date(today: date | None = None) -> date:
    """Upper bound for source dates: one year from today (UTC)."""
    today = today or datetime.now(tz=UTC).date()
    return today + timedelta(days=365)


def parse_source_date(raw: object, *, today: date | None = None) -> date | None:
    """A source date bounded to [1900-01-01, today + 1 year], or None.

    Accepts ``YYYYMMDD`` (DOB BIS, ECB), ``MM/DD/YYYY`` (BIS permits) and ISO dates or
    timestamps (``2024-04-10``, ``2024-04-10T00:00:00.000``). The time part is dropped.
    """
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s.isascii():
        return None
    match = _YYYYMMDD.match(s) or _ISO_DATE.match(s)
    if match is not None:
        year, month, day = (int(g) for g in match.groups())
    elif (us := _MM_DD_YYYY.match(s)) is not None:
        month, day, year = (int(g) for g in us.groups())
    else:
        return None
    try:
        value = date(year, month, day)
    except ValueError:
        return None
    if value < EARLIEST_SOURCE_DATE or value > latest_source_date(today):
        return None
    return value


def parse_utc(raw: object, *, today: date | None = None) -> datetime | None:
    """An ISO timestamp as timezone-aware UTC (naive values are taken as UTC), or None.

    Bounded like ``parse_source_date``.
    """
    if not isinstance(raw, str) or not raw.strip().isascii():
        return None
    try:
        value = datetime.fromisoformat(raw.strip())
        # astimezone overflows at the ends of the calendar ('0001-01-01T00:00:00+01:00').
        value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    except (ValueError, OverflowError):
        return None
    if not EARLIEST_SOURCE_DATE <= value.date() <= latest_source_date(today):
        return None
    return value


def parse_decimal(raw: object) -> Decimal | None:
    """Money as Decimal (never float), or None. Accepts ``'2500'``, ``'2,500.00'``, ``'$25'``.

    Values that cannot fit ``numeric(14, 2)`` and non-finite values return None.
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        value = Decimal(raw)
    elif isinstance(raw, str):
        s = raw.strip().replace(",", "").removeprefix("$")
        if not s or not s.isascii():
            return None
        try:
            value = Decimal(s)
        except InvalidOperation:
            return None
    else:
        return None
    if not value.is_finite() or abs(value) >= _MAX_MONEY:
        return None
    # Round as numeric(14, 2) will, then bound again: 999999999999.995 rounds up to 1e12.
    value = value.quantize(_CENTS, rounding=ROUND_HALF_UP)  # Postgres rounds half away from 0
    if abs(value) >= _MAX_MONEY:
        return None
    return value


def parse_text(raw: object) -> str | None:
    """A stripped non-empty string, or None."""
    if not isinstance(raw, str):
        return None
    stripped = raw.strip()
    return stripped or None
