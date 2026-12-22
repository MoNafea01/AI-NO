"""The migrations make what the models describe, and opening a database again keeps its rows."""

import sqlite3

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.db.sql.models import SQLAlchemyBase
from app.db.sql.setup import make_engine, prepare_local_database


def test_the_migrations_make_what_the_models_describe(tmp_path):
    url = f"sqlite:///{(tmp_path / 'aino.db').as_posix()}"
    prepare_local_database(url)
    engine = make_engine(url)
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        assert compare_metadata(context, SQLAlchemyBase.metadata) == []
    engine.dispose()


def test_opening_a_local_database_again_keeps_its_rows(tmp_path):
    file = tmp_path / "aino.db"
    url = f"sqlite:///{file.as_posix()}"
    prepare_local_database(url)
    with sqlite3.connect(file) as db:
        db.execute(
            "INSERT INTO users (id, email, hashed_password, is_active) VALUES ('u', 'e', '!', 1)"
        )
    db.close()
    prepare_local_database(url)
    with sqlite3.connect(file) as db:
        assert db.execute("SELECT id, is_admin FROM users").fetchall() == [("u", 0)]
    db.close()
