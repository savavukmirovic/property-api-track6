"""The worker takes a run, writes its report and says how it is (agents/worker.py)."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from agents import report_store, worker
from agents.locks import try_lock
from agents.prompts import RUBRIC_VERSION
from agents.retrieval import Retriever
from agents.settings import Settings, WorkerSettings
from agents.worker import Side, Turn
from tests import search_corpus
from tests.fake_ollama import FakeOllama
from tests.flow_rig import DRAFT_301, DRAFT_2005, MATCH_301, FakeApi, answer, lot, worker_settings
from tests.report_rows import BBL


@pytest.fixture
def settings(fake: FakeOllama, loader_db: Settings, loader_engine: Engine) -> WorkerSettings:
    lot(loader_engine)
    found = worker_settings(fake, loader_db)
    fake.pull_pinned(found.agents_llm_model, found.agents_embed_model)
    return found


@pytest.fixture
def side(
    loader_engine: Engine, settings: WorkerSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Side]:
    monkeypatch.setattr(worker, "HEALTH_FILE", tmp_path / "alive")
    found = Side(loader_engine, settings)
    yield found
    found.close()


@pytest.fixture
def ready(monkeypatch: pytest.MonkeyPatch) -> FakeApi:
    """A worker whose setup is complete, reading the lot from a fake API."""
    api = FakeApi()
    monkeypatch.setattr(worker, "setup_problem", lambda settings, connection: None)
    monkeypatch.setattr(worker, "api_client", lambda url, token: api.client())
    monkeypatch.setattr(
        worker, "Retriever", lambda connection, embed: Retriever(connection, search_corpus.embed)
    )
    return api


def queue(engine: Engine) -> int:
    with engine.begin() as connection:
        return report_store.enqueue(connection, BBL)


def run_row(engine: Engine, run_id: int) -> tuple[object, ...]:
    with engine.connect() as connection:
        return tuple(
            connection.execute(
                text(
                    "SELECT status, error, progress_done, progress_total"
                    " FROM corrective_action_runs WHERE id = :id"
                ),
                {"id": run_id},
            ).one()
        )


def status(engine: Engine) -> tuple[object, ...]:
    with engine.connect() as connection:
        return tuple(
            connection.execute(text("SELECT state, reason FROM agents_worker_status")).one()
        )


def test_a_queued_run_is_taken_and_its_report_written(
    loader_engine: Engine, settings: WorkerSettings, side: Side, ready: FakeApi, fake: FakeOllama
) -> None:
    for body in (DRAFT_2005, MATCH_301, DRAFT_301):
        fake.reply("/v1/chat/completions", answer(body))
    run_id = queue(loader_engine)
    said: list[str] = []

    turn = worker.work_once(loader_engine, side, settings, said.append)

    assert turn == Turn("run", "succeeded")
    assert run_row(loader_engine, run_id) == ("succeeded", None, 2, 2)
    assert status(loader_engine) == ("ready", None)
    with loader_engine.connect() as connection:
        steps = connection.execute(
            text(
                "SELECT step, verdict FROM corrective_action_run_steps"
                " WHERE run_id = :id ORDER BY id"
            ),
            {"id": run_id},
        ).all()
    assert [tuple(s) for s in steps] == [
        ("route", "info"),
        ("drafter", "accepted"),
        ("matcher", "accepted"),
        ("drafter", "accepted"),
    ]
    assert said[0] == f"worker: run {run_id} for {BBL}: started"
    assert "succeeded, report" in said[1]
    assert not any("PLASTER" in line.upper() for line in said)
    assert worker.healthy(worker.HEALTH_FILE)


def test_the_run_ends_and_its_report_is_dated_after_its_last_step(
    loader_engine: Engine, settings: WorkerSettings, side: Side, ready: FakeApi, fake: FakeOllama
) -> None:
    for body in (DRAFT_2005, MATCH_301, DRAFT_301):
        fake.reply("/v1/chat/completions", answer(body))
    run_id = queue(loader_engine)

    worker.work_once(loader_engine, side, settings, print)

    with loader_engine.connect() as connection:
        started, finished, generated, first, last = connection.execute(
            text(
                """
                SELECT r.started_at, r.finished_at, p.generated_at,
                       min(s.created_at), max(s.created_at)
                FROM corrective_action_runs AS r
                JOIN corrective_action_reports AS p ON p.run_id = r.id
                JOIN corrective_action_run_steps AS s ON s.run_id = r.id
                WHERE r.id = :id
                GROUP BY r.started_at, r.finished_at, p.generated_at
                """
            ),
            {"id": run_id},
        ).one()
    assert started <= first
    assert finished >= last
    assert generated >= last


def test_with_nothing_queued_the_worker_is_ready(
    loader_engine: Engine, settings: WorkerSettings, side: Side, ready: FakeApi
) -> None:
    assert worker.work_once(loader_engine, side, settings, print) == Turn("idle")
    assert status(loader_engine) == ("ready", None)
    with loader_engine.connect() as connection:
        rubric = connection.execute(text("SELECT rubric_version FROM agents_worker_status"))
        # The API compares it with a report's, to say the report is stale.
        assert rubric.scalar_one() == RUBRIC_VERSION


def test_a_run_that_fails_ends_with_its_code(
    loader_engine: Engine, settings: WorkerSettings, side: Side, ready: FakeApi
) -> None:
    ready.status = 503
    run_id = queue(loader_engine)

    assert worker.work_once(loader_engine, side, settings, print) == Turn("run", "api_unavailable")
    assert run_row(loader_engine, run_id)[:2] == ("failed", "api_unavailable")
    with loader_engine.connect() as connection:
        assert (
            connection.execute(text("SELECT count(*) FROM corrective_action_reports")).scalar() == 0
        )


def test_a_model_that_fails_fails_the_run(
    loader_engine: Engine, settings: WorkerSettings, side: Side, ready: FakeApi, fake: FakeOllama
) -> None:
    fake.reply("/v1/chat/completions", {"error": "crashed"}, status=500)
    run_id = queue(loader_engine)

    assert worker.work_once(loader_engine, side, settings, print) == Turn(
        "run", "model_call_failed"
    )
    assert run_row(loader_engine, run_id)[:2] == ("failed", "model_call_failed")


def test_until_setup_is_complete_the_runs_wait(
    loader_engine: Engine, settings: WorkerSettings, side: Side, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "setup_problem", lambda settings, connection: "model_missing")
    run_id = queue(loader_engine)

    assert worker.work_once(loader_engine, side, settings, print) == Turn("setup", "model_missing")
    assert status(loader_engine) == ("setup_incomplete", "model_missing")
    assert run_row(loader_engine, run_id)[0] == "queued"


def test_while_corpus_load_holds_the_lock_the_runs_wait(
    loader_engine: Engine, settings: WorkerSettings, side: Side, ready: FakeApi
) -> None:
    run_id = queue(loader_engine)
    with loader_engine.connect() as other, try_lock(other) as taken:
        assert taken
        turn = worker.work_once(loader_engine, side, settings, print)

    assert turn == Turn("setup", "heavy_work_running")
    assert run_row(loader_engine, run_id)[0] == "queued"


def test_a_run_whose_worker_stopped_beating_is_failed_first(
    loader_engine: Engine, settings: WorkerSettings, side: Side, ready: FakeApi
) -> None:
    run_id = queue(loader_engine)
    with loader_engine.begin() as connection:
        report_store.claim(connection)
        connection.execute(
            text("UPDATE corrective_action_runs SET heartbeat_at = now() - interval '5 minutes'")
        )
    said: list[str] = []

    worker.work_once(loader_engine, side, settings, said.append)

    assert run_row(loader_engine, run_id)[:2] == ("failed", "worker_lost")
    assert said == [f"worker: run {run_id}: failed: worker_lost"]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"agents_api_token": None}, "api_token_missing"),
        ({"agents_api_token": SecretStr("")}, "api_token_missing"),
    ],
)
def test_setup_needs_the_api_token(
    loader_engine: Engine, settings: WorkerSettings, change: dict[str, object], problem: str
) -> None:
    with loader_engine.connect() as connection:
        assert worker.setup_problem(settings.model_copy(update=change), connection) == problem


def test_setup_needs_the_pinned_models(
    loader_engine: Engine, settings: WorkerSettings, fake: FakeOllama
) -> None:
    fake.models.clear()
    with loader_engine.connect() as connection:
        assert worker.setup_problem(settings, connection) == "model_missing"


def test_setup_needs_the_pinned_corpus(loader_engine: Engine, settings: WorkerSettings) -> None:
    """The test corpus is not the manifest's."""
    with loader_engine.connect() as connection:
        assert worker.setup_problem(settings, connection) == "corpus_incomplete"


def test_health_is_a_recent_beat(tmp_path: Path) -> None:
    path = tmp_path / "alive"
    assert not worker.healthy(path)
    worker.touch(path)
    assert worker.healthy(path)
    assert not worker.healthy(path, max_age=-1)


def test_the_health_check_answers_from_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "HEALTH_FILE", tmp_path / "alive")
    assert worker.main(["--health"]) == 1
    worker.touch(tmp_path / "alive")
    assert worker.main(["--health"]) == 0
