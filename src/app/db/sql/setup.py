"""Engine creation for both databases, and first-run setup of the local one."""

import logging
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

logger = logging.getLogger(__name__)


def _prepare_sqlite(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _on_connect(connection, _record):
        cursor = connection.cursor()
        # Off by default in SQLite; without it nothing is deleted in cascade.
        cursor.execute("PRAGMA foreign_keys = ON")
        # Lets the server read while the worker process writes.
        cursor.execute("PRAGMA journal_mode = WAL")
        cursor.execute("PRAGMA synchronous = NORMAL")
        cursor.close()


def _options(url: str, options: dict) -> dict:
    if url.startswith("sqlite"):
        # Writers take turns; wait for ours instead of failing at once.
        return {"connect_args": {"timeout": 30}, **options}
    return options


def make_engine(url: str, **options) -> Engine:
    engine = create_engine(url, **_options(url, options))
    if engine.dialect.name == "sqlite":
        _prepare_sqlite(engine)
    return engine


def make_async_engine(url: str, **options) -> AsyncEngine:
    engine = create_async_engine(url, **_options(url, options))
    if engine.dialect.name == "sqlite":
        _prepare_sqlite(engine.sync_engine)
    return engine


def prepare_local_database(url: str) -> None:
    """Create the local edition's database, or upgrade an existing one.

    A new database is created straight from the models: the migrations up to
    this point were written for PostgreSQL.  Later ones run on both.
    """
    from alembic import command
    from alembic.config import Config

    from app.db.sql.models import SQLAlchemyBase

    folder = Path(__file__).parent
    config = Config(str(folder / "alembic.ini"))
    config.set_main_option("script_location", str(folder / "alembic").replace("%", "%%"))
    engine = make_engine(url)
    try:
        with engine.connect() as connection:
            # A migration that rebuilds a table drops the old one, and SQLite would run the
            # cascades of every row that refers to it.  The keys are checked once, after.
            connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
            connection.commit()
            with connection.begin():
                config.attributes["connection"] = connection
                if inspect(connection).has_table("alembic_version"):
                    command.upgrade(config, "head")
                else:
                    SQLAlchemyBase.metadata.create_all(connection)
                    command.stamp(config, "head")
                    logger.info("Created the local database")
            broken = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
            connection.commit()
            if broken:
                raise RuntimeError(f"The database refers to rows that do not exist: {broken[:5]}")
    finally:
        engine.dispose()
