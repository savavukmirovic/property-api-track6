from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.schemas.property import Dataset, Risk, RiskBand, RiskDriver, Violations, ViolationStatus
from app.services.risk import compute_risk
from tests.factories.risk import (
    MID,
    OLD,
    RECENT,
    TODAY,
    HpdClass,
    make_dob,
    make_ecb,
    make_hpd,
    make_violations,
)


def _score(violations: Violations) -> int:
    return compute_risk(violations, TODAY).score


def _driver(risk: Risk, source: Dataset, label_contains: str) -> RiskDriver:
    matches = [d for d in risk.drivers if d.source is source and label_contains in d.label]
    assert len(matches) == 1, [d.label for d in risk.drivers]
    return matches[0]


# --- weights ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("violation_class", "recent", "mid", "old"),
    [
        ("C", 10, 6, 3),
        ("B", 5, 3, 2),
        ("A", 2, 1, 1),
        ("I", 1, 1, 1),
        (None, 1, 1, 1),
    ],
)
def test_hpd_points_depend_on_class_and_age(
    violation_class: HpdClass | None, recent: int, mid: int, old: int
) -> None:
    for issued, expected in ((RECENT, recent), (MID, mid), (OLD, old), (None, old)):
        violations = make_violations(hpd=make_hpd(violation_class, issued_date=issued))
        assert _score(violations) == expected


@pytest.mark.parametrize(("issued", "expected"), [(RECENT, 4), (MID, 2), (OLD, 1), (None, 1)])
def test_dob_points_depend_on_age(issued: date | None, expected: int) -> None:
    assert _score(make_violations(dob=make_dob(issued_date=issued))) == expected


@pytest.mark.parametrize(("issued", "expected"), [(RECENT, 4), (MID, 2), (OLD, 1), (None, 1)])
def test_ecb_points_depend_on_age(issued: date | None, expected: int) -> None:
    assert _score(make_violations(ecb=make_ecb(issued_date=issued))) == expected


def test_class_c_outscores_class_a() -> None:
    class_c = make_violations(hpd=make_hpd("C"))
    class_a = make_violations(hpd=make_hpd("A"))

    assert _score(class_c) > _score(class_a)


def test_recent_violation_outscores_old_one() -> None:
    recent = make_violations(hpd=make_hpd("B", issued_date=RECENT))
    old = make_violations(hpd=make_hpd("B", issued_date=OLD))

    assert _score(recent) > _score(old)


@pytest.mark.parametrize(
    ("days_old", "expected"),
    [(-30, 4), (0, 4), (365, 4), (366, 2), (1095, 2), (1096, 1)],
)
def test_age_bucket_boundaries(days_old: int, expected: int) -> None:
    issued = TODAY - timedelta(days=days_old)

    assert _score(make_violations(dob=make_dob(issued_date=issued))) == expected


def test_points_add_up_across_violations_and_sources() -> None:
    violations = make_violations(
        hpd=make_hpd("C", n=2) + make_hpd("A", n=1, first_id=3, issued_date=OLD),
        dob=make_dob(n=3, issued_date=MID),
        ecb=make_ecb(n=1),
    )

    assert _score(violations) == 2 * 10 + 1 + 3 * 2 + 4


def test_closed_and_unknown_status_violations_do_not_score() -> None:
    violations = make_violations(
        hpd=make_hpd("C", status=ViolationStatus.CLOSED) + make_hpd("C", status=None, first_id=2),
        dob=make_dob(status=ViolationStatus.CLOSED),
        ecb=make_ecb(status=None),
    )

    assert _score(violations) == 0


# --- unpaid ECB penalties ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("balance", "expected"),
    [
        (Decimal("0.00"), 0),
        (Decimal("0.01"), 5),
        (Decimal("9999.99"), 5),
        (Decimal(10_000), 10),
        (Decimal("250000.00"), 10),
    ],
)
def test_unpaid_ecb_penalties_add_tiered_points(balance: Decimal, expected: int) -> None:
    violations = make_violations(ecb=make_ecb(status=ViolationStatus.CLOSED, balance_due=balance))

    assert _score(violations) == expected


