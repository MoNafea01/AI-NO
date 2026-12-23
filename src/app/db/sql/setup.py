"""Engine creation for both databases, and first-run setup of the local one."""

from pathlib import Path

from sqlalchemy import Connection, Engine, create_engine, event
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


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
    # A hosted database closes connections that were not used for a while.
    return options if "poolclass" in options else {"pool_pre_ping": True, **options}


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


def migrate(connection: Connection, folder: Path = Path(__file__).parent / "alembic") -> None:
    """Run the migrations in ``folder``, in the transaction of ``connection``."""
    from alembic import command
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(folder).replace("%", "%%"))
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


def prepare_local_database(url: str) -> None:
    """Create the database of this computer, or upgrade an existing one."""
    engine = make_engine(url)
    try:
        with engine.connect() as connection:
            # A migration that rebuilds a table drops the old one, and SQLite would run the
            # cascades of every row that refers to it.  The keys are checked once, after.
            connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
            connection.commit()
            with connection.begin():
                migrate(connection)
            broken = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
            connection.commit()
            if broken:
                raise RuntimeError(f"The database refers to rows that do not exist: {broken[:5]}")
    finally:
        engine.dispose()
