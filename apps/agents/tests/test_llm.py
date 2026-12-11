"""The factory's chat model, agents and crews call the stack's Ollama once, as designed.

A fake Ollama on loopback stands in for the server: these tests check what goes on the
wire, and what a crew built any other way would do instead.
"""

from typing import Literal

import pytest
from crewai import LLM, Agent, Crew, Task
from crewai.tools import tool
from pydantic import BaseModel

from agents import llm as factory
from agents import local_only
from agents.settings import ModelSettings
from tests.fake_ollama import FakeOllama, chat_completion


class Verdict(BaseModel):
    colour: Literal["red", "green", "blue"] | None
    reason: str


def one_task_crew(settings: ModelSettings, seed: int = 7) -> Crew:
    agent = factory.local_agent(
        role="Colour judge",
        goal="Name a colour",
        backstory="You answer in one word.",
        llm=factory.chat_model(settings, seed=seed),
    )
    task = Task(
        description="What colour is a clear daytime sky?",
        expected_output="The colour, and why.",
        agent=agent,
        output_pydantic=Verdict,
    )
    return factory.local_crew(agents=[agent], tasks=[task], settings=settings)


def test_the_chat_model_is_crewais_native_ollama_provider(model_settings: ModelSettings) -> None:
    llm = factory.chat_model(model_settings, seed=11)
    assert type(llm).__name__ == "OpenAICompatibleCompletion"
    assert llm.provider == "ollama"
    assert llm.base_url == f"{model_settings.agents_ollama_url}/v1"
    assert llm.model == model_settings.agents_llm_model
    assert llm.seed == 11
    assert llm.additional_params == {}
    assert factory.llm_problems(llm, model_settings) == []


def test_a_crew_names_the_ollama_embedder_and_keeps_it_after_validation(
    model_settings: ModelSettings,
) -> None:
    crew = one_task_crew(model_settings)
    # CrewAI drops keys it does not know without a word: compare after construction.
    assert crew.embedder == {
        "provider": "ollama",
        "config": {
            "model_name": model_settings.agents_embed_model,
            "url": model_settings.agents_ollama_url,
        },
    }
    assert crew.memory is False
    assert crew.planning is False
    assert crew.tracing is False
    assert factory.crew_problems(crew, model_settings) == []


def test_one_kickoff_is_one_request_shaped_for_ollama(
    fake: FakeOllama, model_settings: ModelSettings, capfd: pytest.CaptureFixture[str]
) -> None:
    fake.reply("/v1/chat/completions", chat_completion('{"colour": "blue", "reason": "Air."}'))
    result = factory.kickoff(one_task_crew(model_settings, seed=42))

    assert isinstance(result.pydantic, Verdict)
    assert result.pydantic.colour == "blue"
    [call] = fake.calls("/v1/chat/completions")
    body = call.body
    assert body["model"] == model_settings.agents_llm_model
    assert body["temperature"] == factory.TEMPERATURE
    assert body["seed"] == 42
    assert body["presence_penalty"] == 0.0
    assert body["max_tokens"] == factory.MAX_OUTPUT_TOKENS
    assert body["reasoning_effort"] == "none"
    assert body["response_format"]["type"] == "json_schema"
    schema = body["response_format"]["json_schema"]["schema"]
    assert set(schema["properties"]) == {"colour", "reason"}
    for absent in ("think", "options", "num_ctx", "format", "tools"):
        assert absent not in body
    assert body.get("stream", False) is False
    assert call.headers.get("Authorization") == "Bearer ollama"
    assert fake.calls("/v1/embeddings") == []  # the embedder is named, never built
    assert local_only.MARKER not in capfd.readouterr().err


def test_null_survives_the_schema(fake: FakeOllama, model_settings: ModelSettings) -> None:
    fake.reply("/v1/chat/completions", chat_completion('{"colour": null, "reason": "Night."}'))
    result = factory.kickoff(one_task_crew(model_settings))
    assert isinstance(result.pydantic, Verdict)
    assert result.pydantic.colour is None
    schema = fake.calls("/v1/chat/completions")[0].body["response_format"]["json_schema"]
    assert {"type": "null"} in schema["schema"]["properties"]["colour"]["anyOf"]


