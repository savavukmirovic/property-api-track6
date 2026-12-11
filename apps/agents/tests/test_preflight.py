"""Preflight names what stops the pinned models from running, and nothing else."""

import pytest

from agents import ollama, preflight
from agents.embed import EMBED_CONTEXT_LENGTH
from agents.llm import CONTEXT_LENGTH
from agents.settings import ModelSettings
from tests.fake_ollama import FakeOllama


def codes(problems: list[preflight.Problem]) -> list[str]:
    return [problem.code for problem in problems]


def run(settings: ModelSettings) -> list[preflight.Problem]:
    with ollama.client(settings) as http:
        return preflight.check(settings, http)


def test_ready_when_both_models_are_pulled_as_pinned(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    fake.pull_pinned(model_settings.agents_llm_model, model_settings.agents_embed_model)
    assert run(model_settings) == []


def test_a_missing_model(fake: FakeOllama, model_settings: ModelSettings) -> None:
    fake.pull_pinned(model_settings.agents_embed_model)
    problems = run(model_settings)
    assert codes(problems) == ["model_missing"]
    assert "make models-pull" in problems[0].detail


def test_a_model_whose_digest_moved(fake: FakeOllama, model_settings: ModelSettings) -> None:
    fake.pull_pinned(model_settings.agents_llm_model, model_settings.agents_embed_model)
    fake.models[model_settings.agents_llm_model] = "f" * 64
    assert codes(run(model_settings)) == ["model_digest_mismatch"]


def test_an_unpinned_model_and_a_model_in_the_wrong_role(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    unpinned = model_settings.model_copy(update={"agents_llm_model": "llama3:8b"})
    assert "model_not_pinned" in codes(run(unpinned))
    swapped = model_settings.model_copy(
        update={"agents_llm_model": model_settings.agents_embed_model}
    )
    assert "model_wrong_role" in codes(run(swapped))


def test_the_corpus_loader_asks_only_about_the_embedding_model(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    fake.pull_pinned(model_settings.agents_embed_model)
    unpinned_llm = model_settings.model_copy(update={"agents_llm_model": "llama3:8b"})
    with ollama.client(unpinned_llm) as http:
        assert preflight.check(unpinned_llm, http, roles=preflight.EMBEDDING_ONLY) == []
        assert codes(preflight.check(unpinned_llm, http)) == ["model_not_pinned", "model_missing"]
        fake.models.clear()
        assert codes(preflight.check(unpinned_llm, http, roles=preflight.EMBEDDING_ONLY)) == [
            "model_missing"
        ]


def test_an_old_server(fake: FakeOllama, model_settings: ModelSettings) -> None:
    fake.pull_pinned(model_settings.agents_llm_model, model_settings.agents_embed_model)
    fake.reply("/api/version", {"version": "0.30.9"})
    assert codes(run(model_settings)) == ["ollama_too_old"]


def test_no_server() -> None:
    nowhere = ModelSettings(_env_file=None, agents_ollama_url="http://127.0.0.1:9")
    assert codes(run(nowhere)) == ["ollama_unreachable"]


def test_the_loaded_context_is_checked(fake: FakeOllama, model_settings: ModelSettings) -> None:
    llm, embedder = model_settings.agents_llm_model, model_settings.agents_embed_model
    with ollama.client(model_settings) as http:
        assert codes(preflight.loaded_problems(model_settings, http)) == ["model_not_loaded"] * 2
        fake.loaded.update({llm: CONTEXT_LENGTH, embedder: EMBED_CONTEXT_LENGTH})
        assert preflight.loaded_problems(model_settings, http) == []
        fake.loaded[llm] = 4096
        [problem] = preflight.loaded_problems(model_settings, http)
    assert problem.code == "context_length"
    assert "4096" in problem.detail


def test_main_prints_one_line_and_exits_by_the_result(
    fake: FakeOllama,
    model_settings: ModelSettings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("AGENTS_OLLAMA_URL", fake.url)
    monkeypatch.setenv("AGENTS_LLM_MODEL", model_settings.agents_llm_model)
    monkeypatch.setenv("AGENTS_EMBED_MODEL", model_settings.agents_embed_model)
    assert preflight.main() == 1
    assert capsys.readouterr().out.startswith("preflight: setup incomplete: model_missing")
    fake.pull_pinned(model_settings.agents_llm_model, model_settings.agents_embed_model)
    assert preflight.main() == 0
    assert capsys.readouterr().out.startswith("preflight: ready")
