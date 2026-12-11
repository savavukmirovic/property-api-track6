"""``python -m agents.bench``: bench part 1 (D6), what one chat call costs on this machine.

For each model and thread count it sends the same made-up, matcher-sized prompt (about
2,500 tokens: five candidate sections and a violation) to Ollama's native /api/chat,
with the production options (context 16384, temperature 0.1, thinking off, a JSON
schema), and reports:

- seconds per call, without the model load;
- prompt and output speed, in tokens per second;
- the parse rate: answers that fit the schema, and of those, answers that name one of
  the offered sections or null, as the matcher must;
- the 1-minute load average before and after, since a busy machine skews everything.

A thread count goes in ``options.num_thread``, which only /api/chat can send (CrewAI's
/v1 cannot); ``default`` sends none, which is what the worker runs with. A new thread
count starts a new runner, so the first call of each is a warm-up that is not counted.
Each call's first line names the run, so no call reuses the previous one's prompt cache.
After each model the bench unloads it and waits until /api/ps no longer lists it, so two
large models are never in memory together. Nothing retries.

The prompt is made up here. The bench reads no deed, no corpus and no database.
Run it with ``make agents-bench``, alone on the machine, plugged in.
"""

import argparse
import json
import statistics
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Final

import httpx
from pydantic import BaseModel, ValidationError

from agents import ollama, preflight
from agents.llm import CONTEXT_LENGTH, MAX_OUTPUT_TOKENS, TEMPERATURE
from agents.model_pins import load_pins
from agents.settings import ModelSettings

THREADS: Final = "default,6,8,14"
RUNS: Final = 3
SEED: Final = 20261211

_PARTS: Final = (
    "stairway",
    "handrail",
    "window guard",
    "smoke alarm",
    "boiler",
    "roof drain",
    "fire escape",
    "entrance door",
)
_DUTIES: Final = (
    "keep every {part} in good repair and free of loose or broken parts",
    "replace a {part} that is missing, cracked or worn through",
    "inspect each {part} at least once in every calendar year",
    "correct a defect in a {part} within thirty days after notice of it",
    "keep a written record of each repair made to a {part}",
    "post a notice near each {part} that tells occupants how to report a defect",
    "use materials for a {part} that meet the standards in force when it is installed",
    "make sure that no {part} is blocked, locked or removed while the building is occupied",
)


class BenchAnswer(BaseModel):
    """The matcher's answer: a section key from the list, or null."""

    code_section: str | None


@dataclass(frozen=True)
class Prompt:
    messages: list[dict[str, str]]
    keys: list[str]


def section_key(index: int) -> str:
    return f"BENCH 1-{101 + index}"


def section_text(index: int) -> str:
    part = _PARTS[index % len(_PARTS)]
    clauses = []
    for number, duty in enumerate(_DUTIES):
        letter = chr(ord("a") + number)
        clauses.append(
            f"({letter}) The owner of a multiple dwelling shall {duty.format(part=part)}. "
            f"An owner who fails to do so within the time this section allows is liable "
            f"for each day the condition of the {part} continues after that time."
        )
    return f"{section_key(index)} Maintenance of the {part}.\n" + "\n".join(clauses)


def synthetic_prompt(run: str, candidates: int = 5) -> Prompt:
    """The bench's prompt. ``run`` starts the first line, so no two calls share a cache."""
    keys = [section_key(i) for i in range(candidates)]
    sections = "\n\n".join(section_text(i) for i in range(candidates))
    part = _PARTS[2 % len(_PARTS)]
    system = (
        f"Run {run}. You match a building violation to the code section it breaks. "
        "Answer with the key of one candidate section, or null when none of them applies."
    )
    user = (
        f"Candidate sections:\n\n{sections}\n\n"
        f"Violation: the owner failed to maintain the {part} of the rear apartment in "
        "good repair; it is loose and unsafe, and no record of a repair exists.\n\n"
        'Answer as JSON: {"code_section": "<key>"} or {"code_section": null}.'
    )
    return Prompt([{"role": "system", "content": system}, {"role": "user", "content": user}], keys)


def chat_body(model: str, prompt: Prompt, threads: int | None) -> dict[str, object]:
    options: dict[str, object] = {
        "num_ctx": CONTEXT_LENGTH,
        "temperature": TEMPERATURE,
        "seed": SEED,
        "presence_penalty": 0.0,
        "num_predict": MAX_OUTPUT_TOKENS,
    }
    if threads is not None:
        options["num_thread"] = threads
    return {
        "model": model,
        "messages": prompt.messages,
        "stream": False,
        "think": False,
        "format": BenchAnswer.model_json_schema(),
        "options": options,
    }


@dataclass(frozen=True)
class Sample:
    seconds: float  # total minus load
    prompt_tokens: int
    prompt_per_second: float
    output_tokens: int
    output_per_second: float
    parsed: bool
    valid: bool


def measure(http: httpx.Client, model: str, prompt: Prompt, threads: int | None) -> Sample:
    answer = ollama.request(http, "POST", "/api/chat", chat_body(model, prompt, threads))

    def seconds(key: str) -> float:
        return float(answer.get(key, 0)) / 1e9

    content = (answer.get("message") or {}).get("content") or ""
    parsed: BenchAnswer | None = None
    if answer.get("done_reason") == "stop":
        try:
            parsed = BenchAnswer.model_validate_json(content)
        except ValidationError:
            parsed = None
    prompt_tokens = int(answer.get("prompt_eval_count", 0))
    output_tokens = int(answer.get("eval_count", 0))
    return Sample(
        seconds=seconds("total_duration") - seconds("load_duration"),
        prompt_tokens=prompt_tokens,
        prompt_per_second=prompt_tokens / max(seconds("prompt_eval_duration"), 1e-9),
        output_tokens=output_tokens,
        output_per_second=output_tokens / max(seconds("eval_duration"), 1e-9),
        parsed=parsed is not None,
        valid=parsed is not None and (parsed.code_section in (*prompt.keys, None)),
    )


