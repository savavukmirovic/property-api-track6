"""The one place that builds a chat model, an agent or a crew for Track 6.

What it builds stays on the stack's Ollama server:

- The model is ``ollama/<tag>``, CrewAI's native provider: Ollama's OpenAI-compatible /v1
  API through the openai SDK, with no LiteLLM. ``base_url`` is always given, because
  without it CrewAI reads OLLAMA_HOST, the server's own bind address.
- Thinking is off through ``reasoning_effort="none"``, the one switch that reaches Ollama
  on /v1. A ``think=`` argument breaks every call, and ``extra_body`` is dropped.
- The context is set on the server (OLLAMA_CONTEXT_LENGTH in compose.yaml), since /v1
  cannot send ``num_ctx``. ``context_window_size`` only tells CrewAI the size, so that
  its own budget matches the server's; ``agents.preflight`` checks the server's.
- Retries are off in the SDK and in the agent. A failed call costs one timeout, and the
  caller decides what it means.
- Structured answers come from ``Task.output_pydantic``, which reaches Ollama as a JSON
  schema (constrained decoding) and keeps ``null``. Never ``response_format`` on the LLM,
  which drops ``null`` from the schema, and never ``output_json``, which goes through
  instructor's tool mode with neither the seed nor the thinking switch.
- Agents get no tools, memory, knowledge, planning or delegation. Crews get the same, and
  an explicit Ollama embedder that nothing builds while memory and knowledge are off: if
  memory were ever turned on, building it would need chromadb, which is not installed,
  so it fails loudly instead of falling back to OpenAI's embedder.

``local_crew`` checks all of this when it builds a crew (``crew_problems``), and the tests
hold a crew built any other way to the same list.

``experimental_hierarchical_crew`` builds the one crew that is not sequential: a manager
that delegates to the matcher and the drafter. It exists for ``make eval-hierarchical``
only, which measures it against the production Flow; nothing under agents/flows,
agents/crews or agents/worker.py may import it (a test holds that). It keeps every other
rule: local models only, no memory, knowledge, planning or tracing, coworkers that
neither delegate nor retry.

``read_page_image`` is the one model call that is not a crew: a vision model reads a
scanned page image for the OCR escalation. /v1 cannot send an image with a seed and
``num_predict``, so it goes through Ollama's native /api/chat (agents/ollama.py), to the
same server, with thinking off, temperature 0 and a seed.
"""

import base64
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

import httpx
from crewai import LLM, Agent, Crew, CrewOutput, Process, Task
from crewai.agents.agent_builder.base_agent import BaseAgent
from crewai.llms.base_llm import BaseLLM
from crewai.llms.providers.openai_compatible.completion import OpenAICompatibleCompletion
from crewai.rag.embeddings.providers.ollama.types import OllamaProviderSpec
from pydantic import BaseModel

from agents import ollama
from agents.settings import ModelSettings, is_cloud_model

PROVIDER: Final = "ollama"
# Equal to OLLAMA_CONTEXT_LENGTH on the ollama service (compose.yaml). With less, Ollama
# refuses a long prompt with HTTP 400; CrewAI would otherwise budget 8192 tokens for the
# qwen3.5 tags and 262144 for gemma4.
CONTEXT_LENGTH: Final = 16384
TEMPERATURE: Final = 0.1
# The answers are small JSON objects. This bounds a model that runs on.
MAX_OUTPUT_TOKENS: Final = 1024
# Ollama ignores the key; the SDK refuses to start without one.
API_KEY: Final = "ollama"


# The hierarchical manager's turns before it must answer: each is one model call.
MANAGER_MAX_ITER: Final = 8
# A page's text, read by a vision model. A dense page is about 3,000 characters, under
# 1,000 tokens; this bounds a model that runs on.
PAGE_OUTPUT_TOKENS: Final = 2048


class LocalOnlyError(RuntimeError):
    """A chat model, agent or crew that could reach beyond the stack's Ollama."""


def chat_model(
    settings: ModelSettings, *, seed: int, max_tokens: int = MAX_OUTPUT_TOKENS
) -> BaseLLM:
    """The chat model for one run. The seed is fixed when it is built."""
    llm = LLM(
        model=f"{PROVIDER}/{settings.agents_llm_model}",
        base_url=settings.agents_ollama_url,
        api_key=API_KEY,
        temperature=TEMPERATURE,
        seed=seed,
        presence_penalty=0.0,  # the qwen3.5 tags default to 1.5
        max_tokens=max_tokens,
        context_window_size=CONTEXT_LENGTH,
        timeout=settings.agents_llm_timeout,
        max_retries=0,
        reasoning_effort="none",
    )
    problems = llm_problems(llm, settings)
    if problems:
        raise LocalOnlyError("; ".join(problems))
    return llm


