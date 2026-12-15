"""Settings for the agents: the local Ollama server, the model tags and the database.

Read from the environment, and for local runs from ``.env`` in the working directory
(the Makefile links the repository's ``.env`` there, as it does for apps/api). Errors
never echo a value (``hide_input_in_errors``).

``ModelSettings`` is what talking to Ollama needs, and all that the smoke test and the
bench get. ``Settings`` adds the database, for the processes that read or write it.
"""

import os
from typing import Any, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

from agents import local_only


def is_cloud_model(tag: str) -> bool:
    """True for an Ollama cloud model, such as ``gpt-oss:120b-cloud`` or ``glm-4.6:cloud``.

    Ollama runs those on ollama.com, so every prompt would leave this machine.
    """
    name, _, variant = tag.strip().lower().partition(":")
    return variant == "cloud" or variant.endswith("-cloud") or name.endswith("-cloud")


class ModelSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    # The stack's own Ollama server. Names that CrewAI or the OpenAI SDK read themselves
    # (MODEL, BASE_URL, OPENAI_*) are refused by the guard, so these carry a prefix. The
    # model defaults are compose.yaml's too (x-models); a test keeps them equal.
    agents_ollama_url: str = "http://ollama:11434"
    agents_llm_model: str = "gemma4:12b-it-qat"
    agents_embed_model: str = "qwen3-embedding:0.6b"
    # The judge: a second, larger model that advises the reviewer on each finding
    # (agents/crews/judge.py). Empty turns it off.
    agents_judge_model: str = "qwen3:14b-q4_K_M"
    # OCR escalation: a local vision model that reads again a deed page RapidOCR scored
    # low (pipelines/corpus/ocr_deeds.py). The chat model reads best of the candidates
    # (docs/track6/evaluation.md), so it needs no download of its own. Empty turns it off.
    agents_vision_model: str = "gemma4:12b-it-qat"
    # The OCR score below which a page is read again by the vision model.
    agents_ocr_escalate_below: float = Field(default=0.95, ge=0, le=1)
    # Seconds one chat call may take before it fails. Retries are off (agents/llm.py), so
    # this bounds a stuck call. The bench (D6) measures what a call takes on this machine.
    agents_llm_timeout: float = Field(default=300.0, gt=0)

    @model_validator(mode="before")
    @classmethod
    def _no_hosted_service(cls, data: Any) -> Any:
        """Refuse what the guard refuses, in the environment and in ``.env`` alike."""
        found = dict(os.environ)
        if isinstance(data, dict):
            found.update({str(k).upper(): str(v) for k, v in data.items() if v is not None})
        names = local_only.hosted_variables(found)
        if names:
            raise ValueError(
                f"{', '.join(names)} set, in the environment or in .env. Track 6 never "
                "uses a hosted model or service; unset it"
            )
        return data

    @field_validator("agents_llm_model", "agents_embed_model")
    @classmethod
    def _local_model(cls, tag: str) -> str:
        if not tag.strip():
            raise ValueError("a model tag is required")
        if is_cloud_model(tag):
            raise ValueError(
                f"{tag} is an Ollama cloud model: its prompts would go to ollama.com. "
                "Use a local tag"
            )
        return tag.strip()

    @field_validator("agents_judge_model", "agents_vision_model")
    @classmethod
    def _local_optional_model(cls, tag: str) -> str:
        if tag.strip() and is_cloud_model(tag):
            raise ValueError(
                f"{tag} is an Ollama cloud model: its prompts would go to ollama.com. "
                "Use a local tag, or none to turn it off"
            )
        return tag.strip()

    @property
    def judge_settings(self) -> Self:
        """These settings with the judge as the chat model, for the judge's crews: the
        factory checks every agent against the settings its crew was built with."""
        return self.model_copy(update={"agents_llm_model": self.agents_judge_model})

    @field_validator("agents_ollama_url")
    @classmethod
    def _local_ollama(cls, url: str) -> str:
        parts = urlsplit(url.strip())
        host = parts.hostname or ""
        if parts.scheme != "http" or not host or not local_only.is_allowed_host(host):
            raise ValueError(
                "AGENTS_OLLAMA_URL must be http:// on this machine or the stack's own "
                f"server ({', '.join(sorted(local_only.ALLOWED_HOSTS))})"
            )
        return url.strip().rstrip("/")


class Settings(ModelSettings):
    """``ModelSettings`` and the database."""

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "property_api"
    postgres_user: str = "property_api"
    postgres_password: SecretStr

    @property
    def database_url(self) -> URL:
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    def for_database(self, name: str) -> Self:
        """The same settings, pointed at another database on the same server."""
        return self.model_copy(update={"postgres_db": name})


class WorkerSettings(Settings):
    """``Settings`` and what the report worker needs besides: the API it reads violations
    from, with the agents' token, and the limits of one report (D4)."""

    agents_api_url: str = "http://api:8000"
    # The API's one route for the agents refuses without it (AGENTS_API_TOKEN, `make env`).
    agents_api_token: SecretStr | None = None
    # At most this many violations go to a model in one report; the rest are left out
    # as ``cap``.
    agents_max_violations: int = Field(default=8, ge=1, le=50)
    # Seconds of model work for one violation, and for one report.
    agents_violation_budget: float = Field(default=480.0, gt=0)
    agents_report_budget: float = Field(default=3600.0, gt=0)
    # Seconds the judge may take over all of one report's findings, after the report's
    # own budget: a finding it does not reach is ``not_judged`` (budget).
    agents_judge_budget: float = Field(default=1200.0, gt=0)
    # The worker's name in agents_worker_status; the container's host name by default.
    agents_worker_name: str = Field(default_factory=lambda: os.uname().nodename or "agents")

    @field_validator("agents_api_url")
    @classmethod
    def _local_api(cls, url: str) -> str:
        parts = urlsplit(url.strip())
        host = parts.hostname or ""
        if parts.scheme != "http" or not host or not local_only.is_allowed_host(host):
            raise ValueError(
                "AGENTS_API_URL must be http:// on this machine or the stack's own API "
                f"({', '.join(sorted(local_only.ALLOWED_HOSTS))})"
            )
        return url.strip().rstrip("/")