def test_unpaid_ecb_balance_is_summed_over_open_and_closed_rows() -> None:
    violations = make_violations(
        ecb=make_ecb(status=ViolationStatus.CLOSED, balance_due=Decimal("6000.00"))
        + make_ecb(status=None, balance_due=Decimal("4000.00"), first_id=2)
    )

    risk = compute_risk(violations, TODAY)

    driver = _driver(risk, Dataset.ECB_VIOLATIONS, "Unpaid ECB")
    assert driver.contribution == 10
    assert "$10,000.00" in driver.label
    assert risk.score == 10


def test_ecb_without_balance_does_not_add_points() -> None:
    violations = make_violations(ecb=make_ecb(status=ViolationStatus.CLOSED, balance_due=None))

    assert _score(violations) == 0


# --- unknown ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("missing", "source"),
    [
        ("dob", Dataset.DOB_VIOLATIONS),
        ("ecb", Dataset.ECB_VIOLATIONS),
        ("hpd", Dataset.HPD_VIOLATIONS),
    ],
)
def test_band_is_unknown_when_a_section_is_unavailable(missing: str, source: Dataset) -> None:
    violations = make_violations(hpd=make_hpd("C", n=5), dob=make_dob(n=5)).model_copy(
        update={missing: None}
    )

    risk = compute_risk(violations, TODAY)

    assert risk.band is RiskBand.UNKNOWN
    assert risk.score == 0
    assert [d.source for d in risk.drivers] == [source]
    assert [d.contribution for d in risk.drivers] == [0]


def test_unknown_names_every_unavailable_source() -> None:
    violations = Violations(dob=None, ecb=[], hpd=None)

    risk = compute_risk(violations, TODAY)

    assert risk.band is RiskBand.UNKNOWN
    assert {d.source for d in risk.drivers} == {Dataset.DOB_VIOLATIONS, Dataset.HPD_VIOLATIONS}
    assert all(d.contribution == 0 for d in risk.drivers)


# --- no violations ----------------------------------------------------------------------


def test_no_open_violations_is_low_with_a_zero_driver_per_source() -> None:
    violations = make_violations(
        hpd=make_hpd("C", n=2, status=ViolationStatus.CLOSED),
        dob=make_dob(n=3, status=ViolationStatus.CLOSED),
        ecb=make_ecb(n=1, status=ViolationStatus.CLOSED),
    )

    risk = compute_risk(violations, TODAY)

    assert risk.score == 0
    assert risk.band is RiskBand.LOW
    assert {d.source for d in risk.drivers} == {
        Dataset.HPD_VIOLATIONS,
        Dataset.DOB_VIOLATIONS,
        Dataset.ECB_VIOLATIONS,
    }
    assert all(d.contribution == 0 for d in risk.drivers)
    assert _driver(risk, Dataset.HPD_VIOLATIONS, "No open HPD violations").evidence == (
        "0 open of 2 records"
    )
    assert _driver(risk, Dataset.DOB_VIOLATIONS, "No open DOB violations").evidence == (
        "0 open of 3 records"
    )


def test_empty_sections_are_low_not_unknown() -> None:
    risk = compute_risk(make_violations(), TODAY)

    assert risk.band is RiskBand.LOW
    assert len(risk.drivers) == 3
    assert _driver(risk, Dataset.ECB_VIOLATIONS, "No open ECB").evidence == "0 open of 0 records"


# --- bands and cap ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("points", "band"),
    [
        (1, RiskBand.LOW),
        (24, RiskBand.LOW),
        (25, RiskBand.MEDIUM),
        (59, RiskBand.MEDIUM),
        (60, RiskBand.HIGH),
        (100, RiskBand.HIGH),
    ],
)
def test_band_thresholds(points: int, band: RiskBand) -> None:
    risk = compute_risk(make_violations(hpd=make_hpd("I", n=points)), TODAY)

    assert risk.score == points
    assert risk.band is band


