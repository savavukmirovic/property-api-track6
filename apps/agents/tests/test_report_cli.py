"""``make agents-report`` and ``make eval-reports``, on the loaders' database
(agents/report.py, evals/reports.py)."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text

from agents import checks, report, report_store
from agents.models import NotAnalysedReason
from agents.settings import Settings
from evals import reports
from tests import search_corpus
from tests.report_rows import BBL, draft, fetched, finding, left_out, violation


@pytest.fixture
def database(loader_db: Settings, loader_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Engine:
    """``Settings()`` in the code under test reads the loaders' database."""
    for name, value in {
        "POSTGRES_HOST": loader_db.postgres_host,
        "POSTGRES_PORT": str(loader_db.postgres_port),
        "POSTGRES_DB": loader_db.postgres_db,
        "POSTGRES_USER": loader_db.postgres_user,
        "POSTGRES_PASSWORD": loader_db.postgres_password.get_secret_value(),
    }.items():
        monkeypatch.setenv(name, value)
    search_corpus.load(loader_engine)
    with loader_engine.begin() as connection:
        fetched(connection)
    return loader_engine


@pytest.fixture
def connection(database: Engine) -> Iterator[Connection]:
    with database.connect() as connection:
        yield connection


def written(connection: Connection, action: str = "Repair the stairs.") -> int:
    """A succeeded run with a report: one finding, one violation left out. The run's id."""
    with connection.begin():
        run_id = report_store.enqueue(connection, BBL)
        run = report_store.claim(connection)
        assert run is not None
        one, two = violation("1"), violation("2")
        found = finding(connection, one.ref, action=action)
        report_store.write_report(
            connection,
            draft(run, [one, two], [found], [left_out(two.ref, NotAnalysedReason.NO_MATCH)]),
        )
    return run_id


def test_waiting_ends_with_the_report(connection: Connection) -> None:
    run_id = written(connection)
    said: list[str] = []

    assert report.wait(connection, run_id, timeout=1, say=said.append) == 0
    assert said[-1].endswith("succeeded: report 1, 1 findings, 1 not analysed")


def test_waiting_ends_with_the_failure(connection: Connection) -> None:
    with connection.begin():
        run_id = report_store.enqueue(connection, BBL)
        report_store.fail(connection, run_id, "api_unavailable")
    said: list[str] = []

    assert report.wait(connection, run_id, timeout=1, say=said.append) == 1
    assert said == [f"agents-report: run {run_id}: failed: api_unavailable"]


def test_waiting_gives_up_but_the_run_goes_on(connection: Connection) -> None:
    with connection.begin():
        run_id = report_store.enqueue(connection, BBL)
    ticks = iter([0.0, 0.0, 100.0])
    said: list[str] = []

    code = report.wait(
        connection,
        run_id,
        timeout=10,
        say=said.append,
        sleep=lambda s: None,
        clock=lambda: next(ticks),
    )

    assert code == 2
    assert said == [
        f"agents-report: run {run_id}: queued",
        f"agents-report: stopped waiting; run {run_id} goes on",
    ]


def test_the_queue_refuses_a_lot_never_fetched(
    database: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    assert report.main(["1015590019"]) == 1
    assert capsys.readouterr().out == "agents-report: refused: lot_never_fetched\n"


def test_a_bbl_is_checked_before_anything_is_queued(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        report.main(["12345"])
    assert "a BBL is 10 digits" in capsys.readouterr().err


# eval-reports


def test_a_report_built_through_the_checks_has_no_problems(connection: Connection) -> None:
    written(connection)

    [checked] = reports.evaluate(connection)

    assert (checked.findings, checked.not_analysed, checked.changed_since) == (1, 1, 0)
    assert not checked.problems


def test_a_made_up_reference_that_slipped_in_is_a_problem(
    connection: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checks, "gate", lambda *args: [])
    written(connection, action="Also comply with AC 28-399.9.")

    [checked] = reports.evaluate(connection)

    assert checked.problems == {"unknown_reference": 1}


def test_a_section_changed_since_is_counted_not_a_problem(connection: Connection) -> None:
    written(connection)
    with connection.begin():
        connection.execute(
            text(
                "UPDATE code_sections SET text = text || ' Amended.'"
                " WHERE section_key = 'AC 28-301.1'"
            )
        )

    [checked] = reports.evaluate(connection)

    assert (checked.changed_since, dict(checked.problems)) == (1, {})


def test_eval_reports_exits_1_on_a_problem(
    connection: Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert reports.main([]) == 0
    assert "no reports stored yet" in capsys.readouterr().out
    monkeypatch.setattr(checks, "gate", lambda *args: [])
    written(connection, action="Also comply with AC 28-399.9.")

    assert reports.main([]) == 1
    printed = capsys.readouterr().out
    assert "problems: unknown_reference 1" in printed
    assert "eval-json: " in printed
    assert "Repair" not in printed and "buildings" not in printed
