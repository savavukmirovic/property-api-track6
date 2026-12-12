"""A stand-in for the Ollama server, on loopback, for tests that must not need models.

It serves the native API (/api/version, /api/tags, /api/ps, /api/embed, /api/chat,
/api/generate) and the OpenAI-compatible /v1/chat/completions that CrewAI uses. It
records every request, and answers from what a test put in ``replies`` (per path, in
order) before it falls back to a plausible default. A test sets ``models`` and ``loaded``
to say what the server has on disk and in memory.
"""

import json
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from agents.model_pins import load_pins

VERSION = "0.40.21"


@dataclass
class Reply:
    """What the fake answers to one request."""

    status: int = 200
    body: Any = None


@dataclass
class Request:
    method: str
    path: str
    body: Any
    headers: dict[str, str]


def chat_completion(content: str, *, finish_reason: str = "stop", model: str = "m") -> Any:
    """A /v1/chat/completions answer, as Ollama sends it."""
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "system_fingerprint": "fp_ollama",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
        "usage": {"prompt_tokens": 120, "completion_tokens": 12, "total_tokens": 132},
    }


def native_chat(content: str, *, model: str = "m", done_reason: str = "stop") -> Any:
    """An /api/chat answer with Ollama's timings, in nanoseconds."""
    return {
        "model": model,
        "created_at": "2026-12-11T00:00:00Z",
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": done_reason,
        "total_duration": 3_000_000_000,
        "load_duration": 500_000_000,
        "prompt_eval_count": 2500,
        "prompt_eval_duration": 2_000_000_000,
        "eval_count": 20,
        "eval_duration": 400_000_000,
    }


@dataclass
class FakeOllama:
    models: dict[str, str] = field(default_factory=dict)  # tag -> digest (hex)
    loaded: dict[str, int] = field(default_factory=dict)  # tag -> context length
    replies: dict[str, deque[Reply]] = field(default_factory=lambda: defaultdict(deque))
    requests: list[Request] = field(default_factory=list)
    dimensions: int = 1024

    def __post_init__(self) -> None:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                self._answer(fake._handle("GET", self.path, None, dict(self.headers)))

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw) if raw else None
                self._answer(fake._handle("POST", self.path, body, dict(self.headers)))

            def _answer(self, reply: Reply) -> None:
                data = json.dumps(reply.body).encode()
                self.send_response(reply.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}"

    def start(self) -> "FakeOllama":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def pull_pinned(self, *tags: str) -> None:
        """Put ``tags`` on the fake's disk with their pinned digests."""
        pins = load_pins()
        for tag in tags:
            self.models[tag] = pins[tag].hex

    def reply(self, path: str, body: Any, status: int = 200) -> None:
        self.replies[path].append(Reply(status, body))

    def calls(self, path: str) -> list[Request]:
        return [r for r in self.requests if r.path == path]

    def _handle(self, method: str, path: str, body: Any, headers: dict[str, str]) -> Reply:
        self.requests.append(Request(method, path, body, headers))
        # Ollama loads a model for any call to it, whatever the answer turns out to be.
        # An unload happens only in the default answer: a scripted one to /api/generate
        # stands for a server that answered and kept the model.
        if path in ("/api/embed", "/api/chat"):
            self.loaded[body["model"]] = (body.get("options") or {}).get("num_ctx", 16384)
        elif path == "/v1/chat/completions":
            self.loaded[body["model"]] = 16384  # /v1 cannot send num_ctx
        if self.replies[path]:
            return self.replies[path].popleft()
        return self._default(path, body)

    def _default(self, path: str, body: Any) -> Reply:
        if path == "/api/version":
            return Reply(body={"version": VERSION})
        if path == "/api/tags":
            models = [
                {"name": t, "model": t, "digest": d, "size": 1} for t, d in self.models.items()
            ]
            return Reply(body={"models": models})
        if path == "/api/ps":
            loaded = [
                {"name": t, "model": t, "digest": self.models.get(t, ""), "context_length": n}
                for t, n in self.loaded.items()
            ]
            return Reply(body={"models": loaded})
        if path == "/api/embed":
            texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
            vectors = [[0.5 / (i + 1)] * self.dimensions for i in range(len(texts))]
            return Reply(body={"model": body["model"], "embeddings": vectors})
        if path == "/api/generate":
            self.loaded.pop(body["model"], None)  # an unload: keep_alive 0
            return Reply(body={"model": body["model"], "done": True, "done_reason": "unload"})
        if path == "/api/chat":
            return Reply(body=native_chat('{"code_section": null}', model=body["model"]))
        if path == "/v1/chat/completions":
            return Reply(body=chat_completion("{}", model=body["model"]))
        return Reply(404, {"error": f"no route for {path}"})
