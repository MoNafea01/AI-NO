"""Settings of the server, from environment variables or ``src/server/.env``."""

from pathlib import Path
from typing import ClassVar

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import SettingsConfigDict
from sqlalchemy.engine import URL, make_url

from app.core.config import Settings

_PLACEHOLDER_SECRETS = {
    "CHANGE_THIS_SECRET_KEY_IN_PRODUCTION",
    "change_me_in_production",
    "test-secret-key-ci",
}


class ServerSettings(Settings):
    model_config = SettingsConfigDict(env_file=str(Path(__file__).parent / ".env"))

    is_local: ClassVar[bool] = False

    environment: str = Field(
        default="development", validation_alias=AliasChoices("ENV", "environment")
    )

    FILE_MAX_SIZE_MB: int = 50
    # Relative to the folder the server is started in. Keep both on a persistent volume.
    FILE_STORAGE_PATH: str = "data/files"
    ARTIFACT_DIR: str = "data/artifacts"
    RUN_TIME_LIMIT: int = 600  # seconds
    # Off: the server keeps and edits workflows, and users run them on their own computers.
    ALLOW_RUNS: bool = False
    # Whether ``server.serving`` runs next to this. Docker says so by itself.
    SERVES_MODELS: bool = False
    ENDPOINTS_PER_USER: int | None = 5
    REQUESTS_PER_ENDPOINT: int | None = 8
    # The commit this server was built from: it can be newer than the release it is named after.
    BUILD: str = ""
    # Off where the disk does not last. Synced projects need no files.
    ALLOW_UPLOADS: bool = True
    # The header in which the proxy in front of the server puts who is asking, if it always
    # overwrites what the caller sent there. Empty: whoever is connected.
    CLIENT_ADDRESS_HEADER: str = ""

    # PostgreSQL: one address, as a hosted database gives it, or its parts.
    DATABASE_URL: str | None = None
    POSTGRES_USERNAME: str = "postgres"
    POSTGRES_PASSWORD: str = ""
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_MAIN_DB: str = "aino_db"

    # Signing in
    secret_key: str = Field(default="CHANGE_THIS_SECRET_KEY_IN_PRODUCTION", alias="SECRET_KEY")
    algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, alias="ACCESS_TOKEN_EXPIRE_MINUTES")
    refresh_token_expire_days: int = Field(default=7, alias="REFRESH_TOKEN_EXPIRE_DAYS")

    # Celery
    CELERY_BROKER_URL: str | None = None
    CELERY_RESULT_BACKEND: str | None = None
    CELERY_TASK_SERIALIZER: str = "json"
    CELERY_RESULT_SERIALIZER: str = "json"
    CELERY_ACCEPT_CONTENT: list[str] = ["json"]
    CELERY_ACKS_LATE: bool = True
    CELERY_WORKER_CONCURRENCY: int = 2

    # A service that builds workflows with a language model. Planned, and not used yet.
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

    @property
    def can_run(self) -> bool:
        return self.ALLOW_RUNS

    @property
    def can_serve(self) -> bool:
        return self.ALLOW_RUNS and self.SERVES_MODELS

    @property
    def build(self) -> str:
        return self.BUILD

    @property
    def can_upload(self) -> bool:
        return self.ALLOW_UPLOADS

    def database_url(self, *, use_async: bool) -> str:
        driver = "postgresql+asyncpg" if use_async else "postgresql+psycopg2"
        if self.DATABASE_URL:
            given = make_url(self.DATABASE_URL)
            ssl = given.query.get("sslmode")  # the drivers have other names for it
            query = {"ssl" if use_async else "sslmode": ssl} if ssl else {}
            url = given.set(drivername=driver, query=query)
            return url.render_as_string(hide_password=False)
        url = URL.create(
            driver,
            username=self.POSTGRES_USERNAME,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_MAIN_DB,
        )
        return url.render_as_string(hide_password=False)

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
    def _reject_insecure_production(self) -> "ServerSettings":
        """Fail fast if a non-development deploy still uses placeholder secrets
        or a wildcard credentialed CORS policy."""
        if self.environment.lower() in {"development", "testing", "test", "local"}:
            return self
        if self.secret_key in _PLACEHOLDER_SECRETS or len(self.secret_key) < 32:
            raise ValueError("SECRET_KEY must be set to a strong unique value outside development")
        if self.cors_allow_credentials and "*" in self.cors_origins:
            raise ValueError("cors_origins cannot be '*' while cors_allow_credentials is true")
        return self
