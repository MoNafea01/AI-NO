"""The migrations make what the models describe, and opening a database again keeps its rows."""

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import text

from app.db.sql import setup
from app.db.sql.models import SQLAlchemyBase
from server.migrate import migrate
from server.models import ServerBase

PROJECT = "INSERT INTO projects (id, user_id, name) VALUES ('p', 'u', 'mine')"


def _differences(engine, base, version_table="alembic_version"):
    def ours(_object, name, type_, *_):
        return type_ != "table" or name in base.metadata.tables

    options = {"compare_type": True, "include_object": ours, "version_table": version_table}
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts=options)
        return compare_metadata(context, base.metadata)


def test_a_new_local_database_has_no_accounts(tmp_path):
    url = f"sqlite:///{(tmp_path / 'aino.db').as_posix()}"
    setup.prepare_local_database(url)
    engine = setup.make_engine(url)
    assert _differences(engine, SQLAlchemyBase) == []
    with engine.connect() as connection:
        found = connection.execute(text("SELECT name FROM sqlite_master")).scalars().all()
    engine.dispose()
    assert not {"accounts", "refresh_tokens"} & set(found)


def test_a_database_from_before_loses_the_account_but_no_project(tmp_path):
    file = tmp_path / "aino.db"
    url = f"sqlite:///{file.as_posix()}"
    engine = setup.make_engine(url)
    config = Config()
    config.set_main_option("script_location", str(Path(setup.__file__).parent / "alembic"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "e3f4a5b6c7d8")
        connection.exec_driver_sql(
            "INSERT INTO users (id, email, hashed_password, is_active, preferences)"
            " VALUES ('u', 'local@localhost', '!', 1, '{\"device\": \"cpu\"}')"
        )
        connection.exec_driver_sql(PROJECT)
    engine.dispose()

    for _ in range(2):  # the second time there is nothing left to do
        setup.prepare_local_database(url)
        with closing(sqlite3.connect(file)) as db:
            assert db.execute("SELECT id, user_id, name FROM projects").fetchall() == [
                ("p", "u", "mine")
            ]
            assert db.execute("SELECT id, preferences FROM users").fetchall() == [
                ("u", '{"device": "cpu"}')
            ]
            columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
    assert columns == {"id", "preferences", "created_at", "updated_at"}


def _servers_database(tmp_path):
    """A schema of its own in the test PostgreSQL, or a file."""
    url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL") or ""
    if not url.startswith("postgresql"):
        return setup.make_engine(f"sqlite:///{(tmp_path / 'server.db').as_posix()}"), None
    url = url.replace("+asyncpg", "+psycopg2")
    admin = setup.make_engine(url)
    with admin.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS migrations_test CASCADE"))
        connection.execute(text("CREATE SCHEMA migrations_test"))
    options = {"options": "-csearch_path=migrations_test"}
    return setup.make_engine(url, connect_args=options), admin


def test_the_server_adds_its_tables_to_those_of_the_app(tmp_path):
    engine, admin = _servers_database(tmp_path)
    try:
        migrate(engine)
        migrate(engine)  # every container does it when it starts
        assert _differences(engine, SQLAlchemyBase) == []
        assert _differences(engine, ServerBase, "alembic_version_server") == []
    finally:
        engine.dispose()
        if admin is not None:
            with admin.begin() as connection:
                connection.execute(text("DROP SCHEMA migrations_test CASCADE"))
            admin.dispose()


def test_the_alembic_command_leaves_the_users_own_database_alone(monkeypatch):
    monkeypatch.delenv("LOCAL_DATA_DIR", raising=False)
    done = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=Path(__file__).parents[2] / "app" / "db" / "sql",
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode != 0 and "Set LOCAL_DATA_DIR" in done.stderr
