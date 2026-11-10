"""BBL and BIN normalisation. All BBL formatting goes through here.

Padding style per dataset (the ``padding`` field in ``app/datasets/registry.py``):

=====================  ==========  ===========  ======================================
Dataset                Socrata id  Style        Evidence (canary 1015590019, 2026-11-10)
=====================  ==========  ===========  ======================================
PLUTO                  64uk-42ks   decimal str  ``bbl`` is ``'1015590019.00000000'``;
                                                read with ``normalise_bbl_string``
Building Footprints    5zhs-2jue   bbl          ``base_bbl``/``mappluto_bbl`` 10 digits
DOB BIS violations     3h2n-5cm9   bis5         text columns: bis5 → 95 rows, unpadded → 0
DOB NOW Safety viol.   855j-jady   unpadded     number columns (either style matches);
                                                rows serialise as ``'1559'``/``'19'``
ECB violations         6bgk-3dad   bis5         text columns: bis5 → 13 rows, unpadded → 0
HPD violations         wvxf-dwi5   unpadded     number columns (either style matches);
                                                rows serialise as ``'1559'``/``'19'``
DOB BIS permits        ipu4-2q9a   bis5         text columns: bis5 → 94 rows, unpadded → 0
DOB NOW permits        rbx6-tga4   unpadded     text columns: unpadded → 23 rows, bis5 → 0
ACRIS Legals           8h5j-fqxa   unpadded     number columns (either style matches);
                                                rows serialise as ``'1559'``/``'19'``
=====================  ==========  ===========  ======================================

Sources: recorded rows in ``tests/fixtures/socrata/``, paired live ``count(*)`` queries
(right style vs swapped style), and each view's column types from
``/api/views/<id>.json``. Padding only changes the result where the columns are text;
on number columns Socrata casts the literal, so a swapped style still matches.
"""

from typing import Literal, overload

PaddingStyle = Literal["bbl", "unpadded", "bis5"]

PLACEHOLDER_BLOCK_OR_LOT = 99999
# Condo billing lots. Live PLUTO (2026-11-10): 11,050 lots in 7501-7599 (11,046 with
# condono), none in 7600-7999, and 203 in 8000-9999 with no condono (vacant, utility and
# air-rights lots such as 30 Hudson Yards, lot 8001). So "7501+" means 7501-7599.
CONDO_BILLING_LOTS = range(7501, 7600)

_BOROUGH_BY_NAME = {
    "MANHATTAN": "1",
    "MN": "1",
    "NEW YORK": "1",
    "BRONX": "2",
    "BX": "2",
    "BROOKLYN": "3",
    "BK": "3",
    "KINGS": "3",
    "QUEENS": "4",
    "QN": "4",
    "STATEN ISLAND": "5",
    "STATEN IS": "5",
    "SI": "5",
    "RICHMOND": "5",
}


def _borough_digit(borough: str | int) -> str:
    if isinstance(borough, bool):
        msg = f"borough must be a digit or a name, got {borough!r}"
        raise ValueError(msg)
    if isinstance(borough, int):
        if borough < 1 or borough > 5:
            msg = f"borough digit must be 1-5, got {borough}"
            raise ValueError(msg)
        return str(borough)
    b = " ".join(borough.strip().upper().split())
    if b.isascii() and b.isdigit():
        n = int(b)
        if n < 1 or n > 5:
            msg = f"borough digit must be 1-5, got {borough!r}"
            raise ValueError(msg)
        return str(n)
    if b in _BOROUGH_BY_NAME:
        return _BOROUGH_BY_NAME[b]
    msg = f"unknown borough: {borough!r}"
    raise ValueError(msg)


def normalise_bbl_component(value: str | int, width: int, *, pad: bool) -> str:
    if isinstance(value, int):
        if value < 0:
            msg = f"negative component: {value}"
            raise ValueError(msg)
        digits = str(value)
    else:
        digits = value.strip()
        if not (digits.isascii() and digits.isdigit()):
            msg = f"expected digits only in {value!r}"
            raise ValueError(msg)
    n = int(digits)
    if len(str(n)) > width:
        msg = f"{value!r} does not fit in {width} digit(s)"
        raise ValueError(msg)
    if pad:
        return str(n).zfill(width)
    return str(n)