def crew_embedder(settings: ModelSettings) -> OllamaProviderSpec:
    """The embedder every crew names: the stack's Ollama, the configured model."""
    return {
        "provider": "ollama",
        "config": {"model_name": settings.agents_embed_model, "url": settings.agents_ollama_url},
    }


def local_agent(*, role: str, goal: str, backstory: str, llm: BaseLLM) -> Agent:
    """An agent that makes one call per task: no tools, no delegation, no retries."""
    return Agent(
        role=role,
        goal=goal,
        backstory=backstory,
        llm=llm,
        max_iter=2,
        max_retry_limit=0,
        allow_delegation=False,
        verbose=False,
    )


def local_crew(*, agents: Sequence[Agent], tasks: Sequence[Task], settings: ModelSettings) -> Crew:
    """A sequential crew with memory, knowledge, planning and tracing off."""
    crew = Crew(
        agents=list(agents),
        tasks=list(tasks),
        process=Process.sequential,
        memory=False,
        planning=False,
        tracing=False,
        share_crew=False,
        verbose=False,
        embedder=crew_embedder(settings),
    )
    problems = crew_problems(crew, settings)
    if problems:
        raise LocalOnlyError("; ".join(problems))
    return crew


def experimental_hierarchical_crew(
    *,
    manager: BaseLLM,
    agents: Sequence[Agent],
    tasks: Sequence[Task],
    settings: ModelSettings,
) -> Crew:
    """EVAL ONLY: a hierarchical crew whose manager, on ``manager``, delegates
    ``tasks`` to ``agents``. Production stays on the sequential crews and the Flow."""
    boss = Agent(
        role="Due diligence lead",
        goal="Get each part of the task done by the coworker suited to it, then give the answer.",
        backstory=(
            "You lead a matcher of NYC code sections and a drafter of corrective actions. "
            "You delegate; you do not match or draft yourself."
        ),
        llm=manager,
        allow_delegation=True,
        max_iter=MANAGER_MAX_ITER,
        max_retry_limit=0,
        verbose=False,
    )
    crew = Crew(
        agents=list(agents),
        tasks=list(tasks),
        process=Process.hierarchical,
        manager_agent=boss,
        memory=False,
        planning=False,
        tracing=False,
        share_crew=False,
        verbose=False,
        embedder=crew_embedder(settings),
    )
    problems = hierarchical_crew_problems(crew, settings)
    if problems:
        raise LocalOnlyError("; ".join(problems))
    return crew


def hierarchical_crew_problems(crew: Crew, settings: ModelSettings) -> list[str]:
    """``crew_problems`` for the eval's hierarchical crew: the process and its manager
    are allowed, and the manager is held to the chat model's rules."""
    allowed = ("the process is not sequential", "manager_llm is set")
    problems = [
        problem for problem in crew_problems(crew, settings) if not problem.startswith(allowed)
    ]
    if crew.process != Process.hierarchical:
        problems.append("the process is not hierarchical")
    boss = crew.manager_agent
    if not isinstance(boss, Agent):
        problems.append("there is no manager agent")
    else:
        problems.extend(f"manager: {p}" for p in llm_problems(boss.llm, settings))
        if boss.max_iter > MANAGER_MAX_ITER:
            problems.append(f"manager: more than {MANAGER_MAX_ITER} turns")
        if boss.memory or boss.knowledge_sources or boss.planning:
            problems.append("manager: memory, knowledge or planning is on")
    return problems


def kickoff(crew: Crew, inputs: dict[str, Any] | None = None) -> CrewOutput:
    """``crew.kickoff``, for a crew that does not stream: none built here does."""
    result = crew.kickoff(inputs=inputs)
    if not isinstance(result, CrewOutput):
        raise LocalOnlyError("the crew streamed its output; local crews never stream")
    return result


def llm_problems(llm: object, settings: ModelSettings) -> list[str]:
    """How ``llm`` differs from what ``chat_model`` builds. Empty when it does not."""
    if not isinstance(llm, OpenAICompatibleCompletion):
        return [f"the LLM is a {type(llm).__name__}, not CrewAI's native Ollama provider"]
    wanted: dict[str, object] = {
        "provider": PROVIDER,
        "model": settings.agents_llm_model,
        "base_url": f"{settings.agents_ollama_url}/v1",
        "is_litellm": False,
        "api": "completions",
        "stream": False,
        "reasoning_effort": "none",
        "response_format": None,
        "max_retries": 0,
        "context_window_size": CONTEXT_LENGTH,
        "temperature": TEMPERATURE,
        "presence_penalty": 0.0,
    }
    problems = [
        f"{name} is {getattr(llm, name)!r}, expected {value!r}"
        for name, value in wanted.items()
        if getattr(llm, name) != value
    ]
    if llm.additional_params:
        names = ", ".join(sorted(llm.additional_params))
        problems.append(f"extra parameters ({names}): /v1 ignores or refuses them")
    return problems


