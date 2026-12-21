"""Core configuration settings for the AI-NO application."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

_PLACEHOLDER_SECRETS = {
    "CHANGE_THIS_SECRET_KEY_IN_PRODUCTION",
    "change_me_in_production",
    "test-secret-key-ci",
}

ENV_FILE_PATH = Path(__file__).parent.parent / ".env"

# The local edition keeps its own defaults; .env configures the server edition.
_IS_LOCAL = os.environ.get("APP_MODE", "").lower() == "local"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=None if _IS_LOCAL else str(ENV_FILE_PATH),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="allow",
    )

    # Application
    app_name: str = "AI-NO"
    app_version: str = "1.0.0"
    debug: bool = False
    environment: str = Field(
        default="development", validation_alias=AliasChoices("ENV", "environment")
    )

    # "cloud": many accounts, PostgreSQL, runs go to Celery workers.
    # "local": one user without login, SQLite, runs in a process on this computer.
    # Set it as an environment variable (not in .env), or start ``python -m app.local``.
    APP_MODE: Literal["cloud", "local"] = "cloud"
    LOCAL_DATA_DIR: str = "~/.aino"
    LOCAL_WORKERS: int = Field(default=1, ge=1)  # each one is a process holding PyTorch

    FILE_MAX_SIZE_MB: int = 50
    FILE_ALLOWED_TYPES: list[str] = ["application/json", "text/csv"]
    FILE_STORAGE_PATH: str = "data/files"
    FILE_DEFAULT_CHUNK_SIZE: int = 524288

    # Directory node execution artifacts (.pkl) are written to. Keep this on a
    # persistent volume; a relative value is resolved against the process CWD.
    ARTIFACT_DIR: str = "data/artifacts"

    # API
    allowed_hosts: list[str] = ["*"]

    # CORS
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:8000"]
    cors_allow_credentials: bool = True
    cors_allow_methods: list[str] = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    cors_allow_headers: list[str] = ["Authorization", "Content-Type", "X-API-Key"]

    # Database – PostgreSQL
    POSTGRES_USERNAME: str = "postgres"
    POSTGRES_PASSWORD: str = ""
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_MAIN_DB: str = "aino_db"

    # Security
    secret_key: str = Field(
        default="CHANGE_THIS_SECRET_KEY_IN_PRODUCTION",
        alias="SECRET_KEY",
    )
    algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, alias="ACCESS_TOKEN_EXPIRE_MINUTES")
    refresh_token_expire_days: int = Field(default=7, alias="REFRESH_TOKEN_EXPIRE_DAYS")

    # AI Services
    GENERATION_BACKEND: str = "GROQ"
    EMBEDDING_BACKEND: str = "COHERE"

    OPENAI_API_KEY: str | None = None
    COHERE_API_KEY: str | None = None
    GROQ_API_KEY: str | None = None
    BASE_API_URL: str | None = None

    GENERATION_MODEL_ID: str | None = None
    EMBEDDING_MODEL_ID: str | None = None
    EMBEDDING_MODEL_SIZE: int | None = None

    DEFAULT_GENERATION_TEMPERATURE: float = 0.1
    DEFAULT_GENERATION_OUTPUT_MAX_TOKENS: int = 512
    DEFAULT_GENERATION_INPUT_MAX_CHARACTERS: int = 4096

    # Vector DB
    VECTOR_DB_BACKEND: str = "QDRANT"
    VECTOR_DB_PATH: str = "data/database"
    VECTOR_DB_PATH_NAME: str = "qdrant_db"
    VECTOR_DB_DISTANCE_METRIC: str | None = "cosine"

    QDRANT_HOST: str | None = "localhost"
    QDRANT_PORT: int = 6333

    PRIMARY_LANGUAGE: str = "en"
    DEFAULT_LANGUAGE: str = "en"

    # Celery
    CELERY_BROKER_URL: str | None = None
    CELERY_RESULT_BACKEND: str | None = None
    CELERY_TASK_SERIALIZER: str = "json"
    CELERY_RESULT_SERIALIZER: str = "json"
    CELERY_ACCEPT_CONTENT: list[str] = ["json"]
    CELERY_TASK_TIME_LIMIT: int = 600
    CELERY_ACKS_LATE: bool = True
    CELERY_WORKER_CONCURRENCY: int = 2
    CELERY_BEAT_SCHEDULE_INTERVAL: int | None = None
    CELERY_BEAT_RETENTION_TIME: int | None = None

    # Logging
    log_level: str = "INFO"
    log_format: str = "json"

    # Redis
    redis_url: str | None = Field(default=None, alias="REDIS_URL")

    @property
    def is_local(self) -> bool:
        return self.APP_MODE == "local"

    @property
    def local_data_dir(self) -> str:
        return os.path.abspath(os.path.expanduser(self.LOCAL_DATA_DIR))

    def database_url(self, *, use_async: bool) -> str:
        if self.is_local:
            driver = "sqlite+aiosqlite" if use_async else "sqlite+pysqlite"
            url = URL.create(driver, database=os.path.join(self.local_data_dir, "aino.db"))
        else:
            url = URL.create(
                "postgresql+asyncpg" if use_async else "postgresql+psycopg2",
                username=self.POSTGRES_USERNAME,
                password=self.POSTGRES_PASSWORD,
                host=self.POSTGRES_HOST,
                port=self.POSTGRES_PORT,
                database=self.POSTGRES_MAIN_DB,
            )
        return url.render_as_string(hide_password=False)

    @model_validator(mode="after")
    def _local_defaults(self) -> "Settings":
        if self.is_local:
            defaults = {
                "ARTIFACT_DIR": os.path.join(self.local_data_dir, "artifacts"),
                "FILE_STORAGE_PATH": os.path.join(self.local_data_dir, "files"),
                "FILE_MAX_SIZE_MB": 4096,  # it only moves from one folder to another
                # Nobody else is waiting for this computer.
                "CELERY_TASK_TIME_LIMIT": 24 * 60 * 60,
            }
            for name, value in defaults.items():
                if name not in self.model_fields_set:
                    setattr(self, name, value)
        return self

    @field_validator("cors_origins", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: str | list[str]) -> list[str] | str:
        """Parse CORS origins from environment variable."""
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",")]
        elif isinstance(v, list | str):
            return v
        raise ValueError(v)

    @model_validator(mode="after")
    def _reject_insecure_production(self) -> "Settings":
        """Fail fast if a non-development deploy still uses placeholder secrets
        or a wildcard credentialed CORS policy."""
        if self.is_local or self.environment.lower() in {"development", "testing", "test", "local"}:
            return self
        if self.secret_key in _PLACEHOLDER_SECRETS or len(self.secret_key) < 32:
            raise ValueError("SECRET_KEY must be set to a strong unique value outside development")
        if self.cors_allow_credentials and "*" in self.cors_origins:
            raise ValueError("cors_origins cannot be '*' while cors_allow_credentials is true")
        return self


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


# Singleton instance
settings = get_settings()
