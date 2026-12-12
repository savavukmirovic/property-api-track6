"""The native-API client: no proxy, an error for anything but 200, a real unload."""

import pytest

from agents import ollama
from agents.settings import ModelSettings
from tests.fake_ollama import FakeOllama


def test_a_proxy_in_the_environment_is_ignored(
    fake: FakeOllama, model_settings: ModelSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://203.0.113.9:3128")
    with ollama.client(model_settings) as http:
        assert ollama.version(http) == "0.40.21"


def test_an_error_answer_raises_with_ollamas_message(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    fake.reply("/api/chat", {"error": "the prompt is longer than the context length"}, 400)
    with ollama.client(model_settings) as http, pytest.raises(ollama.OllamaError) as raised:
        ollama.request(http, "POST", "/api/chat", {"model": "m"})
    assert "HTTP 400 the prompt is longer than the context length" in str(raised.value)


def test_a_server_that_is_not_there_raises() -> None:
    nowhere = ModelSettings(_env_file=None, agents_ollama_url="http://127.0.0.1:9")
    with ollama.client(nowhere) as http, pytest.raises(ollama.OllamaError, match="GET /api"):
        ollama.version(http)


def test_an_unexpected_answer_raises(fake: FakeOllama, model_settings: ModelSettings) -> None:
    fake.reply("/api/tags", {"models": [{"name": "x"}]})  # no digest
    with ollama.client(model_settings) as http, pytest.raises(ollama.OllamaError):
        ollama.local_models(http)


@pytest.mark.parametrize(
    ("text", "parsed"),
    [("0.40.21", (0, 40, 21)), ("v0.31.2", (0, 31, 2)), ("0.40.22-rc1", (0, 40, 22)), ("", ())],
)
def test_versions_compare_as_numbers(text: str, parsed: tuple[int, ...]) -> None:
    assert ollama.parse_version(text) == parsed
    assert (ollama.parse_version("0.9.0") < ollama.MINIMUM_VERSION) is True


def test_unload_waits_until_the_model_is_gone(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    fake.loaded["a:1b"] = 16384
    with ollama.client(model_settings) as http:
        ollama.unload(http, "a:1b")
    [call] = fake.calls("/api/generate")
    assert call.body == {"model": "a:1b", "keep_alive": 0}
    assert "a:1b" not in fake.loaded


def test_unload_gives_up_when_the_model_stays(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    fake.loaded["a:1b"] = 16384
    fake.reply("/api/generate", {"done": True})  # answers, but keeps it loaded
    with ollama.client(model_settings) as http, pytest.raises(ollama.OllamaError, match="still"):
        ollama.unload(http, "a:1b", wait=1.0)
