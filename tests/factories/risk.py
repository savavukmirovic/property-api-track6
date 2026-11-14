"""Typed violation builders for risk-score tests. IDs are deterministic: ``<SOURCE>-<n>``."""

from datetime import date
from decimal import Decimal
from typing import Literal

from app.canary import CANARY_BIN
from app.schemas.property import (
    DobViolation,
    EcbViolation,
    HpdViolation,
    Violations,
    ViolationStatus,
)

HpdClass = Literal["A", "B", "C", "I"]

# Age relative to TODAY: 100 days, 2 years and 5 years before it.
TODAY = date(2026, 11, 14)
RECENT = date(2026, 8, 6)
MID = date(2024, 11, 14)
OLD = date(2021, 11, 14)


def make_hpd(
    violation_class: HpdClass | None = "B",
    *,
    n: int = 1,
    issued_date: date | None = RECENT,
    status: ViolationStatus | None = ViolationStatus.OPEN,
    first_id: int = 1,
) -> list[HpdViolation]:
    return [
        HpdViolation(
            violation_id=f"HPD-{first_id + i}",
            bin=CANARY_BIN,
            issued_date=issued_date,
            status=status,
            description=None,
            violation_class=violation_class,
        )
        for i in range(n)
    ]


def make_dob(
    *,
    n: int = 1,
    issued_date: date | None = RECENT,
    status: ViolationStatus | None = ViolationStatus.OPEN,
    first_id: int = 1,
) -> list[DobViolation]:
    return [
        DobViolation(
            violation_id=f"DOB-{first_id + i}",
            bin=CANARY_BIN,
            issued_date=issued_date,
            status=status,
            description=None,
            violation_type=None,
        )
        for i in range(n)
    ]


def make_ecb(
    *,
    n: int = 1,
    issued_date: date | None = RECENT,
    status: ViolationStatus | None = ViolationStatus.OPEN,
    balance_due: Decimal | None = Decimal("0.00"),
    first_id: int = 1,
) -> list[EcbViolation]:
    return [
        EcbViolation(
            violation_id=f"ECB-{first_id + i}",
            bin=CANARY_BIN,
            issued_date=issued_date,
            status=status,
            description=None,
            penalty_imposed=None,
            balance_due=balance_due,
        )
        for i in range(n)
    ]


def make_violations(
    *,
    dob: list[DobViolation] | None = None,
    ecb: list[EcbViolation] | None = None,
    hpd: list[HpdViolation] | None = None,
) -> Violations:
    """Sections default to ``[]`` (source answered with nothing), never ``None``.

    Build a failed source with ``Violations(dob=None, ...)`` or ``.model_copy``.
    """
    return Violations(dob=dob or [], ecb=ecb or [], hpd=hpd or [])
