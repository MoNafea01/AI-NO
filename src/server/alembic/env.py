"""Runs the migrations of the server's own tables, after those of the app."""

import server  # noqa: F401, I001 — first, as it sets the settings
from alembic import context
from app.core.config import settings
from app.db.sql.setup import make_engine
from server.models import ServerBase


def is_ours(_object, name, type_, _reflected, _compare_to) -> bool:
    return type_ != "table" or name in ServerBase.metadata.tables


def run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=ServerBase.metadata,
        include_object=is_ours,
        version_table="alembic_version_server",
    )
    with context.begin_transaction():
        context.run_migrations()


if "connection" in context.config.attributes:  # called by server/migrate.py
    run(context.config.attributes["connection"])
else:
    engine = make_engine(settings.database_url(use_async=False))
    with engine.connect() as connection:
        run(connection)
    engine.dispose()
