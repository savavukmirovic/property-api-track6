"""``python -m agents.preflight``: can the stack's Ollama serve Track 6 now, offline?

It asks the configured server, never the internet:

- the server answers, and is at least ``MINIMUM_VERSION``;
- the chat and embedding models in the settings are pinned in models.json, each for
  its role;
- each is on the server's disk with exactly the pinned manifest digest. A registry tag
  that moved, or a model pulled by hand, is refused.

It prints ``preflight: ready ...`` or ``preflight: setup incomplete: ...`` and exits 0 or
1. The smoke test runs it first, and the worker will run it before it takes a job.

``loaded_problems`` is the second half, for after a warm-up call: a model in memory runs
with the context it should (16384 tokens for chat, 2048 for embeddings). Only a loaded
model shows its context, so it cannot be part of the first half.
"""

import sys
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Final

import httpx

from agents import ollama
from agents.embed import EMBED_CONTEXT_LENGTH
from agents.llm import CONTEXT_LENGTH
from agents.model_pins import Pin, Role, load_pins
from agents.settings import ModelSettings

MISSING_HINT: Final = "make models-pull, online"


@dataclass(frozen=True)
class Problem:
    code: str
    detail: str

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}"


ROLES: Final[tuple[Role, ...]] = ("llm", "embedding")
# The corpus loader only embeds.
EMBEDDING_ONLY: Final[tuple[Role, ...]] = ("embedding",)


def _wanted(settings: ModelSettings, roles: Collection[Role] = ROLES) -> list[tuple[str, Role]]:
    configured: list[tuple[str, Role]] = [
        (settings.agents_llm_model, "llm"),
        (settings.agents_embed_model, "embedding"),
    ]
    return [(tag, role) for tag, role in configured if role in roles]


def check(
    settings: ModelSettings, http: httpx.Client, *, roles: Collection[Role] = ROLES
) -> list[Problem]:
    """Everything that stops the configured models from running. Empty when ready.

    ``roles`` narrows it to the models a process uses: the corpus loader only embeds.
    """
    pins = load_pins()
    problems = []
    wanted = _wanted(settings, roles)
    for tag, role in wanted:
        pin = pins.get(tag)
        if pin is None:
            problems.append(Problem("model_not_pinned", f"{tag} is not in agents/models.json"))
        elif pin.role != role:
            problems.append(Problem("model_wrong_role", f"{tag} is pinned as {pin.role}"))
    try:
        found = ollama.version(http)
        on_disk = {model.name: model.digest for model in ollama.local_models(http)}
    except ollama.OllamaError as error:
        problems.append(Problem("ollama_unreachable", str(error)))
        return problems
    if ollama.parse_version(found) < ollama.MINIMUM_VERSION:
        minimum = ".".join(map(str, ollama.MINIMUM_VERSION))
        problems.append(Problem("ollama_too_old", f"Ollama {found}; Track 6 needs {minimum}+"))
    for tag, _ in wanted:
        problems.extend(disk_problems(tag, pins.get(tag), on_disk))
    return problems


def judge_problems(settings: ModelSettings, http: httpx.Client) -> list[Problem]:
    """What stops the judge (``agents_judge_model``) from running; empty when it can. The
    judge is advice, so a problem here never stops the worker: the flow writes the report
    and says the findings were not judged (agents/crews/judge.py)."""
    tag = settings.agents_judge_model
    if not tag:
        return []
    pin = load_pins().get(tag)
    if pin is None:
        return [Problem("model_not_pinned", f"{tag} is not in agents/models.json")]
    if pin.role != "llm":
        return [Problem("model_wrong_role", f"{tag} is pinned as {pin.role}")]
    try:
        on_disk = {model.name: model.digest for model in ollama.local_models(http)}
    except ollama.OllamaError as error:
        return [Problem("ollama_unreachable", str(error))]
    return disk_problems(tag, pin, on_disk)


def disk_problems(tag: str, pin: Pin | None, on_disk: Mapping[str, str]) -> list[Problem]:
    """Whether ``tag`` is on the server's disk (``on_disk``: tag to digest) as pinned."""
    digest = on_disk.get(tag)
    if digest is None:
        return [Problem("model_missing", f"{tag} is not pulled ({MISSING_HINT})")]
    if pin is not None and digest != pin.hex:
        return [
            Problem(
                "model_digest_mismatch",
                f"{tag} on disk is {digest[:12]}, models.json pins {pin.hex[:12]}",
            )
        ]
    return []


def loaded_problems(settings: ModelSettings, http: httpx.Client) -> list[Problem]:
    """After both models have answered once: each runs with its intended context."""
    expected = {
        settings.agents_llm_model: CONTEXT_LENGTH,
        settings.agents_embed_model: EMBED_CONTEXT_LENGTH,
    }
    try:
        loaded = {model.name: model for model in ollama.loaded_models(http)}
    except ollama.OllamaError as error:
        return [Problem("ollama_unreachable", str(error))]
    problems = []
    for tag, length in expected.items():
        model = loaded.get(tag)
        if model is None:
            problems.append(Problem("model_not_loaded", f"{tag} is not in memory"))
        elif model.context_length != length:
            problems.append(
                Problem(
                    "context_length",
                    f"{tag} runs with {model.context_length} tokens of context, not {length}",
                )
            )
    return problems


def describe(settings: ModelSettings) -> str:
    pins = load_pins()
    return "; ".join(
        f"{tag}@{pins[tag].hex[:12]}" if tag in pins else tag for tag, _ in _wanted(settings)
    )


def main() -> int:
    settings = ModelSettings()
    with ollama.client(settings) as http:
        problems = check(settings, http)
    if problems:
        print(f"preflight: setup incomplete: {'; '.join(map(str, problems))}")
        return 1
    print(f"preflight: ready ({settings.agents_ollama_url}; {describe(settings)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