def test_score_is_capped_at_100() -> None:
    violations = make_violations(
        hpd=make_hpd("C", n=20),
        ecb=make_ecb(n=5, balance_due=Decimal(50_000)),
    )

    risk = compute_risk(violations, TODAY)

    assert risk.score == 100
    assert risk.band is RiskBand.HIGH
    assert sum(d.contribution for d in risk.drivers) > 100


# --- drivers ----------------------------------------------------------------------------


def test_driver_label_and_source_for_a_group() -> None:
    risk = compute_risk(make_violations(hpd=make_hpd("C", n=3)), TODAY)

    driver = _driver(risk, Dataset.HPD_VIOLATIONS, "class C")
    assert driver.label == "3 open HPD class C violations"
    assert driver.contribution == 30


def test_driver_label_is_singular_for_one_violation() -> None:
    risk = compute_risk(make_violations(dob=make_dob()), TODAY)

    assert risk.drivers[0].label == "1 open DOB violation"


def test_hpd_gets_one_driver_per_class_and_unclassified() -> None:
    violations = make_violations(
        hpd=make_hpd("C") + make_hpd("B", first_id=2) + make_hpd(None, first_id=3)
    )

    risk = compute_risk(violations, TODAY)

    assert sorted(d.label for d in risk.drivers) == [
        "1 open HPD class B violation",
        "1 open HPD class C violation",
        "1 open HPD unclassified violation",
    ]


def test_drivers_are_sorted_by_contribution_highest_first() -> None:
    violations = make_violations(
        hpd=make_hpd("A", issued_date=OLD) + make_hpd("C", first_id=2),
        dob=make_dob(issued_date=MID),
        ecb=make_ecb(balance_due=Decimal("20.00")),
    )

    contributions = [d.contribution for d in compute_risk(violations, TODAY).drivers]

    assert contributions == sorted(contributions, reverse=True)
    assert len(contributions) == 5


def test_evidence_counts_each_age_bucket() -> None:
    violations = make_violations(
        dob=make_dob(n=2, issued_date=RECENT)
        + make_dob(n=1, issued_date=MID, first_id=3)
        + make_dob(n=3, issued_date=None, first_id=4)
    )

    driver = compute_risk(violations, TODAY).drivers[0]

    assert "2 within 1 year, 1 within 3 years, 3 older or undated" in driver.evidence


def test_evidence_lists_five_ids_newest_first_and_the_remainder() -> None:
    dob = [make_dob(issued_date=date(2026, 1, day), first_id=day)[0] for day in range(1, 8)]

    driver = compute_risk(make_violations(dob=dob), TODAY).drivers[0]

    assert "IDs: DOB-7, DOB-6, DOB-5, DOB-4, DOB-3 (+2 more)" in driver.evidence


def test_evidence_has_no_remainder_note_for_five_or_fewer() -> None:
    driver = compute_risk(make_violations(dob=make_dob(n=5)), TODAY).drivers[0]

    assert driver.evidence.endswith("DOB-1, DOB-2, DOB-3, DOB-4, DOB-5")


def test_every_driver_has_evidence_and_a_source() -> None:
    violations = make_violations(
        hpd=make_hpd("C", n=2) + make_hpd("B", first_id=3, issued_date=OLD),
        dob=make_dob(n=2),
        ecb=make_ecb(n=2, balance_due=Decimal("1500.00")),
    )
    cases = [
        compute_risk(violations, TODAY),
        compute_risk(make_violations(), TODAY),
        compute_risk(violations.model_copy(update={"ecb": None}), TODAY),
    ]

    for risk in cases:
        assert risk.drivers
        for driver in risk.drivers:
            assert driver.evidence.strip()
            assert isinstance(driver.source, Dataset)
