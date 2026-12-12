"""The M1 smoke test passes on a server that behaves, and stops at the first fault."""

import json

import pytest

from agents import smoke
from agents.llm import TEMPERATURE
from agents.settings import ModelSettings
from tests.fake_ollama import FakeOllama, chat_completion

SKY = '{"colour": "blue", "reason": "Air scatters blue light most."}'


@pytest.fixture
def ready(
    fake: FakeOllama, model_settings: ModelSettings, monkeypatch: pytest.MonkeyPatch
) -> FakeOllama:
    """A server with the pinned models, and the environment that points the smoke at it."""
    fake.pull_pinned(model_settings.agents_llm_model, model_settings.agents_embed_model)
    monkeypatch.setenv("AGENTS_OLLAMA_URL", fake.url)
    monkeypatch.setenv("AGENTS_LLM_MODEL", model_settings.agents_llm_model)
    monkeypatch.setenv("AGENTS_EMBED_MODEL", model_settings.agents_embed_model)
    return fake


def output(capsys: pytest.CaptureFixture[str]) -> str:
    return capsys.readouterr().out


def test_m1_passes_on_a_server_that_behaves(
    ready: FakeOllama, capsys: pytest.CaptureFixture[str]
) -> None:
    ready.reply("/v1/chat/completions", chat_completion(SKY))  # the wire check
    ready.reply("/v1/chat/completions", chat_completion(SKY))  # the crew
    assert smoke.main() == 0
    printed = output(capsys)
    for step in ("preflight", "wire", "crew", "embeddings", "context"):
        assert f"smoke: {step} ok" in printed
    assert "smoke: M1 ok" in printed
    assert "scatters" not in printed  # model text stays out of the log


def test_the_wire_request_is_crewais_with_a_strict_schema(model_settings: ModelSettings) -> None:
    body = smoke.wire_request(model_settings)
    assert body["reasoning_effort"] == "none"
    assert body["temperature"] == TEMPERATURE
    assert body["stream"] is False
    response_format = body["response_format"]
    assert isinstance(response_format, dict)
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    assert "JSON" in json.dumps(body["messages"])  # the prompt asks for prose, not JSON


@pytest.mark.parametrize(
    ("answer", "fault"),
    [
        (chat_completion("A deep blue, mostly."), "does not follow the schema"),
        (chat_completion(SKY, finish_reason="length"), "ended with 'length'"),
    ],
)
def test_a_wire_fault_stops_the_smoke(
    ready: FakeOllama, capsys: pytest.CaptureFixture[str], answer: object, fault: str
) -> None:
    ready.reply("/v1/chat/completions", answer)
    assert smoke.main() == 1
    printed = output(capsys)
    assert "smoke: wire FAILED" in printed
    assert fault in printed
    assert "smoke: crew" not in printed


def test_thinking_in_the_answer_stops_the_smoke(
    ready: FakeOllama, capsys: pytest.CaptureFixture[str]
) -> None:
    thinking = chat_completion(SKY)
    thinking["choices"][0]["message"]["reasoning"] = "Let me think about the sky..."
    ready.reply("/v1/chat/completions", thinking)
    assert smoke.main() == 1
    assert "reasoning_effort did not turn it off" in output(capsys)


def test_a_crew_without_structured_output_stops_the_smoke(
    ready: FakeOllama, capsys: pytest.CaptureFixture[str]
) -> None:
    ready.reply("/v1/chat/completions", chat_completion(SKY))
    ready.reply("/v1/chat/completions", chat_completion("Blue."))
    assert smoke.main() == 1
    assert "smoke: crew FAILED" in output(capsys)


def test_a_wrong_context_stops_the_smoke(
    ready: FakeOllama, model_settings: ModelSettings, capsys: pytest.CaptureFixture[str]
) -> None:
    ready.reply("/v1/chat/completions", chat_completion(SKY))
    ready.reply("/v1/chat/completions", chat_completion(SKY))
    ready.reply(
        "/api/ps",
        {
            "models": [
                {"name": model_settings.agents_llm_model, "context_length": 4096},
                {"name": model_settings.agents_embed_model, "context_length": 2048},
            ]
        },
    )
    assert smoke.main() == 1
    assert "smoke: context FAILED" in output(capsys)


def test_a_missing_model_stops_the_smoke_before_any_call(
    fake: FakeOllama,
    model_settings: ModelSettings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("AGENTS_OLLAMA_URL", fake.url)
    monkeypatch.setenv("AGENTS_LLM_MODEL", model_settings.agents_llm_model)
    monkeypatch.setenv("AGENTS_EMBED_MODEL", model_settings.agents_embed_model)
    assert smoke.main() == 1
    assert "smoke: preflight FAILED" in output(capsys)
    assert fake.calls("/v1/chat/completions") == []
