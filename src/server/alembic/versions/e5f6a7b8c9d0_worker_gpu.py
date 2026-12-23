"""The GPU that the worker found when it started.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
"""

import sqlalchemy as sa
from alembic import op

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "worker_gpu",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("gpu", sa.String(200)),
        sa.Column("reason", sa.String(200)),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("worker_gpu")
