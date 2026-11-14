"""Risk score for a property profile: a first heuristic over open violations.

Pure module: no SQL, no I/O. ``compute_risk`` takes the violation sections exactly as the
profile serves them (``None`` = source failed, ``[]`` = source answered with nothing) and the
date to age them against.

Scoring (only violations whose status is ``open`` score; a ``None`` status never does):

- Points per violation depend on the group and the age of ``issued_date``. The age buckets are
  within 1 year (365 days or fewer, including future-dated rows), within 3 years (1095 days
  or fewer) and older or undated.
- Unpaid ECB penalties (the sum of ``balance_due`` over every ECB row, open or closed) add a
  flat 5 points when above 0 and 10 points, not 15, when 10,000 or more.
- ``score = min(100, sum of contributions)``. Bands: 0-24 low, 25-59 medium, 60-100 high.
- When any of the three sources is unavailable the band is ``unknown`` with score 0, and the
  drivers name the unavailable sources with contribution 0.
"""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from enum import IntEnum

from app.schemas.property import (
    Dataset,
    EcbViolation,
    Risk,
    RiskBand,
    RiskDriver,
    ViolationBase,
    Violations,
    ViolationStatus,
)

MAX_SCORE = 100
MEDIUM_FROM = 25
HIGH_FROM = 60

RECENT_DAYS = 365
MID_DAYS = 3 * 365

UNPAID_ECB_FLOOR = Decimal(0)
UNPAID_ECB_HIGH = Decimal(10_000)
UNPAID_ECB_POINTS = 5
UNPAID_ECB_HIGH_POINTS = 10

MAX_EVIDENCE_IDS = 5


class _Age(IntEnum):
    RECENT = 0
    MID = 1
    OLD = 2


# Points per violation: (within 1 year, within 3 years, older or undated).
_Weights = tuple[int, int, int]

_HPD_WEIGHTS: dict[str | None, _Weights] = {
    "C": (10, 6, 3),
    "B": (5, 3, 2),
    "A": (2, 1, 1),
    "I": (1, 1, 1),
    None: (1, 1, 1),
}
_HPD_CLASS_ORDER: tuple[str | None, ...] = ("C", "B", "A", "I", None)
_DOB_WEIGHTS: _Weights = (4, 2, 1)
_ECB_WEIGHTS: _Weights = (4, 2, 1)


def _age(issued: date | None, today: date) -> _Age:
    if issued is None:
        return _Age.OLD
    days = (today - issued).days
    if days <= RECENT_DAYS:
        return _Age.RECENT
    if days <= MID_DAYS:
        return _Age.MID
    return _Age.OLD


def _band(score: int) -> RiskBand:
    if score >= HIGH_FROM:
        return RiskBand.HIGH
    if score >= MEDIUM_FROM:
        return RiskBand.MEDIUM
    return RiskBand.LOW


def _violations(count: int) -> str:
    return "violation" if count == 1 else "violations"


def _id_list(items: Sequence[ViolationBase]) -> str:
    """Up to five IDs, newest first (undated last), then ``(+N more)``."""
    dated = sorted(
        (v for v in items if v.issued_date is not None),
        key=lambda v: v.issued_date or date.min,
        reverse=True,
    )
    ordered = dated + [v for v in items if v.issued_date is None]
    shown = [v.violation_id for v in ordered[:MAX_EVIDENCE_IDS]]
    text = ", ".join(shown)
    extra = len(ordered) - len(shown)
    return f"{text} (+{extra} more)" if extra > 0 else text


def _age_counts(items: Sequence[ViolationBase], today: date) -> list[int]:
    counts = [0, 0, 0]
    for item in items:
        counts[_age(item.issued_date, today)] += 1
    return counts


def _scored_driver(
    noun: str,
    source: Dataset,
    items: Sequence[ViolationBase],
    weights: _Weights,
    today: date,
) -> RiskDriver | None:
    """One driver for a non-empty group of open violations, or None for an empty group."""
    if not items:
        return None
    counts = _age_counts(items, today)
    points = sum(count * weight for count, weight in zip(counts, weights, strict=True))
    evidence = (
        f"{counts[_Age.RECENT]} within 1 year, {counts[_Age.MID]} within 3 years, "
        f"{counts[_Age.OLD]} older or undated; IDs: {_id_list(items)}"
    )
    return RiskDriver(
        label=f"{len(items)} open {noun} {_violations(len(items))}",
        evidence=evidence,
        source=source,
        contribution=points,
    )


