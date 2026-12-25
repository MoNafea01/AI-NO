"""When runs and their steps began and ended, and how far they are.

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
"""

import sqlalchemy as sa
from alembic import op

revision = "c3d4e5f6a7b8"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("workflow_runs", "workflow_steps"):
        for name in ("started_at", "finished_at"):
            op.add_column(table, sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.add_column("workflow_runs", sa.Column("to_run", sa.Integer(), nullable=True))
    op.add_column("workflow_steps", sa.Column("progress", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("workflow_steps", "progress")
    op.drop_column("workflow_runs", "to_run")
    for table in ("workflow_runs", "workflow_steps"):
        for name in ("finished_at", "started_at"):
            op.drop_column(table, name)
