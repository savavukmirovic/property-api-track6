from datetime import UTC, date, datetime

import pytest

from app.datasets.registry import DOB_SAFETY_VIOLATIONS_KEY
from app.profile.sources import build_sources
from app.schemas.property import Dataset, SourceInfo, SourceStatus
from tests.factories.fetch import (
    BULK_DATASETS,
    CAPTURED,
    make_bulk_as_of,
    make_outcome,
    make_outcomes,
)


def _by_dataset(sources: list[SourceInfo]) -> dict[Dataset, SourceInfo]:
    return {s.dataset: s for s in sources}


def _all_ok() -> list[SourceInfo]:
    return build_sources(make_bulk_as_of(), make_outcomes(), acris_codes_loaded=True)


def test_returns_exactly_one_entry_per_dataset_in_enum_order() -> None:
    sources = _all_ok()

    assert [s.dataset for s in sources] == list(Dataset)
    assert len(sources) == 11


def test_everything_loaded_is_ok_with_an_as_of() -> None:
    sources = _all_ok()

    assert all(s.status is SourceStatus.OK for s in sources)
    assert all(s.as_of is not None for s in sources)


def test_bulk_datasets_report_the_date_of_their_ingest() -> None:
    by_dataset = _by_dataset(_all_ok())

    assert by_dataset[Dataset.PLUTO].as_of == date(2026, 8, 1)
    assert by_dataset[Dataset.BUILDING_FOOTPRINTS].as_of == date(2026, 9, 2)
    assert by_dataset[Dataset.ACRIS_CODES].as_of == date(2026, 10, 3)


@pytest.mark.parametrize("dataset", BULK_DATASETS)
def test_bulk_dataset_is_unavailable_without_as_of_when_never_loaded(dataset: Dataset) -> None:
    for bulk in (make_bulk_as_of({dataset.value: None}), _without(make_bulk_as_of(), dataset)):
        by_dataset = _by_dataset(build_sources(bulk, make_outcomes(), acris_codes_loaded=True))

        assert by_dataset[dataset].status is SourceStatus.UNAVAILABLE
        assert by_dataset[dataset].as_of is None
        others = [s for d, s in by_dataset.items() if d is not dataset]
        assert all(s.status is SourceStatus.OK for s in others)


def _without(bulk: dict[str, datetime | None], dataset: Dataset) -> dict[str, datetime | None]:
    return {key: value for key, value in bulk.items() if key != dataset.value}


@pytest.mark.parametrize(
    "dataset", [Dataset.ACRIS_LEGALS, Dataset.ACRIS_MASTER, Dataset.ACRIS_PARTIES]
)
def test_acris_sources_follow_the_acris_legals_outcome(dataset: Dataset) -> None:
    captured = datetime(2026, 10, 9, tzinfo=UTC)
    outcomes = make_outcomes(
        {Dataset.ACRIS_LEGALS.value: make_outcome("acris_legals", source_as_of=captured)}
    )

    info = _by_dataset(build_sources(make_bulk_as_of(), outcomes, acris_codes_loaded=True))[dataset]

    assert info.status is SourceStatus.OK
    assert info.as_of == date(2026, 10, 9)


@pytest.mark.parametrize(
    "dataset", [Dataset.ACRIS_LEGALS, Dataset.ACRIS_MASTER, Dataset.ACRIS_PARTIES]
)
def test_acris_sources_are_unavailable_when_the_fetch_failed(dataset: Dataset) -> None:
    outcomes = make_outcomes(
        {"acris_legals": make_outcome("acris_legals", status=SourceStatus.UNAVAILABLE)}
    )

    by_dataset = _by_dataset(build_sources(make_bulk_as_of(), outcomes, acris_codes_loaded=True))

    assert by_dataset[dataset].status is SourceStatus.UNAVAILABLE
    assert by_dataset[Dataset.ACRIS_CODES].status is SourceStatus.OK


@pytest.mark.parametrize(
    "dataset", [Dataset.ACRIS_LEGALS, Dataset.ACRIS_MASTER, Dataset.ACRIS_PARTIES]
)
def test_acris_sources_are_unavailable_when_codes_are_not_loaded(dataset: Dataset) -> None:
    by_dataset = _by_dataset(
        build_sources(make_bulk_as_of(), make_outcomes(), acris_codes_loaded=False)
    )

    assert by_dataset[dataset].status is SourceStatus.UNAVAILABLE