def normalise_bbl_string(raw: str) -> str:
    """Single-field BBL from PLUTO etc.: ``1015590019.00000000`` → ``1015590019``."""
    s = raw.strip()
    if "." in s:
        left, right = s.split(".", 1)
        if not left.isdigit() or not right.isdigit():
            msg = f"invalid bbl: {raw!r}"
            raise ValueError(msg)
        s = left
    elif not s.isdigit():
        msg = f"invalid bbl: {raw!r}"
        raise ValueError(msg)
    if len(s) != 10:
        msg = f"invalid bbl length: {raw!r}"
        raise ValueError(msg)
    if s[0] not in "12345":
        msg = f"borough digit must be 1-5 in bbl: {raw!r}"
        raise ValueError(msg)
    return s


@overload
def normalise_bbl(
    borough: str | int,
    block: str | int,
    lot: str | int,
    style: Literal["bbl"] = ...,
) -> str: ...


@overload
def normalise_bbl(
    borough: str | int,
    block: str | int,
    lot: str | int,
    style: Literal["unpadded", "bis5"],
) -> tuple[str, str]: ...


def normalise_bbl(
    borough: str | int,
    block: str | int,
    lot: str | int,
    style: PaddingStyle = "bbl",
) -> str | tuple[str, str]:
    """Format borough/block/lot for queries. See track1-plan Step 3 style table."""
    boro = _borough_digit(borough)
    if style == "unpadded":
        return (
            normalise_bbl_component(block, 5, pad=False),
            normalise_bbl_component(lot, 4, pad=False),
        )
    if style == "bis5":
        return (
            normalise_bbl_component(block, 5, pad=True),
            normalise_bbl_component(lot, 5, pad=True),
        )
    if style == "bbl":
        block_s = normalise_bbl_component(block, 5, pad=True)
        lot_s = normalise_bbl_component(lot, 4, pad=True)
        return f"{boro}{block_s}{lot_s}"
    msg = f"unknown style: {style!r}"
    raise ValueError(msg)


def parse_bbl(bbl: str) -> tuple[str, str, str]:
    digits = normalise_bbl_string(bbl)
    return digits[0], digits[1:6], digits[6:10]


def is_condo_billing_lot(bbl: str, *, condono: str | None = None) -> bool:
    """Billing lots are 7501-7599 (see CONDO_BILLING_LOTS); unit lots 1001-6999 are not.

    PLUTO only carries billing lots, so a non-empty PLUTO ``condono`` also marks one.
    """
    if condono is not None and condono.strip():
        return True
    return int(bbl[6:]) in CONDO_BILLING_LOTS


def _component_or_none(value: str | int | None) -> int | None:
    try:
        if value is None or isinstance(value, bool):
            return None
        return int(normalise_bbl_component(value, 5, pad=False))
    except ValueError:
        return None


def is_test_lot(block: str | int | None, lot: str | int | None) -> bool:
    """Test or junk records: block or lot 99999, both zero, or either one unparsable.

    Never raises, so callers can filter Socrata rows read with ``.get()``.
    """
    block_n = _component_or_none(block)
    lot_n = _component_or_none(lot)
    if PLACEHOLDER_BLOCK_OR_LOT in (block_n, lot_n):
        return True
    if block_n is None or lot_n is None:
        return True
    return block_n == 0 and lot_n == 0


def is_placeholder_bin(bin_value: str) -> bool:
    if len(bin_value) != 7 or not bin_value.isdigit():
        return False
    return bin_value.endswith("000000") and bin_value[0] in "12345"


def normalise_bin(raw: str | int | None) -> str | None:
    """A real 7-digit BIN, or None for missing, malformed and placeholder values.

    Accepts the decimal-string form some datasets use (``'1050350.0'``).
    """
    if raw is None or isinstance(raw, bool):
        return None
    s = str(raw).strip()
    if "." in s:
        left, right = s.split(".", 1)
        if right.strip("0"):
            return None
        s = left
    if len(s) != 7 or not (s.isascii() and s.isdigit()) or s[0] not in "12345":
        return None
    if is_placeholder_bin(s):
        return None
    return s
