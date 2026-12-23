"""Projects no longer keep a model and a dataset typed by hand; both are read from their nodes.

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
"""

import sqlalchemy as sa
from alembic import op

revision = "d2e3f4a5b6c7"
down_revision = "c1d2e3f4a5b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as table:
        table.drop_column("model")
        table.drop_column("dataset")


def downgrade() -> None:
    with op.batch_alter_table("projects") as table:
        table.add_column(sa.Column("model", sa.String(length=255), nullable=True))
        table.add_column(sa.Column("dataset", sa.String(length=255), nullable=True))
