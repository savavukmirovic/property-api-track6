"""The guardrail loop: ask, check, and ask again, at most ``MAX_ATTEMPTS`` times.

Each attempt builds its crew afresh (agents/llm.py), with the run's seed moved by the
attempt's number, so that a retry is not the same call again. The answer goes through
the checks for its step (agents/checks.py). Every attempt is one line of the run's trace
(``corrective_action_run_steps``): the model, the prompt's hash, the raw answer, the
verdict and the refusal's code. A refused answer never goes further than the trace.

An answer that is not in the task's structure (prose instead of JSON) is refused as
``no_structured_output`` and asked again. A call that fails (Ollama down, a timeout) is
recorded and raised as ``ModelCallError``: the run fails, rather than calling the
violation unanswerable.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from crewai import CrewOutput
from pydantic import ValidationError

from agents.checks import CheckError, Refusal
from agents.models import ViolationRef
from agents.prompts import prompt_hash
from agents.report_store import RunStep

MAX_ATTEMPTS: Final = 3
# Added to the run's seed for each retry: a prime, so that attempts never share a seed.
SEED_STEP: Final = 7919
# The longest raw answer the trace keeps; an answer is a small JSON object.
RAW_LIMIT: Final = 20_000


class ModelCallError(RuntimeError):
    """A call to the model failed: no answer to check."""


@dataclass(frozen=True, slots=True)
class Ask:
    """One attempt's call: the prompt it sends, and how to send it."""

    prompt: str
    send: Callable[[], CrewOutput]


Record = Callable[[RunStep], None]
# What a deadline is measured on: the flow's clock (``Job.clock``), so that the deadline it
# sets and the one checked here are on the same clock.
Clock = Callable[[], float]


def attempt_seed(seed: int, attempt: int) -> int:
    """The seed for ``attempt`` (from 1) of a run seeded ``seed``."""
    return (seed + SEED_STEP * (attempt - 1)) % 2**31


def guarded[T](
    *,
    step: str,
    violation: ViolationRef,
    model: str,
    ask: Callable[[int, Refusal | None], Ask],
    check: Callable[[CrewOutput], T],
    record: Record,
    deadline: float | None = None,
    clock: Clock = time.monotonic,
) -> T | None:
    """The first answer the checks pass, or None once ``MAX_ATTEMPTS`` are refused or
    ``deadline`` (a ``clock()`` value) passes. ``ask(attempt, last_refusal)`` builds an
    attempt's call. Durations in the trace stay on ``time.monotonic()``."""
    refusal: Refusal | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if deadline is not None and clock() >= deadline:
            return None
        call = ask(attempt, refusal)
        started = time.monotonic()
        try:
            output = call.send()
        except ValidationError as error:
            # The answer came, but not in the task's structure: CrewAI parses it with the
            # model's schema and raises, rather than leaving ``result.pydantic`` empty.
            refusal = Refusal.NO_STRUCTURED_OUTPUT
            record(
                RunStep(
                    step=step,
                    verdict="rejected",
                    violation=violation,
                    attempt=attempt,
                    model=model,
                    prompt_hash=prompt_hash(call.prompt),
                    raw_output=_unparsed(error),
                    reason=refusal.value,
                    duration_ms=_ms(started),
                )
            )
            continue
        except Exception as error:
            record(
                RunStep(
                    step=step,
                    verdict="error",
                    violation=violation,
                    attempt=attempt,
                    model=model,
                    prompt_hash=prompt_hash(call.prompt),
                    reason="model_call_failed",
                    duration_ms=_ms(started),
                )
            )
            raise ModelCallError(f"{step}: {type(error).__name__}") from error
        raw = (output.raw or "")[:RAW_LIMIT]
        try:
            answer = check(output)
        except CheckError as error:
            refusal = error.refusal
            record(
                RunStep(
                    step=step,
                    verdict="rejected",
                    violation=violation,
                    attempt=attempt,
                    model=model,
                    prompt_hash=prompt_hash(call.prompt),
                    raw_output=raw,
                    reason=refusal.value,
                    duration_ms=_ms(started),
                    eval_count=_tokens(output),
                )
            )
            continue
        record(
            RunStep(
                step=step,
                verdict="accepted",
                violation=violation,
                attempt=attempt,
                model=model,
                prompt_hash=prompt_hash(call.prompt),
                raw_output=raw,
                duration_ms=_ms(started),
                eval_count=_tokens(output),
            )
        )
        return answer
    return None


def _unparsed(error: ValidationError) -> str | None:
    """The answer a structure refused, as the error quotes it."""
    for problem in error.errors():
        value = problem.get("input")
        if isinstance(value, str):
            return value[:RAW_LIMIT]
    return None


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _tokens(output: CrewOutput) -> int | None:
    usage = output.token_usage
    count = getattr(usage, "completion_tokens", None) if usage is not None else None
    return int(count) if isinstance(count, int) else None
