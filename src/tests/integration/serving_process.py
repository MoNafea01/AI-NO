"""What ``server/model_process.py`` does, with the SQLite database of a test."""

import os

from server.model_process import run as real


def run(connection) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.db.sql.setup import make_engine
    from app.engine.repositories import db

    engine = make_engine(os.environ["DATABASE_URL"].replace("+aiosqlite", ""))
    db._SyncSessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    real(connection)
