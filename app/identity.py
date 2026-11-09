"""BBL normalisation. All BBL formatting goes through here."""

from typing import Literal, overload

PaddingStyle = Literal["bbl", "unpadded", "bis5"]


def _borough_digit(borough: str | int) -> str:
    if isinstance(borough, int):
        if borough < 1 or borough > 5:
            msg = f"borough digit must be 1-5, got {borough}"
            raise ValueError(msg)
        return str(borough)
    b = borough.strip().upper()
    if b.isdigit() and len(b) == 1:
        if b == "0" or int(b) > 5:
            msg = f"borough digit must be 1-5, got {borough!r}"
            raise ValueError(msg)
        return b
    by_name = {
        "MANHATTAN": "1",
        "MN": "1",
        "BRONX": "2",
        "BX": "2",
        "BROOKLYN": "3",
        "BK": "3",
        "QUEENS": "4",
        "QN": "4",
        "STATEN ISLAND": "5",
        "SI": "5",
    }
    if b in by_name:
        return by_name[b]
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
        if not digits.isdigit():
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
    if condono is not None and condono.strip():
        return True
    lot = int(bbl[6:])
    return 7501 <= lot <= 7599


def is_placeholder_bin(bin_value: str) -> bool:
    if len(bin_value) != 7 or not bin_value.isdigit():
        return False
    return bin_value.endswith("000000") and bin_value[0] in "12345"
