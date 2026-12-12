"""Embeddings for code chunks and queries: one client, the same options on every call.

Every request to Ollama's /api/embed carries
- ``truncate: false``: an input longer than the context then fails with HTTP 400. With
  the default, Ollama cuts it without a word, and the chunk's tail is never searchable;
- ``options.num_ctx`` = ``EMBED_CONTEXT_LENGTH``: chunks are at most 512 tokens, and the
  server's default context (16384, set for the chat model) would hold about 1.75 GiB of
  cache for the embedder. Every caller sends the same value, so the model never reloads.

A query carries Qwen3-Embedding's instruction prefix; a document carries none.
"""

import math
from collections.abc import Sequence
from typing import Final

import httpx

from agents import ollama
from agents.settings import ModelSettings

EMBEDDING_DIMENSIONS: Final = 1024  # qwen3-embedding:0.6b, and the pgvector column
EMBED_CONTEXT_LENGTH: Final = 2048
RETRIEVAL_INSTRUCTION: Final = (
    "Given a description of a building or housing violation in New York City, "
    "retrieve the section of the city's code that it concerns"
)


class EmbeddingError(ollama.OllamaError):
    """Ollama answered, but not with one finite vector of the right size per input."""


def query_text(query: str, instruction: str = RETRIEVAL_INSTRUCTION) -> str:
    """A query as Qwen3-Embedding expects it: the task, then the query."""
    return f"Instruct: {instruction}\nQuery:{query}"


class Embedder:
    """Embeds through the configured server, with the configured embedding model."""

    def __init__(self, settings: ModelSettings, http: httpx.Client) -> None:
        self.model = settings.agents_embed_model
        self._http = http

    def request_body(self, texts: Sequence[str]) -> dict[str, object]:
        return {
            "model": self.model,
            "input": list(texts),
            "truncate": False,
            "options": {"num_ctx": EMBED_CONTEXT_LENGTH},
        }

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, in order."""
        if not texts:
            return []
        answer = ollama.request(self._http, "POST", "/api/embed", self.request_body(texts))
        vectors = answer.get("embeddings") if isinstance(answer, dict) else None
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise EmbeddingError(f"/api/embed: expected {len(texts)} vectors")
        return [self._checked(vector, index) for index, vector in enumerate(vectors)]

    def embed_query(self, query: str, instruction: str = RETRIEVAL_INSTRUCTION) -> list[float]:
        return self.embed([query_text(query, instruction)])[0]

    @staticmethod
    def _checked(vector: object, index: int) -> list[float]:
        if not isinstance(vector, list) or len(vector) != EMBEDDING_DIMENSIONS:
            raise EmbeddingError(
                f"/api/embed: vector {index} does not have {EMBEDDING_DIMENSIONS} numbers"
            )
        numbers = [
            float(x) for x in vector if isinstance(x, int | float) and not isinstance(x, bool)
        ]
        if len(numbers) != EMBEDDING_DIMENSIONS or not all(map(math.isfinite, numbers)):
            raise EmbeddingError(
                f"/api/embed: vector {index} holds a value that is not a finite number"
            )
        if not any(numbers):
            # Its cosine distance is undefined: pgvector's index leaves it out, and the
            # corpus tables refuse it (code_chunks_embedding_check).
            raise EmbeddingError(f"/api/embed: vector {index} is all zeros")
        return numbers
