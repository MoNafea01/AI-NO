"""Settings of the app on the user's computer.

The server has more of them, and replaces ``settings`` with its own before anything else
imports it: see ``server/__init__.py``.
"""

import os
from typing import ClassVar

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

from app import __version__


class Settings(BaseSettings):
    """Read from environment variables."""

    model_config = SettingsConfigDict(
        env_file_encoding="utf-8", case_sensitive=False, extra="ignore"
    )

    # One user without login, SQLite, and runs in a process on this computer. It is not
    # something to configure: only the server's own settings say False.
    is_local: ClassVar[bool] = True

    # Application
    app_name: str = "AI-NO"
    app_version: ClassVar[str] = __version__
    debug: bool = False

    # These two are for development. ``app/local.py`` gives an installed copy its own.
    LOCAL_DATA_DIR: str = "~/.aino-dev"
    # The server to sign in to. ``server.env`` in the data folder can name another one.
    SERVER_URL: str = "http://localhost:8000"
    # Where an installed copy looks for a newer one. Empty: it does not look.
    RELEASES_URL: str = "https://api.github.com/repos/MoNafea01/AI-NO/releases/latest"
    LOCAL_WORKERS: int = Field(default=1, ge=1)  # each one is a process holding PyTorch

    FILE_MAX_SIZE_MB: int = 4096  # it only moves from one folder to another
    FILE_ALLOWED_TYPES: list[str] = ["application/json", "text/csv"]
    FILE_DEFAULT_CHUNK_SIZE: int = 524288
    # Uploads, and the results of nodes. Empty: in the data folder.
    FILE_STORAGE_PATH: str = ""
    ARTIFACT_DIR: str = ""

    # Seconds until a run is stopped. Nobody else is waiting for this computer.
    RUN_TIME_LIMIT: int = 24 * 60 * 60

    # Endpoints that one user can have running, and requests to one of them at the same time.
    ENDPOINTS_PER_USER: int | None = None
    REQUESTS_PER_ENDPOINT: int | None = None

    # Other addresses whose pages may use the API, such as the web UI's development server.
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:8000"]
    cors_allow_credentials: bool = True
    cors_allow_methods: list[str] = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    cors_allow_headers: list[str] = ["Authorization", "Content-Type"]

    # Logging
    log_level: str = "INFO"
    log_format: str = "json"

    @property
    def can_run(self) -> bool:
        """Whether workflows can be run here, or only kept and edited."""
        return True

    @property
    def can_serve(self) -> bool:
        """Whether inference flows can be published here, to answer programs."""
        return True

    @property
    def build(self) -> str:
        """Which code exactly, where that is newer than the last release."""
        return ""

    @property
    def can_upload(self) -> bool:
        return True

    @property
    def local_data_dir(self) -> str:
        return os.path.abspath(os.path.expanduser(self.LOCAL_DATA_DIR))

    def database_url(self, *, use_async: bool) -> str:
        driver = "sqlite+aiosqlite" if use_async else "sqlite+pysqlite"
        url = URL.create(driver, database=os.path.join(self.local_data_dir, "aino.db"))
        return url.render_as_string(hide_password=False)

    @model_validator(mode="after")
    def _use_data_folder(self) -> "Settings":
        self.FILE_STORAGE_PATH = self.FILE_STORAGE_PATH or os.path.join(
            self.local_data_dir, "files"
        )
        self.ARTIFACT_DIR = self.ARTIFACT_DIR or os.path.join(self.local_data_dir, "artifacts")
        return self


settings = Settings()
