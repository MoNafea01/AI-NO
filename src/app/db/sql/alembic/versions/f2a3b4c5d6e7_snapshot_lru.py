"""Track when a saved workflow version was last restored.

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-12-21 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2a3b4c5d6e7"
down_revision: str | None = "e1f2a3b4c5d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("workflow_snapshots") as table:
        table.add_column(sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True))

    op.execute(
        sa.text(
            "UPDATE workflow_snapshots SET last_used_at = created_at WHERE last_used_at IS NULL"
        )
    )

    with op.batch_alter_table("workflow_snapshots") as table:
        table.alter_column(
            "last_used_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        )


def downgrade() -> None:
    with op.batch_alter_table("workflow_snapshots") as table:
        table.drop_column("last_used_at")
