from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

# A service token shorter than this is refused at start: `make env` writes 64 characters.
MIN_TOKEN_LENGTH = 32


class Settings(BaseSettings):
    # hide_input_in_errors: a validation error names the field, never the value it was given,
    # so a password or token cannot reach a log through one.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "property_api"
    postgres_user: str = "property_api"
    postgres_password: SecretStr

    socrata_app_token: SecretStr | None = None
    socrata_base_url: HttpUrl = HttpUrl("https://data.cityofnewyork.us")
    geosearch_base_url: HttpUrl = HttpUrl("https://geosearch.planninglabs.nyc")
    http_timeout_seconds: float = Field(default=10.0, gt=0)

    db_ready_timeout_seconds: float = Field(default=0.8, gt=0, lt=1)
    log_level: LogLevel = "INFO"

    # The Track 6 agents' token, for GET /properties/{bbl}/violation-records and nothing else.
    # Unset, that endpoint refuses every caller.
    agents_api_token: SecretStr | None = None
    # The BFF's token, for the corrective-action routes that only a reviewer reaches: the
    # draft, asking for a report, the review. Unset, those routes refuse every caller.
    # Never given to the agents.
    internal_api_token: SecretStr | None = None

    @field_validator("socrata_app_token", "agents_api_token", "internal_api_token", mode="before")
    @classmethod
    def _blank_token_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("agents_api_token", "internal_api_token")
    @classmethod
    def _token_is_long_enough(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MIN_TOKEN_LENGTH:
            msg = f"must be at least {MIN_TOKEN_LENGTH} characters; `make env` writes one"
            raise ValueError(msg)
        return value

    @property
    def database_url(self) -> URL:
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
