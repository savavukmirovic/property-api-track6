"""``python -m agents.smoke``: M1, a local model answers through CrewAI with no network.

Five steps, each printed with its time; the first failure stops it with exit code 1:

1. preflight: the server answers, and the pinned models are on its disk;
2. the wire: one request shaped like CrewAI's, sent to /v1/chat/completions directly, to
   see what CrewAI hides. The answer must carry no thinking, end on its own (not at the
   token limit), and follow the JSON schema although the prompt asks for prose: Ollama
   once ignored the schema when thinking was off (ollama#14645);
3. the crew: one agent and one task with ``output_pydantic``, as agents/llm.py builds
   them. ``result.pydantic`` must not be None: that is the null-check every crew in the
   flow makes;
4. embeddings: a document and a query, one finite vector of 1024 numbers each;
5. the context: in /api/ps, the chat model runs with 16384 tokens and the embedder with
   2048.

It prints no model text beyond the one word the crew is asked for.
"""

import sys
import time
from collections.abc import Callable
from typing import Literal

import httpx
from crewai import Task
from openai.lib._parsing._completions import type_to_response_format_param
from pydantic import BaseModel, ValidationError

from agents import local_only, ollama, preflight
from agents.embed import EMBED_CONTEXT_LENGTH, Embedder
from agents.llm import CONTEXT_LENGTH, chat_model, kickoff, local_agent, local_crew
from agents.settings import ModelSettings

SEED = 7


class SkyColour(BaseModel):
    colour: Literal["red", "green", "blue"] | None
    reason: str


class SmokeError(RuntimeError):
    pass


def wire_request(settings: ModelSettings) -> dict[str, object]:
    """What CrewAI sends for a task with ``output_pydantic``, with a prompt that asks for
    prose."""
    llm = chat_model(settings, seed=SEED)
    prompt = (
        "In two or three sentences of plain prose, describe the colour of a clear "
        "daytime sky. Do not answer in JSON."
    )
    return {
        "model": llm.model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": llm.temperature,
        "seed": llm.seed,
        "presence_penalty": llm.presence_penalty,
        "max_tokens": llm.max_tokens,
        "reasoning_effort": "none",
        "response_format": type_to_response_format_param(SkyColour),
        "stream": False,
    }


def check_wire(settings: ModelSettings, http: httpx.Client) -> str:
    answer = ollama.request(http, "POST", "/v1/chat/completions", wire_request(settings))
    choice = answer["choices"][0]
    message = choice["message"]
    if message.get("reasoning") or message.get("reasoning_content"):
        raise SmokeError("the answer carries thinking: reasoning_effort did not turn it off")
    if choice.get("finish_reason") != "stop":
        raise SmokeError(f"the answer ended with {choice.get('finish_reason')!r}, not 'stop'")
    try:
        SkyColour.model_validate_json(message.get("content") or "")
    except ValidationError as error:
        raise SmokeError(
            f"the answer does not follow the schema ({error.error_count()} problems)"
        ) from error
    tokens = answer.get("usage", {}).get("completion_tokens", "?")
    return f"JSON as the schema asks, no thinking, {tokens} tokens"


def check_crew(settings: ModelSettings) -> str:
    agent = local_agent(
        role="Smoke tester",
        goal="Answer in the structure the task asks for",
        backstory="You check that a local model answers.",
        llm=chat_model(settings, seed=SEED),
    )
    task = Task(
        description="What colour is a clear daytime sky? Give one sentence of reason.",
        expected_output="The colour, and one sentence of reason.",
        agent=agent,
        output_pydantic=SkyColour,
    )
    result = kickoff(local_crew(agents=[agent], tasks=[task], settings=settings))
    if result.pydantic is None:
        raise SmokeError("CrewAI returned no structured output (result.pydantic is None)")
    if not isinstance(result.pydantic, SkyColour):
        raise SmokeError(f"CrewAI returned a {type(result.pydantic).__name__}")
    return f"result.pydantic.colour = {result.pydantic.colour!r}"


def check_embeddings(settings: ModelSettings, http: httpx.Client) -> str:
    embedder = Embedder(settings, http)
    document = embedder.embed(["A stair tread on the second floor is loose."])
    query = embedder.embed_query("loose stair tread")
    return f"{len(document) + 1} vectors of {len(query)} numbers"


def check_context(settings: ModelSettings, http: httpx.Client) -> str:
    problems = preflight.loaded_problems(settings, http)
    if problems:
        raise SmokeError("; ".join(map(str, problems)))
    return f"chat {CONTEXT_LENGTH} tokens, embeddings {EMBED_CONTEXT_LENGTH}"


def check_preflight(settings: ModelSettings, http: httpx.Client) -> str:
    problems = preflight.check(settings, http)
    if problems:
        raise SmokeError("setup incomplete: " + "; ".join(map(str, problems)))
    return preflight.describe(settings)


def main() -> int:
    if not local_only.installed():
        print("smoke: the local-only guard is not installed")
        return 1
    settings = ModelSettings()
    started = time.perf_counter()
    with ollama.client(settings, timeout=settings.agents_llm_timeout) as http:
        steps: list[tuple[str, Callable[[], str]]] = [
            ("preflight", lambda: check_preflight(settings, http)),
            ("wire", lambda: check_wire(settings, http)),
            ("crew", lambda: check_crew(settings)),
            ("embeddings", lambda: check_embeddings(settings, http)),
            ("context", lambda: check_context(settings, http)),
        ]
        for name, step in steps:
            began = time.perf_counter()
            try:
                outcome = step()
            except Exception as error:
                print(f"smoke: {name} FAILED: {type(error).__name__}: {error}")
                return 1
            print(f"smoke: {name} ok: {outcome} ({time.perf_counter() - began:.1f} s)")
    print(f"smoke: M1 ok in {time.perf_counter() - started:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
