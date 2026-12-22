"""Flows in workflows: which frame a node is in, and what it was made from

Revision ID: e7f8a9b0c1d2
Revises: d6e7f8a9b0c1
Create Date: 2026-12-22 19:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7f8a9b0c1d2"
down_revision: str | None = "d6e7f8a9b0c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ID = sa.Uuid(as_uuid=False)


def upgrade() -> None:
    op.add_column("nodes", sa.Column("origin_id", _ID, nullable=True))
    if op.get_bind().dialect.name == "sqlite":  # it can only add the key with the column
        op.execute(
            "ALTER TABLE nodes ADD COLUMN parent_id CHAR(32)"
            " REFERENCES nodes (id) ON DELETE CASCADE"
        )
    else:
        op.add_column("nodes", sa.Column("parent_id", _ID, nullable=True))
        op.create_foreign_key(
            "fk_nodes_parent_id", "nodes", "nodes", ["parent_id"], ["id"], ondelete="CASCADE"
        )
    op.create_index("ix_nodes_parent_id", "nodes", ["parent_id"])


def downgrade() -> None:
    op.execute("DELETE FROM nodes WHERE parent_id IS NOT NULL OR node_name = 'flow'")
    op.drop_index("ix_nodes_parent_id", "nodes")
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("nodes", recreate="always") as nodes:
            nodes.drop_column("parent_id")
            nodes.drop_column("origin_id")
    else:
        op.drop_column("nodes", "parent_id")
        op.drop_column("nodes", "origin_id")
