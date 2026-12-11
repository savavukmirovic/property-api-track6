"""Every embedding call carries the same options, and every answer is checked."""

import pytest

from agents import ollama
from agents.embed import (
    EMBED_CONTEXT_LENGTH,
    EMBEDDING_DIMENSIONS,
    RETRIEVAL_INSTRUCTION,
    Embedder,
    EmbeddingError,
    query_text,
)
from agents.settings import ModelSettings
from tests.fake_ollama import FakeOllama


def test_documents_go_without_truncation_and_with_the_small_context(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    with ollama.client(model_settings) as http:
        vectors = Embedder(model_settings, http).embed(["one", "two"])
    assert [len(v) for v in vectors] == [EMBEDDING_DIMENSIONS] * 2
    [call] = fake.calls("/api/embed")
    assert call.body == {
        "model": model_settings.agents_embed_model,
        "input": ["one", "two"],
        "truncate": False,
        "options": {"num_ctx": EMBED_CONTEXT_LENGTH},
    }


def test_a_query_carries_the_instruction(fake: FakeOllama, model_settings: ModelSettings) -> None:
    with ollama.client(model_settings) as http:
        Embedder(model_settings, http).embed_query("loose stair tread")
    sent = fake.calls("/api/embed")[0].body["input"]
    assert sent == [f"Instruct: {RETRIEVAL_INSTRUCTION}\nQuery:loose stair tread"]
    assert query_text("q", "task") == "Instruct: task\nQuery:q"


def test_nothing_to_embed_sends_nothing(fake: FakeOllama, model_settings: ModelSettings) -> None:
    with ollama.client(model_settings) as http:
        assert Embedder(model_settings, http).embed([]) == []
    assert fake.calls("/api/embed") == []


def test_an_input_longer_than_the_context_fails(
    fake: FakeOllama, model_settings: ModelSettings
) -> None:
    fake.reply("/api/embed", {"error": "the input length exceeds the context length"}, 400)
    with ollama.client(model_settings) as http, pytest.raises(ollama.OllamaError, match="400"):
        Embedder(model_settings, http).embed(["long"])


@pytest.mark.parametrize(
    "embeddings",
    [
        [[0.1] * EMBEDDING_DIMENSIONS],  # one vector for two inputs
        [[0.1] * 3, [0.1] * 3],  # the wrong size
        [[0.1] * EMBEDDING_DIMENSIONS, [float("nan")] * EMBEDDING_DIMENSIONS],
        [[0.1] * EMBEDDING_DIMENSIONS, [True] * EMBEDDING_DIMENSIONS],
        [[0.1] * EMBEDDING_DIMENSIONS, [0.0] * EMBEDDING_DIMENSIONS],  # no direction
    ],
)
def test_a_wrong_answer_is_refused(
    fake: FakeOllama, model_settings: ModelSettings, embeddings: object
) -> None:
    fake.reply("/api/embed", {"embeddings": embeddings})
    with ollama.client(model_settings) as http, pytest.raises(EmbeddingError):
        Embedder(model_settings, http).embed(["a", "b"])
