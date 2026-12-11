"""The recorder of public Socrata rows for the golden sets: the lot query per source, the
fields it keeps, its retries, and the lot files it wrote. No test reaches the network."""

import ast
import json
import time
from pathlib import Path

import httpx
import pytest

from evals import record
from evals.record import ROWS_DIR, ROWS_PER_SOURCE, SOURCES, main

CANARY = "1015590019"


@pytest.mark.parametrize(
    ("source", "bbl", "where"),
    [
        ("hpd", CANARY, "boroid = '1' AND block = '1559' AND lot IN ('19')"),
        ("ecb", CANARY, "boro = '1' AND block = '01559' AND lot IN ('00019', '0019', '19')"),
        (
            "dob_bis",
            CANARY,
            "boro IN ('1', 'M') AND block = '01559' AND lot IN ('00019', '0019', '19')",
        ),
        ("dob_now", CANARY, "upper(borough) = 'MANHATTAN' AND block = '1559' AND lot IN ('19')"),
        (
            "dob_bis",
            "2044320001",
            "boro IN ('2') AND block = '04432' AND lot IN ('00001', '0001', '1')",
        ),
        ("ecb", "4068827501", "boro = '4' AND block = '06882' AND lot IN ('07501', '7501')"),
        (
            "dob_now",
            "5000010001",
            "upper(borough) = 'STATEN ISLAND' AND block = '1' AND lot IN ('1')",
        ),
    ],
)
def test_lot_where(source: str, bbl: str, where: str) -> None:
    assert SOURCES[source].lot_where(bbl) == where


def test_keep_drops_every_field_it_does_not_name() -> None:
    hpd = {"violationid": "1", "novdescription": "X", "respondent_name": "N", "housenumber": "55"}
    assert SOURCES["hpd"].keep(hpd) == {"violationid": "1", "novdescription": "X"}
    ecb = {
        "ecb_violation_number": "2",
        "section_law_description1": "28-301.1",
        "section_law_description12": "28-105.1",
        "section_law_description": "no number",
        "respondent_name": "N",
        "respondent_house_number": "55",
    }
    assert SOURCES["ecb"].keep(ecb) == {
        "ecb_violation_number": "2",
        "section_law_description1": "28-301.1",
        "section_law_description12": "28-105.1",
    }


def _client(statuses: list[int], requests: list[httpx.Request]) -> httpx.Client:
    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        status = statuses.pop(0) if statuses else 200
        row = {"violationid": "1", "number": "2", "respondent_name": "N", "issue_date": "x"}
        return httpx.Response(status, json=[row] if status == 200 else {"error": True})

    return httpx.Client(transport=httpx.MockTransport(respond))


def test_record_asks_each_source_for_the_lot_and_keeps_its_fields() -> None:
    requests: list[httpx.Request] = []
    with _client([], requests) as client:
        recorded = record.record(client, CANARY)
    assert [request.url.path for request in requests] == [
        f"/resource/{source.dataset}.json" for source in SOURCES.values()
    ]
    for request, (name, source) in zip(requests, SOURCES.items(), strict=True):
        assert dict(request.url.params) == {
            "$where": source.lot_where(CANARY),
            "$order": f"{source.newest} DESC, :id",
            "$limit": str(ROWS_PER_SOURCE),
        }
        assert recorded["queries"][name] == source.lot_where(CANARY)
    assert recorded["rows"]["hpd"] == [{"violationid": "1"}]
    assert recorded["rows"]["dob_bis"] == [{"number": "2", "issue_date": "x"}]
    assert recorded["bbl"] == CANARY
    assert recorded["datasets"] == {name: source.dataset for name, source in SOURCES.items()}


def test_record_waits_and_asks_again_after_a_server_error(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(time, "sleep", waits.append)
    requests: list[httpx.Request] = []
    with _client([503, 502], requests) as client:
        recorded = record.record(client, CANARY)
    assert waits == [5.0, 20.0]
    assert len(requests) == len(SOURCES) + 2
    assert recorded["rows"]["hpd"] == [{"violationid": "1"}]


def test_record_gives_up_after_its_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "sleep", lambda _: None)
    with _client([503, 503, 503], []) as client, pytest.raises(httpx.HTTPStatusError):
        record.record(client, CANARY)


def test_record_does_not_retry_a_client_error(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(time, "sleep", waits.append)
    with _client([400], []) as client, pytest.raises(httpx.HTTPStatusError):
        record.record(client, CANARY)
    assert waits == []


def test_a_bbl_that_is_not_one_is_refused_before_any_request() -> None:
    with pytest.raises(SystemExit):
        main(["--bbl", "101559001"])


def test_the_recorder_never_imports_agents() -> None:
    """The local-only guard that importing agents installs would refuse the connection."""
    tree = ast.parse(Path(record.__file__).read_text())
    imported = {
        name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for name in (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module or ""]
        )
    }
    assert "agents" not in imported


LOTS = sorted(ROWS_DIR.glob("*.json"))


def test_the_recorded_lots_are_the_canary_and_five_to_ten_more() -> None:
    bbls = [path.stem for path in LOTS]
    assert CANARY in bbls
    assert 5 <= len(bbls) - 1 <= 10


@pytest.mark.parametrize("path", LOTS, ids=lambda path: path.stem)
def test_a_recorded_lot_is_as_the_recorder_writes_it(path: Path) -> None:
    lot = json.loads(path.read_text())
    assert lot["bbl"] == path.stem
    assert lot["rows_per_source"] == ROWS_PER_SOURCE
    assert lot["datasets"] == {name: source.dataset for name, source in SOURCES.items()}
    assert lot["queries"] == {name: source.lot_where(path.stem) for name, source in SOURCES.items()}
    assert set(lot["rows"]) == set(SOURCES)
    for name, rows in lot["rows"].items():
        assert len(rows) <= ROWS_PER_SOURCE
        assert all(SOURCES[name].keep(row) == row for row in rows), name
