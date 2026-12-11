"""The stack's Ollama server through its native API: embeddings, checks and the bench.

CrewAI talks to Ollama on its own, through the OpenAI-compatible /v1 API (agents/llm.py).
Everything else goes through this module, with the same rules:

- the URL comes from the settings, which accept only this machine or the stack's own
  ``ollama`` service;
- proxy variables are ignored (``trust_env=False``): the server is never behind one, and
  a proxy would be a way out;
- any answer but 200 raises ``OllamaError``. For a prompt longer than the context, the
  chat models in models.json answer 400 rather than cut it, and /api/embed does too when
  asked with ``truncate: false``, so a 400 is a hard failure, never retried.
"""

import time
from typing import Any, Final

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from agents.settings import ModelSettings

# Ollama ignored the JSON schema of a request with thinking off before 0.31.2
# (ollama#14645). compose.yaml pins 0.40.21; this catches any other server.
MINIMUM_VERSION: Final = (0, 31, 2)


class OllamaError(RuntimeError):
    """The server could not be reached, or answered with an error."""


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore")


class LocalModel(_Answer):
    """A model on the server's disk (/api/tags)."""

    name: str
    digest: str
    size: int = 0


class LoadedModel(_Answer):
    """A model in the server's memory (/api/ps)."""

    name: str
    digest: str = ""
    # The context each slot was started with: num_ctx, after the model's own limit.
    context_length: int = 0
    size: int = 0


class _Version(_Answer):
    version: str


class _LocalModels(_Answer):
    models: list[LocalModel] = []


class _LoadedModels(_Answer):
    models: list[LoadedModel] = []


def client(settings: ModelSettings, *, timeout: float = 30.0) -> httpx.Client:
    """An HTTP client for the configured server. ``timeout`` bounds each read."""
    return httpx.Client(
        base_url=settings.agents_ollama_url,
        timeout=httpx.Timeout(timeout, connect=5.0),
        trust_env=False,
    )


def _error_text(response: httpx.Response) -> str:
    try:
        answer = response.json()
    except ValueError:
        return ""
    return str(answer.get("error", "")) if isinstance(answer, dict) else ""


def request(http: httpx.Client, method: str, path: str, body: object = None) -> Any:
    """One call. Returns the decoded JSON, or raises ``OllamaError``.

    The error names the call and Ollama's own message, which describes the failure and
    never repeats the input.
    """
    try:
        response = http.request(method, path, json=body)
    except httpx.HTTPError as error:
        raise OllamaError(f"{method} {path}: {type(error).__name__}: {error}") from error
    if response.status_code != 200:
        detail = _error_text(response)
        raise OllamaError(f"{method} {path}: HTTP {response.status_code} {detail}".rstrip())
    try:
        return response.json()
    except ValueError as error:
        raise OllamaError(f"{method} {path}: the answer is not JSON") from error


def _parse[T: BaseModel](model: type[T], answer: object, path: str) -> T:
    try:
        return model.model_validate(answer)
    except ValidationError as error:
        raise OllamaError(f"{path}: unexpected answer ({error.error_count()} problems)") from error


def version(http: httpx.Client) -> str:
    return _parse(_Version, request(http, "GET", "/api/version"), "/api/version").version


def parse_version(text: str) -> tuple[int, ...]:
    """``"0.40.21"`` as ``(0, 40, 21)``. A pre-release suffix is ignored."""
    numbers = []
    for part in text.strip().lstrip("v").split("-", 1)[0].split("."):
        if not part.isdigit():
            break
        numbers.append(int(part))
    return tuple(numbers)


def local_models(http: httpx.Client) -> list[LocalModel]:
    return _parse(_LocalModels, request(http, "GET", "/api/tags"), "/api/tags").models


def loaded_models(http: httpx.Client) -> list[LoadedModel]:
    return _parse(_LoadedModels, request(http, "GET", "/api/ps"), "/api/ps").models


def unload(http: httpx.Client, model: str, *, wait: float = 60.0) -> None:
    """Ask the server to drop ``model`` from memory, and wait until /api/ps agrees.

    The answer comes before the memory is free, so a bench that loads the next model at
    once could hold two large models for a moment.
    """
    request(http, "POST", "/api/generate", {"model": model, "keep_alive": 0})
    deadline = time.monotonic() + wait
    while any(loaded.name == model for loaded in loaded_models(http)):
        if time.monotonic() > deadline:
            raise OllamaError(f"{model} is still loaded {wait:.0f} s after the unload request")
        time.sleep(0.5)
