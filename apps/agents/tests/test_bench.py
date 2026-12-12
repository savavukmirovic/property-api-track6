"""The bench sends the production options, counts honestly, and keeps models apart."""

import pytest

from agents import bench, ollama
from agents.llm import CONTEXT_LENGTH, TEMPERATURE
from agents.settings import ModelSettings
from tests.fake_ollama import FakeOllama, native_chat


def test_the_prompt_is_matcher_sized_and_never_cached() -> None:
    first, second = bench.synthetic_prompt("a"), bench.synthetic_prompt("b")
    text = "".join(m["content"] for m in first.messages)
    assert 8_000 <= len(text) <= 14_000  # about 2,500 tokens at 4 characters a token
    assert first.messages[0]["content"] != second.messages[0]["content"]
    assert first.messages[1:] == second.messages[1:]
    assert first.keys == [f"BENCH 1-{n}" for n in range(101, 106)]


def test_a_call_carries_the_production_options() -> None:
    prompt = bench.synthetic_prompt("x")
    body = bench.chat_body("m:1b", prompt, threads=8)
    options = body["options"]
    assert isinstance(options, dict)
    assert options["num_ctx"] == CONTEXT_LENGTH
    assert options["temperature"] == TEMPERATURE
    assert options["num_thread"] == 8
    assert body["think"] is False
    assert body["stream"] is False
    assert body["format"] == bench.BenchAnswer.model_json_schema()
    default = bench.chat_body("m:1b", prompt, threads=None)["options"]
    assert isinstance(default, dict)
    assert "num_thread" not in default


@pytest.mark.parametrize(
    ("content", "done_reason", "parsed", "valid"),
    [
        ('{"code_section": "BENCH 1-103"}', "stop", True, True),
        ('{"code_section": null}', "stop", True, True),
        ('{"code_section": "AC 27-2005"}', "stop", True, False),  # not offered
        ("The stairway section applies.", "stop", False, False),
        ('{"code_section": "BENCH 1-103"}', "length", False, False),
    ],
)
def test_parse_and_validity_are_counted_apart(
    fake: FakeOllama,
    model_settings: ModelSettings,
    content: str,
    done_reason: str,
    parsed: bool,
    valid: bool,
) -> None:
    fake.reply("/api/chat", native_chat(content, done_reason=done_reason))
    with ollama.client(model_settings) as http:
        sample = bench.measure(http, "m:1b", bench.synthetic_prompt("x"), None)
    assert (sample.parsed, sample.valid) == (parsed, valid)
    assert sample.seconds == pytest.approx(2.5)  # total minus load
    assert sample.prompt_per_second == pytest.approx(1250.0)


def test_a_run_warms_up_each_thread_count_and_unloads_at_the_end(
    fake: FakeOllama,
    model_settings: ModelSettings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tag = model_settings.agents_llm_model
    fake.pull_pinned(tag)
    monkeypatch.setenv("AGENTS_OLLAMA_URL", fake.url)
    assert bench.main(["--models", tag, "--threads", "default,6", "--runs", "2"]) == 0

    calls = fake.calls("/api/chat")
    assert len(calls) == 2 * (1 + 2)  # per thread count: a warm-up, then the runs
    threads = [c.body["options"].get("num_thread") for c in calls]
    assert threads == [None, None, None, 6, 6, 6]
    assert [c.body["model"] for c in fake.calls("/api/generate")] == [tag]
    assert tag not in fake.loaded
    printed = capsys.readouterr().out
    assert printed.count("bench-json: ") == 2


def test_an_unpinned_or_missing_model_stops_the_bench(
    fake: FakeOllama,
    model_settings: ModelSettings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("AGENTS_OLLAMA_URL", fake.url)
    assert bench.main(["--models", "llama3:8b", model_settings.agents_llm_model]) == 1
    printed = capsys.readouterr().out
    assert "llama3:8b is not pinned as a chat model" in printed
    assert "model_missing" in printed
    assert fake.calls("/api/chat") == []


def test_a_failing_call_is_reported_and_the_bench_goes_on(
    fake: FakeOllama,
    model_settings: ModelSettings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tag = model_settings.agents_llm_model
    fake.pull_pinned(tag)
    monkeypatch.setenv("AGENTS_OLLAMA_URL", fake.url)
    fake.reply("/api/chat", {"error": "the prompt is longer than the context length"}, 400)
    assert bench.main(["--models", tag, "--threads", "default,8", "--runs", "1"]) == 1
    printed = capsys.readouterr().out
    assert "error: POST /api/chat: HTTP 400" in printed
    assert len(fake.calls("/api/chat")) == 1 + 2  # the failed warm-up, then 8 threads


@pytest.mark.parametrize("threads", ["0", "six", "default,-2"])
def test_bad_thread_counts_are_refused(threads: str, model_settings: ModelSettings) -> None:
    with pytest.raises(SystemExit):
        bench.parse_args(["--threads", threads], model_settings)
