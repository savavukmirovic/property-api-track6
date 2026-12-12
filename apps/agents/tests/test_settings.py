"""Settings refuse a cloud model, a remote Ollama and a hosted credential."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from agents.settings import ModelSettings, Settings, is_cloud_model

SECRET = "password-that-must-not-show"


def settings(**values: object) -> Settings:
    """Settings from these values and the environment, never from a ``.env`` file."""
    return Settings(_env_file=None, **{"postgres_password": SECRET, **values})  # type: ignore[arg-type]


def test_the_defaults_are_local() -> None:
    s = settings()
    assert s.agents_ollama_url == "http://ollama:11434"
    assert not is_cloud_model(s.agents_llm_model)
    assert not is_cloud_model(s.agents_embed_model)


@pytest.mark.parametrize(
    "tag",
    ["gpt-oss:120b-cloud", "qwen3-coder:480b-cloud", "glm-4.6:cloud", "kimi-k2:1t-CLOUD"],
)
def test_a_cloud_model_is_refused(tag: str) -> None:
    for field in ("agents_llm_model", "agents_embed_model"):
        with pytest.raises(ValidationError, match="cloud model"):
            settings(**{field: tag})


@pytest.mark.parametrize(
    "tag",
    [
        "qwen3.5:4b-q4_K_M",
        "qwen3.5:9b-q4_K_M",
        "gemma4:12b-it-qat",
        "qwen3-embedding:0.6b",
        "llama3",
        "cloudy:latest",
        "mistral:7b-cloudless",
    ],
)
def test_a_local_model_is_accepted(tag: str) -> None:
    assert settings(agents_llm_model=tag).agents_llm_model == tag


@pytest.mark.parametrize(
    "url", ["http://ollama:11434", "http://localhost:11434/", "http://127.0.0.1:11434"]
)
def test_the_stacks_ollama_is_accepted(url: str) -> None:
    assert settings(agents_ollama_url=url).agents_ollama_url == url.rstrip("/")


@pytest.mark.parametrize(
    "url",
    [
        "https://ollama.com",
        "http://ollama.com:11434",
        "http://203.0.113.1:11434",
        "https://ollama:11434",
        "ollama:11434",
    ],
)
def test_any_other_ollama_is_refused(url: str) -> None:
    with pytest.raises(ValidationError, match="AGENTS_OLLAMA_URL"):
        settings(agents_ollama_url=url)


def test_a_hosted_credential_in_the_environment_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-not-a-real-key-0000")
    with pytest.raises(ValidationError) as refused:
        settings()
    assert "OPENAI_API_KEY set" in str(refused.value)
    assert "sk-not-a-real-key-0000" not in str(refused.value)
    assert SECRET not in str(refused.value)


def test_a_hosted_credential_in_a_dotenv_file_is_refused(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(f"POSTGRES_PASSWORD={SECRET}\nOPENAI_BASE_URL=https://example.org/v1\n")
    with pytest.raises(ValidationError) as refused:
        Settings(_env_file=env_file)
    assert "OPENAI_BASE_URL set" in str(refused.value)
    assert SECRET not in str(refused.value)
    assert "example.org" not in str(refused.value)


def test_an_error_never_shows_the_password() -> None:
    with pytest.raises(ValidationError) as refused:
        settings(agents_llm_model="x:cloud", postgres_port="not-a-port")
    assert SECRET not in str(refused.value)


def test_the_model_settings_need_no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    # The smoke test and the bench run with these alone, and get no database password.
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    models = ModelSettings(_env_file=None)
    assert models.agents_llm_timeout > 0
    assert "postgres_password" not in ModelSettings.model_fields
    with pytest.raises(ValidationError, match="postgres_password"):
        Settings(_env_file=None)


@pytest.mark.parametrize("timeout", [0, -1])
def test_a_chat_timeout_must_be_positive(timeout: float) -> None:
    with pytest.raises(ValidationError, match="agents_llm_timeout"):
        ModelSettings(_env_file=None, agents_llm_timeout=timeout)


def test_the_model_settings_refuse_what_settings_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError, match="cloud model"):
        ModelSettings(_env_file=None, agents_llm_model="gpt-oss:120b-cloud")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-not-a-real-key-0000")
    with pytest.raises(ValidationError, match="OPENAI_API_KEY set"):
        ModelSettings(_env_file=None)


def test_the_database_url_uses_psycopg_and_hides_the_password() -> None:
    url = settings(postgres_db="property_api_test").database_url
    assert url.drivername == "postgresql+psycopg"
    assert url.database == "property_api_test"
    assert SECRET not in str(url)
    assert settings().for_database("other").postgres_db == "other"
