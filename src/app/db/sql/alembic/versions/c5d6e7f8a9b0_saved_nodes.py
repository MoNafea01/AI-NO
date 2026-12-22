"""saved_nodes, which have a level, replace node_templates

Nothing is carried over from the old table.

Revision ID: c5d6e7f8a9b0
Revises: b4c5d6e7f8a9
Create Date: 2026-12-22 14:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5d6e7f8a9b0"
down_revision: str | None = "b4c5d6e7f8a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ID = sa.Uuid(as_uuid=False)


def _times() -> list[sa.Column]:
    return [
        sa.Column(n, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)
        for n in ("created_at", "updated_at")
    ]


def upgrade() -> None:
    op.create_table(
        "saved_nodes",
        sa.Column("id", _ID, primary_key=True),
        sa.Column("user_id", _ID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", _ID, sa.ForeignKey("projects.id", ondelete="CASCADE")),
        sa.Column("workflow_id", _ID, sa.ForeignKey("workflows.id", ondelete="CASCADE")),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("node_name", sa.String(255), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("port_type", sa.String(50)),
        sa.Column("path", sa.Text()),
        sa.Column("saver_id", _ID),
        sa.Column(
            "saved_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        *_times(),
    )
    for column in ("user_id", "project_id", "workflow_id"):
        op.create_index(f"ix_saved_nodes_{column}", "saved_nodes", [column])
    op.drop_table("node_templates")


def downgrade() -> None:
    op.create_table(
        "node_templates",
        sa.Column("id", _ID, primary_key=True),
        sa.Column("user_id", _ID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("node_name", sa.String(255), nullable=False),
        sa.Column("type", sa.String(255), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        *_times(),
        sa.UniqueConstraint("user_id", "name", name="uq_node_templates_user_name"),
    )
    op.create_index("ix_node_templates_user_id", "node_templates", ["user_id"])
    op.drop_table("saved_nodes")
