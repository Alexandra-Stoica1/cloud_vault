from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AmqpDsn, AnyHttpUrl, Field, PostgresDsn, SecretStr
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

    # Object storage (MinIO, S3 API). The API talks to the internal endpoint; the presigned
    # URLs given to the browser are signed for the public one (the host is part of the signature).
    s3_internal_endpoint: AnyHttpUrl = AnyHttpUrl("http://localhost:9000")
    s3_public_endpoint: AnyHttpUrl = AnyHttpUrl("http://localhost:9000")
    s3_region: str = "us-east-1"
    s3_bucket: str = Field(default="cloudvault", min_length=3, max_length=63)
    s3_access_key: str = Field(min_length=3)
    s3_secret_key: SecretStr = Field(min_length=8)
    # Lifetime of the presigned URLs and the largest file one upload may send.
    upload_url_expires_seconds: int = Field(default=900, ge=60, le=7 * 24 * 3600)
    download_url_expires_seconds: int = Field(default=300, ge=60, le=7 * 24 * 3600)
    max_upload_bytes: int = Field(default=100 * 1024 * 1024, ge=1)

    # Message broker (RabbitMQ): the queue of the e-mails the worker sends.
    rabbitmq_url: AmqpDsn

    # Mail server of the worker (Mailpit) and the sender of the e-mails.
    smtp_host: str = "127.0.0.1"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    mail_from: str = "CloudVault <no-reply@cloudvault.local>"

    @property
    def sqlalchemy_database_url(self) -> str:
        return str(self.database_url)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from .env / environment variables
