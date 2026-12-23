"""Remember which projects are kept the same as on the server.

Revision ID: c7d8e9f0a1b2
Revises: b6c7d8e9f0a1
"""

import sqlalchemy as sa
from alembic import op

revision = "c7d8e9f0a1b2"
down_revision = "b6c7d8e9f0a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "synced_projects",
        sa.Column("project_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("account", sa.String(600), nullable=False),
        sa.Column("is_on", sa.Boolean(), nullable=False),
        sa.Column("base", sa.String(64), nullable=True),
        sa.Column("problem", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("project_id", "account"),
    )


def downgrade() -> None:
    op.drop_table("synced_projects")
