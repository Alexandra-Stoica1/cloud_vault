from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PostgresDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "CloudVault"
    debug: bool = False

    database_url: PostgresDsn
    db_echo: bool = False
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)

    # Authentication: short-lived JWT access tokens, long-lived opaque refresh tokens.
    jwt_secret_key: SecretStr = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=15, ge=1)
    refresh_token_expire_days: int = Field(default=7, ge=1)
    # Lifetime of the cookie session used by the admin HTML pages.
    admin_session_expire_minutes: int = Field(default=60, ge=1)

    # In-memory cache of the services: entry lifetime and maximum number of entries.
    cache_ttl_seconds: int = Field(default=300, ge=1)
    cache_max_size: int = Field(default=1024, ge=1)

    # Logs: minimum level, folder of the daily files and how many old files are kept.
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_dir: Path = Path("logs")
    log_retention_days: int = Field(default=14, ge=1)

    # Incoming webhook of a Slack channel for the errors; empty turns the alerts off.
    slack_webhook_url: SecretStr | None = None
    slack_alert_interval_seconds: int = Field(default=300, ge=0)

    @property
    def sqlalchemy_database_url(self) -> str:
        return str(self.database_url)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from .env / environment variables
