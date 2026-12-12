"""Which violations a report analyses, in which order, and why the rest are left out
(agents/violations.py, D4)."""

import re
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
import pytest

from agents.models import CODE_PATTERN, NotAnalysedReason
from agents.violations import (
    FAMILY_DETAILS,
    Route,
    ViolationRecords,
    ViolationsError,
    fetch,
    plan,
    priority,
)
from tests.flow_rig import RECORDS, TOKEN, FakeApi, records_body
from tests.report_rows import BBL

STORED = {"AC 27-2005": True, "AC 28-301.1": True, "AC 27-2018": False}


def stored(keys: Sequence[str]) -> Mapping[str, bool]:
    return {key: STORED[key] for key in keys if key in STORED}


def records(*rows: dict[str, Any]) -> ViolationRecords:
    return ViolationRecords.model_validate(records_body(rows))


def row(source: str, violation_id: str, **fields: Any) -> dict[str, Any]:
    return {"source": source, "violation_id": violation_id, "status": "open"} | fields


def refs(items: Any) -> list[str]:
    return [str(item.ref if hasattr(item, "ref") else item.violation) for item in items]


def test_the_rig_lot_is_routed_as_its_docstring_says() -> None:
    found = plan(records(*RECORDS), stored, max_violations=8)
    assert refs(found.inputs) == ["hpd:1001", "ecb:3003", "hpd:1004", "dob_now:2002"]
    assert [(str(w.ref), w.route, w.section) for w in found.work] == [
        ("hpd:1001", Route.DECLARED, "AC 27-2005"),
        ("dob_now:2002", Route.SEARCH, None),
    ]
    assert [(str(n.violation), n.reason, n.detail) for n in found.not_analysed] == [
        ("ecb:3003", NotAnalysedReason.LAW_NOT_IN_CORPUS, "ac27_other"),
        ("hpd:1004", NotAnalysedReason.CLOSED, None),
    ]


def test_the_order_is_d4s() -> None:
    found = records(
        row("hpd", "a", violation_class="A"),
        row("dob_bis", "b"),
        row("ecb", "c", balance_due="0.00"),
        row("dob_now", "d"),
        row("hpd", "e", violation_class="B"),
        row("ecb", "f", balance_due="12.50"),
        row("hpd", "g", violation_class="C"),
        row("hpd", "h", violation_class="I"),
        row("hpd", "i"),
    )
    ordered = priority(r.snapshot() for r in found.records)
    assert [v.violation_id for v in ordered] == ["g", "f", "e", "d", "b", "c", "a", "h", "i"]


def test_newest_first_then_undated_then_by_id() -> None:
    found = records(
        row("hpd", "2", violation_class="C"),
        row("hpd", "1", violation_class="C"),
        row("hpd", "old", violation_class="C", issued_date="2020-01-01"),
        row("hpd", "new", violation_class="C", issued_date="2026-01-01"),
    )
    ordered = priority(r.snapshot() for r in found.records)
    assert [v.violation_id for v in ordered] == ["new", "old", "1", "2"]


def test_a_dob_bis_violation_filed_for_an_ecb_one_counts_once() -> None:
    found = plan(
        records(
            row("dob_bis", "B1", ecb_violation_number="E1", description="x"),
            row("ecb", "E1", description="x"),
            row("dob_bis", "B2", ecb_violation_number="E9", description="x"),
        ),
        stored,
        max_violations=8,
    )
    assert sorted(refs(found.inputs)) == ["dob_bis:B2", "ecb:E1"]


@pytest.mark.parametrize(
    ("fields", "reason", "detail"),
    [
        ({"status": "closed", "description": "\N{SECTION SIGN} 27-2005"}, "closed", None),
        ({"description": "\N{SECTION SIGN} 27-2018 RODENTS"}, "law_not_in_force", None),
        ({"description": "BC 1008.1 EXIT DOOR"}, "law_not_in_corpus", "bc"),
        ({"description": "MDL 309 PEELING PAINT"}, "law_not_in_corpus", "mdl"),
        ({"description": None}, "no_text", None),
        ({"description": "   "}, "no_text", None),
    ],
    ids=["closed", "repealed", "building code", "mdl", "no description", "blank"],
)
def test_a_violation_left_out_says_why(
    fields: dict[str, Any], reason: str, detail: str | None
) -> None:
    found = plan(records(row("hpd", "1", **fields)), stored, max_violations=8)
    assert found.work == ()
    [left] = found.not_analysed
    assert (left.reason.value, left.detail) == (reason, detail)


