"""Bring the server's database up to date: ``python -m server.migrate``."""

from pathlib import Path

from sqlalchemy import Engine, text

from app.core.config import settings
from app.db.sql import setup


def migrate(engine: Engine) -> None:
    """The tables of the app first: the server's own refer to them."""
    with engine.begin() as connection:
        if engine.dialect.name == "postgresql":
            # Every container migrates when it starts; let the first one finish.
            connection.execute(text("SELECT pg_advisory_xact_lock(741852963)"))
        setup.migrate(connection)
        setup.migrate(connection, Path(__file__).parent / "alembic")


if __name__ == "__main__":
    migrate(setup.make_engine(settings.database_url(use_async=False)))
    print("The database is up to date")