def test_unavailable_source_keeps_the_as_of_of_its_last_good_capture() -> None:
    outcomes = make_outcomes(
        {
            "hpd_violations": make_outcome(
                "hpd_violations", status=SourceStatus.UNAVAILABLE, source_as_of=CAPTURED
            )
        }
    )

    info = _by_dataset(build_sources(make_bulk_as_of(), outcomes, acris_codes_loaded=True))[
        Dataset.HPD_VIOLATIONS
    ]

    assert info.status is SourceStatus.UNAVAILABLE
    assert info.as_of == CAPTURED.date()


def test_unavailable_source_without_a_capture_has_no_as_of() -> None:
    outcomes = make_outcomes(
        {
            "ecb_violations": make_outcome(
                "ecb_violations", status=SourceStatus.UNAVAILABLE, source_as_of=None
            )
        }
    )

    info = _by_dataset(build_sources(make_bulk_as_of(), outcomes, acris_codes_loaded=True))[
        Dataset.ECB_VIOLATIONS
    ]

    assert info.status is SourceStatus.UNAVAILABLE
    assert info.as_of is None


@pytest.mark.parametrize(
    "dataset",
    [
        Dataset.ECB_VIOLATIONS,
        Dataset.HPD_VIOLATIONS,
        Dataset.DOB_PERMITS_BIS,
        Dataset.DOB_PERMITS_NOW,
    ],
)
def test_own_outcome_sources_fail_independently(dataset: Dataset) -> None:
    outcomes = make_outcomes(
        {dataset.value: make_outcome(dataset.value, status=SourceStatus.UNAVAILABLE)}
    )

    by_dataset = _by_dataset(build_sources(make_bulk_as_of(), outcomes, acris_codes_loaded=True))

    assert by_dataset[dataset].status is SourceStatus.UNAVAILABLE
    others = [s for d, s in by_dataset.items() if d is not dataset]
    assert all(s.status is SourceStatus.OK for s in others)


def test_own_outcome_source_reports_its_own_capture_date() -> None:
    outcomes = make_outcomes(
        {
            "dob_permits_bis": make_outcome(
                "dob_permits_bis", source_as_of=datetime(2026, 11, 1, tzinfo=UTC)
            ),
            "dob_permits_now": make_outcome(
                "dob_permits_now", source_as_of=datetime(2026, 11, 4, tzinfo=UTC)
            ),
        }
    )

    by_dataset = _by_dataset(build_sources(make_bulk_as_of(), outcomes, acris_codes_loaded=True))

    assert by_dataset[Dataset.DOB_PERMITS_BIS].as_of == date(2026, 11, 1)
    assert by_dataset[Dataset.DOB_PERMITS_NOW].as_of == date(2026, 11, 4)


@pytest.mark.parametrize("failed_key", [Dataset.DOB_VIOLATIONS.value, DOB_SAFETY_VIOLATIONS_KEY])
def test_dob_violations_are_unavailable_when_either_source_is(failed_key: str) -> None:
    outcomes = make_outcomes(
        {failed_key: make_outcome(failed_key, status=SourceStatus.UNAVAILABLE)}
    )

    by_dataset = _by_dataset(build_sources(make_bulk_as_of(), outcomes, acris_codes_loaded=True))

    assert by_dataset[Dataset.DOB_VIOLATIONS].status is SourceStatus.UNAVAILABLE


def test_dob_violations_as_of_is_the_older_of_bis_and_safety() -> None:
    for bis_day, safety_day in ((1, 4), (4, 1)):
        outcomes = make_outcomes(
            {
                "dob_violations": make_outcome(
                    "dob_violations", source_as_of=datetime(2026, 11, bis_day, tzinfo=UTC)
                ),
                DOB_SAFETY_VIOLATIONS_KEY: make_outcome(
                    DOB_SAFETY_VIOLATIONS_KEY,
                    source_as_of=datetime(2026, 11, safety_day, tzinfo=UTC),
                ),
            }
        )

        info = _by_dataset(build_sources(make_bulk_as_of(), outcomes, acris_codes_loaded=True))[
            Dataset.DOB_VIOLATIONS
        ]

        assert info.status is SourceStatus.OK
        assert info.as_of == date(2026, 11, 1)


def test_missing_outcome_is_reported_unavailable_not_ok() -> None:
    outcomes = make_outcomes()
    del outcomes["hpd_violations"]
    del outcomes[DOB_SAFETY_VIOLATIONS_KEY]

    by_dataset = _by_dataset(build_sources(make_bulk_as_of(), outcomes, acris_codes_loaded=True))

    assert by_dataset[Dataset.HPD_VIOLATIONS].status is SourceStatus.UNAVAILABLE
    assert by_dataset[Dataset.HPD_VIOLATIONS].as_of is None
    assert by_dataset[Dataset.DOB_VIOLATIONS].status is SourceStatus.UNAVAILABLE
