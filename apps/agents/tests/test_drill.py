"""The fabrication drill passes on a flow that refuses what it must, and says so when a
variant goes otherwise (agents/drill.py)."""

import dataclasses

import pytest
from sqlalchemy import Engine, text

from agents import drill
from agents.settings import Settings
from tests import search_corpus
from tests.fake_ollama import FakeOllama
from tests.flow_rig import lot, worker_settings


def test_every_variant_goes_as_expected(
    loader_engine: Engine, loader_db: Settings, fake: FakeOllama
) -> None:
    lot(loader_engine)
    settings = worker_settings(fake, loader_db)

    with loader_engine.connect() as connection:
        results = drill.drill(connection, settings, search_corpus.embed)

    assert [r.ok for r in results] == [True] * len(drill.VARIANTS), [r.line() for r in results]
    assert (
        results[0]
        .line()
        .endswith(f"ok (refused: not_a_candidate; {drill.MADE_UP} only in the trace)")
    )
    with loader_engine.connect() as connection:
        left = connection.execute(text("SELECT count(*) FROM corrective_action_runs")).scalar()
    assert left == 0  # every variant was rolled back


def test_a_variant_that_goes_otherwise_is_reported(
    loader_engine: Engine, loader_db: Settings, fake: FakeOllama
) -> None:
    lot(loader_engine)
    wrong = dataclasses.replace(drill.VARIANTS[0], outcome=("not_analysed", "no_match"))

    with loader_engine.connect() as connection:
        [result] = drill.drill(
            connection, worker_settings(fake, loader_db), search_corpus.embed, [wrong]
        )

    assert not result.ok
    assert "DIFFERS" in result.line()


def test_the_drill_needs_the_corpus(
    loader_engine: Engine, loader_db: Settings, fake: FakeOllama
) -> None:
    with (
        loader_engine.connect() as connection,
        pytest.raises(drill.DrillError, match="make corpus-load"),
    ):
        drill.drill(connection, worker_settings(fake, loader_db), search_corpus.embed)