@pytest.mark.parametrize(
    ("description", "route", "section"),
    [
        ("\N{SECTION SIGN} 27-2005 ADM CODE", Route.DECLARED, "AC 27-2005"),
        ("AD. CODE SEC. 28-301.1 UNSAFE", Route.DECLARED, "AC 28-301.1"),
        ("\N{SECTION SIGN} 27-2018 AND \N{SECTION SIGN} 27-2005", Route.DECLARED, "AC 27-2005"),
        ("AD. CODE SEC. 28-301 UNSAFE", Route.SEARCH, None),
        ("Loose stair tread", Route.SEARCH, None),
    ],
    ids=["hmc", "title 28", "first in force", "a parent of stored ones", "none named"],
)
def test_a_violation_is_routed_by_the_sections_it_names(
    description: str, route: Route, section: str | None
) -> None:
    found = plan(records(row("dob_now", "1", description=description)), stored, max_violations=8)
    [work] = found.work
    assert (work.route, work.section) == (route, section)


def test_ecbs_law_texts_name_sections_too() -> None:
    found = plan(
        records(row("ecb", "1", law_texts=["28-301.1                  FAILURE TO MAINTAIN"])),
        stored,
        max_violations=8,
    )
    assert [w.section for w in found.work] == ["AC 28-301.1"]


def test_over_the_cap_the_rest_are_left_out_in_order() -> None:
    rows = [row("hpd", str(n), violation_class="C", description="Loose stair") for n in range(5)]
    found = plan(records(*rows), stored, max_violations=2)
    assert refs(found.work) == ["hpd:0", "hpd:1"]
    assert [(str(n.violation), n.reason.value) for n in found.not_analysed] == [
        ("hpd:2", "cap"),
        ("hpd:3", "cap"),
        ("hpd:4", "cap"),
    ]


def test_every_input_is_work_or_left_out() -> None:
    found = plan(records(*RECORDS), stored, max_violations=1)
    assert sorted(refs(found.work) + refs(found.not_analysed)) == sorted(refs(found.inputs))


def test_family_details_are_codes() -> None:
    assert all(re.fullmatch(CODE_PATTERN, detail) for detail in FAMILY_DETAILS)


def test_the_as_of_dates_cover_every_source() -> None:
    body = records_body([])
    body["sources"] = body["sources"][:1]
    found = ViolationRecords.model_validate(body).as_of()
    assert set(found) == {"dob_bis", "dob_now", "ecb", "hpd"}
    assert found["hpd"] is None


def test_fetch_sends_the_token_and_reads_the_records() -> None:
    api = FakeApi()
    with api.client() as client:
        found = fetch(client, BBL)
    assert len(found.records) == len(RECORDS)
    assert api.seen[0].headers["X-Agents-Token"] == TOKEN
    assert api.seen[0].url.path == f"/properties/{BBL}/violation-records"


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (httpx.Response(404), "lot_not_fetched"),
        (httpx.Response(401), "api_token_refused"),
        (httpx.Response(500), "api_unavailable"),
        (httpx.Response(200, text="not json"), "api_answer_invalid"),
        (httpx.Response(200, json=records_body([], "1015590019")), "api_answer_invalid"),
    ],
    ids=["404", "401", "500", "not json", "another lot"],
)
def test_fetch_says_why_it_failed(response: httpx.Response, code: str) -> None:
    client = httpx.Client(
        base_url="http://api:8000", transport=httpx.MockTransport(lambda request: response)
    )
    with pytest.raises(ViolationsError) as failed:
        fetch(client, BBL)
    assert failed.value.code == code


def test_fetch_says_when_the_api_is_down() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = httpx.Client(base_url="http://api:8000", transport=httpx.MockTransport(down))
    with pytest.raises(ViolationsError) as failed:
        fetch(client, BBL)
    assert failed.value.code == "api_unavailable"