def load_average() -> str:
    try:
        return Path("/proc/loadavg").read_text().split()[0]
    except OSError:
        return "n/a"


@dataclass
class Result:
    model: str
    threads: str
    load_before: str = ""
    load_after: str = ""
    samples: list[Sample] = field(default_factory=list)
    error: str = ""

    def summary(self) -> dict[str, object]:
        seconds = [s.seconds for s in self.samples]
        return {
            "model": self.model,
            "threads": self.threads,
            "runs": len(self.samples),
            "parsed": sum(s.parsed for s in self.samples),
            "valid": sum(s.valid for s in self.samples),
            "seconds_median": round(statistics.median(seconds), 2) if seconds else None,
            "seconds_max": round(max(seconds), 2) if seconds else None,
            "prompt_tokens": self.samples[0].prompt_tokens if self.samples else None,
            "prompt_per_second": _median([s.prompt_per_second for s in self.samples]),
            "output_per_second": _median([s.output_per_second for s in self.samples]),
            "load_before": self.load_before,
            "load_after": self.load_after,
            "error": self.error,
        }


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def run_model(
    http: httpx.Client, model: str, thread_counts: list[str], runs: int, label: str
) -> list[Result]:
    results = []
    for threads in thread_counts:
        result = Result(model, threads, load_before=load_average())
        count = None if threads == "default" else int(threads)
        try:
            measure(http, model, synthetic_prompt(f"{label}-{threads}-warmup"), count)
            for run in range(runs):
                prompt = synthetic_prompt(f"{label}-{threads}-{run}")
                result.samples.append(measure(http, model, prompt, count))
        except ollama.OllamaError as error:
            result.error = str(error)
        result.load_after = load_average()
        results.append(result)
    ollama.unload(http, model)
    return results


def model_problems(http: httpx.Client, models: list[str]) -> list[str]:
    pins = load_pins()
    on_disk = {model.name: model.digest for model in ollama.local_models(http)}
    problems = []
    for tag in models:
        pin = pins.get(tag)
        if pin is None or pin.role != "llm":
            problems.append(f"{tag} is not pinned as a chat model in agents/models.json")
            continue
        problems.extend(str(p) for p in preflight.disk_problems(tag, pin, on_disk))
    return problems


def print_table(results: list[Result]) -> None:
    header = (
        f"{'model':<22} {'threads':>7} {'runs':>4} {'parsed':>6} {'valid':>5} "
        f"{'s/call':>7} {'s max':>7} {'prompt t/s':>10} {'output t/s':>10}  load"
    )
    print(header)
    for result in results:
        row = result.summary()
        if result.error:
            print(f"{result.model:<22} {result.threads:>7}  error: {result.error}")
            continue
        print(
            f"{result.model:<22} {result.threads:>7} {row['runs']:>4} {row['parsed']:>6} "
            f"{row['valid']:>5} {row['seconds_median']:>7} {row['seconds_max']:>7} "
            f"{row['prompt_per_second']:>10} {row['output_per_second']:>10}  "
            f"{result.load_before} -> {result.load_after}"
        )


def parse_args(argv: list[str] | None, settings: ModelSettings) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m agents.bench", description=__doc__)
    parser.add_argument("--models", nargs="+", default=[settings.agents_llm_model])
    parser.add_argument("--threads", default=THREADS, help="comma-separated; default = none")
    parser.add_argument("--runs", type=int, default=RUNS)
    parser.add_argument("--timeout", type=float, default=900.0, help="seconds per call")
    args = parser.parse_args(argv)
    args.threads = [t.strip() for t in str(args.threads).split(",") if t.strip()]
    for threads in args.threads:
        if threads != "default" and not (threads.isdigit() and int(threads) > 0):
            parser.error(f"--threads: {threads!r} is neither 'default' nor a positive number")
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    return args


def main(argv: list[str] | None = None) -> int:
    settings = ModelSettings()
    args = parse_args(argv, settings)
    label = time.strftime("%Y%m%dT%H%M%S")
    with ollama.client(settings, timeout=args.timeout) as http:
        try:
            problems = model_problems(http, args.models)
        except ollama.OllamaError as error:
            problems = [str(error)]
        if problems:
            print(f"bench: cannot start: {'; '.join(problems)}")
            return 1
        results: list[Result] = []
        stopped = ""
        try:
            for model in args.models:
                print(f"bench: {model}, threads {', '.join(args.threads)}, {args.runs} runs each")
                results.extend(run_model(http, model, args.threads, args.runs, label))
        except ollama.OllamaError as error:  # an unload that failed: do not load the next
            stopped = str(error)
    print_table(results)
    for result in results:
        print("bench-json: " + json.dumps(result.summary(), sort_keys=True))
    print("bench-samples: " + json.dumps([asdict(r) for r in results], sort_keys=True))
    if stopped:
        print(f"bench: stopped: {stopped}")
        return 1
    return 1 if any(result.error for result in results) else 0


if __name__ == "__main__":
    sys.exit(main())