def test_a_refused_prompt_fails_once_without_a_retry(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    too_long = "the prompt is longer than the context length currently available to the model"
    fake.reply("/v1/chat/completions", {"error": {"message": too_long}}, status=400)
    with pytest.raises(Exception):  # noqa: B017 - CrewAI wraps the SDK's error its own way
        factory.kickoff(one_task_crew(model_settings))
    assert len(fake.calls("/v1/chat/completions")) == 1


def test_an_answer_cut_at_the_token_limit_is_not_used(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    cut = chat_completion('{"colour": "blue", "rea', finish_reason="length")
    fake.reply("/v1/chat/completions", cut)
    with pytest.raises(Exception):  # noqa: B017 - the SDK refuses a "length" finish
        factory.kickoff(one_task_crew(model_settings))
    assert len(fake.calls("/v1/chat/completions")) == 1


def test_the_request_has_no_hosted_headers(fake: FakeOllama, model_settings: ModelSettings) -> None:
    fake.reply("/v1/chat/completions", chat_completion('{"colour": "red", "reason": "r"}'))
    factory.kickoff(one_task_crew(model_settings))
    headers = {k.lower() for k in fake.calls("/v1/chat/completions")[0].headers}
    assert not headers & {"openai-organization", "openai-project"}


def test_a_model_built_any_other_way_is_flagged(model_settings: ModelSettings) -> None:
    tag = model_settings.agents_llm_model
    url = model_settings.agents_ollama_url
    by_name = LLM(model=f"ollama/{tag}")  # base_url from OLLAMA_HOST, or localhost
    assert any("base_url" in p for p in factory.llm_problems(by_name, model_settings))

    thinking = LLM(model=f"ollama/{tag}", base_url=url, think=False)
    problems = factory.llm_problems(thinking, model_settings)
    assert any("extra parameters (think)" in p for p in problems)

    defaults = LLM(model=f"ollama/{tag}", base_url=url)
    problems = factory.llm_problems(defaults, model_settings)
    assert any(p.startswith("max_retries") for p in problems)
    assert any(p.startswith("reasoning_effort") for p in problems)
    assert any(p.startswith("context_window_size") for p in problems)


def test_a_crew_built_any_other_way_is_flagged(model_settings: ModelSettings) -> None:
    @tool("lookup")
    def lookup(query: str) -> str:
        """Looks something up."""
        return query

    good = factory.chat_model(model_settings, seed=1)
    defaults = Agent(role="Default", goal="g", backstory="b")  # no llm: OpenAI's default
    tooled = Agent(role="Tooled", goal="g", backstory="b", llm=good, tools=[lookup])
    task = Task(description="d", expected_output="e", agent=defaults)
    crew = Crew(agents=[defaults, tooled], tasks=[task], planning=True)

    problems = factory.crew_problems(crew, model_settings)
    assert "the embedder is not the stack's Ollama embedder" in problems
    assert "planning is on: one more call per kickoff" in problems
    assert "tracing is not off" in problems
    assert any(p.startswith("agent 'Default': the LLM is a") for p in problems)
    assert any(p.startswith("agent 'Tooled': it has tools") for p in problems)
    assert any(p.startswith("agent 'Default': it retries") for p in problems)


def test_local_crew_refuses_what_crew_problems_finds(model_settings: ModelSettings) -> None:
    tag = model_settings.agents_llm_model
    stray = Agent(role="Stray", goal="g", backstory="b", llm=LLM(model=f"ollama/{tag}"))
    task = Task(description="d", expected_output="e", agent=stray)
    with pytest.raises(factory.LocalOnlyError, match="agent 'Stray'"):
        factory.local_crew(agents=[stray], tasks=[task], settings=model_settings)
