"""Field names used by ingestion must appear on recorded Socrata fixtures."""

import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "socrata"

# Keys we read in pipelines (subset). Alternatives listed where Socrata renames columns.
REQUIRED: dict[str, list[str]] = {
    "64uk-42ks": [
        "bbl",
        "address",
        "zonedist1",
        "overlay1",
        "builtfar",
        "residfar",
        "commfar",
        "facilfar",
        "ownername",
        "version",
        "latitude",
        "longitude",
    ],
    "5zhs-2jue": ["bin", "base_bbl", "mappluto_bbl", "doitt_id"],
    "7isb-wh4c": [
        "doc__type",
        "class_code_description",
        "party1_type",
        "party2_type",
    ],
    "8h5j-fqxa": ["document_id", "borough", "block", "lot", "good_through_date"],
    "bnx9-e6tj": [
        "document_id",
        "doc_type",
        "document_date",
        "document_amt",
        "percent_trans",
        "good_through_date",
    ],
    "636b-3b5g": ["document_id", "party_type", "name"],
    "3h2n-5cm9": ["number", "issue_date", "violation_category", "description"],
    "855j-jady": ["violation_number", "violation_status", "bin"],
    "6bgk-3dad": [
        "ecb_violation_number",
        "penality_imposed",
        "balance_due",
        "ecb_violation_status",
    ],
    "wvxf-dwi5": ["violationid", "class", "novissueddate", "violationstatus", "novdescription"],
    "ipu4-2q9a": ["permit_si_no", "job_type", "permit_status", "filing_date"],
    "rbx6-tga4": ["work_permit", "work_type", "permit_status", "issued_date", "job_description"],
}

OPTIONAL_ONE_OF: dict[str, list[list[str]]] = {
    "ipu4-2q9a": [["bin", "bin__"]],
    "3h2n-5cm9": [["bin", "bin__"]],
}


def _load(dataset_id: str) -> dict[str, object]:
    path = FIXTURES / f"{dataset_id}.json"
    rows: list[dict[str, object]] = json.loads(path.read_text(encoding="utf-8"))
    assert rows, f"fixture {dataset_id} is empty"
    return rows[0]


@pytest.mark.parametrize("dataset_id", sorted(REQUIRED.keys()))
def test_fixture_contains_fields_we_ingest(dataset_id: str) -> None:
    row = _load(dataset_id)
    for key in REQUIRED[dataset_id]:
        assert key in row, f"{dataset_id}: missing {key!r}"
    for alternatives in OPTIONAL_ONE_OF.get(dataset_id, []):
        assert any(alt in row for alt in alternatives), f"{dataset_id}: need one of {alternatives}"
