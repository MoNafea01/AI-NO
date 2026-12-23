"""Saved nodes know the format of their file, and the names of a table's columns.

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
"""

import sqlalchemy as sa
from alembic import op

revision = "e3f4a5b6c7d8"
down_revision = "d2e3f4a5b6c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("saved_nodes") as table:
        table.add_column(
            sa.Column("format", sa.String(length=10), server_default="joblib", nullable=False)
        )
        table.add_column(sa.Column("columns", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("saved_nodes") as table:
        table.drop_column("columns")
        table.drop_column("format")
