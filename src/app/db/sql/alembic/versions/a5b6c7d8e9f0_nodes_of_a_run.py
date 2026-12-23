"""A run says which nodes it is about, which cannot be edited while it lasts.

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
"""

import sqlalchemy as sa
from alembic import op

revision = "a5b6c7d8e9f0"
down_revision = "f4a5b6c7d8e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("workflow_runs", sa.Column("node_ids", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("workflow_runs", "node_ids")