def _value(model: BaseModel, name: str) -> object:
    """A field's value, without the warning that reading a deprecated field gives."""
    return model.__dict__.get(name)


def agent_problems(agent: BaseAgent, settings: ModelSettings) -> list[str]:
    if not isinstance(agent, Agent):
        return [f"it is a {type(agent).__name__}, not the Agent that local_agent builds"]
    problems = llm_problems(agent.llm, settings)
    if agent.tools:
        problems.append("it has tools: one more call per task, through Ollama's tool path")
    if agent.allow_delegation:
        problems.append("it may delegate")
    if agent.max_retry_limit != 0:
        problems.append("it retries a failed task; the caller decides that")
    if agent.memory or agent.knowledge_sources or agent.knowledge is not None:
        problems.append("it has memory or knowledge, which embed outside the stack")
    if agent.planning or _value(agent, "reasoning"):
        problems.append("it plans or reasons: more calls per task")
    if agent.apps or agent.mcps or agent.from_repository:
        problems.append("it reaches a platform app, an MCP server or the CrewAI repository")
    if _value(agent, "allow_code_execution"):
        problems.append("it may execute code")
    if _value(agent, "function_calling_llm") is not None:
        problems.append("it has a second model for tool calls")
    return problems


def crew_problems(crew: Crew, settings: ModelSettings) -> list[str]:
    """Everything that would let ``crew`` reach beyond the stack's Ollama, or call it more."""
    problems = []
    if crew.memory:
        problems.append("memory is on: it embeds with OpenAI unless chromadb is installed")
    if crew.knowledge_sources or crew.knowledge is not None:
        problems.append("knowledge is on: it embeds with OpenAI")
    if crew.planning:
        problems.append("planning is on: one more call per kickoff")
    if crew.tracing is not False:
        problems.append("tracing is not off")
    if crew.share_crew:
        problems.append("share_crew sends the crew to CrewAI")
    if crew.embedder != crew_embedder(settings):
        problems.append("the embedder is not the stack's Ollama embedder")
    if crew.process != Process.sequential:
        problems.append("the process is not sequential: a manager makes more calls")
    for role in ("manager_llm", "planning_llm", "chat_llm", "function_calling_llm"):
        if _value(crew, role) is not None:
            problems.append(f"{role} is set")
    for agent in crew.agents:
        problems.extend(f"agent {agent.role!r}: {p}" for p in agent_problems(agent, settings))
    for index, task in enumerate(crew.tasks):
        if task.output_json is not None:
            problems.append(f"task {index}: output_json; use output_pydantic")
        if task.tools:
            problems.append(f"task {index}: it has tools")
    return problems


@dataclass(frozen=True, slots=True)
class PageReading:
    """What a vision model read on one page image."""

    text: str
    prompt_tokens: int
    output_tokens: int
    seconds: float


class PageReadError(RuntimeError):
    """The vision model gave no usable reading of the page."""


def read_page_image(
    http: httpx.Client, model: str, image: bytes, *, prompt: str, seed: int
) -> PageReading:
    """One page image read by ``model`` on the stack's Ollama (``ollama.client``).

    Raises ``PageReadError`` when the answer is empty or was cut at the output limit,
    and ``ollama.OllamaError`` when the call fails.
    """
    if not model or is_cloud_model(model):
        raise LocalOnlyError(f"{model or 'no model'} is not a local vision model")
    started = time.monotonic()
    answer = ollama.request(
        http,
        "POST",
        "/api/chat",
        {
            "model": model,
            "messages": [
                {"role": "user", "content": prompt, "images": [base64.b64encode(image).decode()]}
            ],
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "seed": seed, "num_predict": PAGE_OUTPUT_TOKENS},
        },
    )
    seconds = time.monotonic() - started
    message = answer.get("message") if isinstance(answer, dict) else None
    text = message.get("content") if isinstance(message, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise PageReadError("the model read no text")
    if answer.get("done_reason") == "length":
        raise PageReadError(f"the reading was cut at {PAGE_OUTPUT_TOKENS} tokens")
    return PageReading(
        text=text.strip(),
        prompt_tokens=int(answer.get("prompt_eval_count") or 0),
        output_tokens=int(answer.get("eval_count") or 0),
        seconds=seconds,
    )
