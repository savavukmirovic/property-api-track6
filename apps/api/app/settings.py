from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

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

    @field_validator("socrata_app_token", mode="before")
    @classmethod
    def _blank_token_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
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
