"""Runs the migrations of the app's tables, which the server has too."""

import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context

sys.path.append(str(Path(__file__).resolve().parents[4]))

from app.core.config import settings  # noqa: E402
from app.db.sql.models import SQLAlchemyBase  # noqa: E402
from app.db.sql.setup import make_engine  # noqa: E402


def run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=SQLAlchemyBase.metadata,
        render_as_batch=connection.dialect.name == "sqlite",  # it cannot alter columns in place
    )
    with context.begin_transaction():
        context.run_migrations()


if "connection" in context.config.attributes:  # called by setup.migrate
    run(context.config.attributes["connection"])
elif "LOCAL_DATA_DIR" not in os.environ:
    # The alembic command, while writing a migration.
    sys.exit("Set LOCAL_DATA_DIR to a folder for trying things: ~/.aino has your own projects")
else:
    fileConfig(context.config.config_file_name)
    os.makedirs(settings.local_data_dir, exist_ok=True)
    engine = make_engine(settings.database_url(use_async=False))
    with engine.connect() as connection:
        run(connection)
    engine.dispose()