def _open[T: ViolationBase](items: Sequence[T]) -> list[T]:
    return [item for item in items if item.status is ViolationStatus.OPEN]


def _hpd_noun(violation_class: str | None) -> str:
    if violation_class is None:
        return "HPD unclassified"
    return f"HPD class {violation_class}"


def _unpaid_ecb_driver(ecb: Sequence[EcbViolation]) -> RiskDriver | None:
    owing = [v for v in ecb if v.balance_due is not None and v.balance_due > UNPAID_ECB_FLOOR]
    total = sum((v.balance_due for v in ecb if v.balance_due is not None), Decimal(0))
    if total <= UNPAID_ECB_FLOOR:
        return None
    points = UNPAID_ECB_HIGH_POINTS if total >= UNPAID_ECB_HIGH else UNPAID_ECB_POINTS
    return RiskDriver(
        label=f"Unpaid ECB penalties of ${total:,.2f}",
        evidence=(
            f"{len(owing)} of {len(ecb)} ECB records carry a balance; IDs: {_id_list(owing)}"
        ),
        source=Dataset.ECB_VIOLATIONS,
        contribution=points,
    )


def _unavailable_risk(violations: Violations) -> Risk:
    drivers: list[RiskDriver] = []
    for label, section, source in (
        ("DOB", violations.dob, Dataset.DOB_VIOLATIONS),
        ("ECB", violations.ecb, Dataset.ECB_VIOLATIONS),
        ("HPD", violations.hpd, Dataset.HPD_VIOLATIONS),
    ):
        if section is None:
            drivers.append(
                RiskDriver(
                    label=f"{label} violations unavailable",
                    evidence=f"{source.value} source unavailable; risk cannot be scored",
                    source=source,
                    contribution=0,
                )
            )
    return Risk(score=0, band=RiskBand.UNKNOWN, drivers=drivers)


def _clean_driver(label: str, source: Dataset, total: int) -> RiskDriver:
    return RiskDriver(
        label=f"No open {label} violations",
        evidence=f"0 open of {total} records",
        source=source,
        contribution=0,
    )


def compute_risk(violations: Violations, today: date) -> Risk:
    """Score ``violations`` as of ``today``. See the module docstring for the rules."""
    dob, ecb, hpd = violations.dob, violations.ecb, violations.hpd
    if dob is None or ecb is None or hpd is None:
        return _unavailable_risk(violations)

    candidates: list[RiskDriver | None] = [
        _scored_driver(
            _hpd_noun(violation_class),
            Dataset.HPD_VIOLATIONS,
            _open([v for v in hpd if v.violation_class == violation_class]),
            _HPD_WEIGHTS[violation_class],
            today,
        )
        for violation_class in _HPD_CLASS_ORDER
    ]
    candidates.append(
        _scored_driver("DOB", Dataset.DOB_VIOLATIONS, _open(dob), _DOB_WEIGHTS, today)
    )
    candidates.append(
        _scored_driver("ECB", Dataset.ECB_VIOLATIONS, _open(ecb), _ECB_WEIGHTS, today)
    )
    candidates.append(_unpaid_ecb_driver(ecb))

    drivers = [d for d in candidates if d is not None]
    if not drivers:
        return Risk(
            score=0,
            band=RiskBand.LOW,
            drivers=[
                _clean_driver("HPD", Dataset.HPD_VIOLATIONS, len(hpd)),
                _clean_driver("DOB", Dataset.DOB_VIOLATIONS, len(dob)),
                _clean_driver("ECB", Dataset.ECB_VIOLATIONS, len(ecb)),
            ],
        )

    drivers.sort(key=lambda d: d.contribution, reverse=True)
    score = min(MAX_SCORE, sum(d.contribution for d in drivers))
    return Risk(score=score, band=_band(score), drivers=drivers)
