"""Serve the node catalog from components.json instead of two tables.

The ``components`` and ``categories`` tables only copied the file, and had to be
synced after every update.  ``nodes.component_id`` pointed at them, and nothing
read it: a node is tied to its catalog entry by ``node_name``.

SQLite cannot drop a column that a foreign key names, so there the table is rebuilt;
the local edition turns foreign keys off while it migrates, so that rebuilding does
not run the cascades of the rows that refer to ``nodes``.  A downgrade brings the
tables back empty; the previous version fills them with ``POST /components/sync-catalog``
(the local edition does it when it starts).

Revision ID: a3b4c5d6e7f8
Revises: f2a3b4c5d6e7
Create Date: 2026-12-22 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a3b4c5d6e7f8"
down_revision: str | None = "f2a3b4c5d6e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_nodes_component_id")
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("nodes", recreate="always") as nodes:
            nodes.drop_column("component_id")
    else:
        op.execute("ALTER TABLE nodes DROP COLUMN component_id")  # and its foreign key
    op.drop_table("components")
    op.drop_table("categories")


def downgrade() -> None:
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=True),
        sa.Column("order", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_table(
        "components",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("displayed_name", sa.String(length=255), nullable=True),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("order", sa.Integer(), nullable=True),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("type", sa.String(length=255), nullable=True),
        sa.Column("task", sa.String(length=255), nullable=True),
        sa.Column("params", _JSON, nullable=True),
        sa.Column("inputs", _JSON, nullable=True),
        sa.Column("outputs", _JSON, nullable=True),
        sa.Column("api_call", sa.String(length=100), nullable=False),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_components_category_id", "components", ["category_id"], unique=False)
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("nodes", recreate="always") as nodes:
            nodes.add_column(sa.Column("component_id", sa.BigInteger(), nullable=True))
            nodes.create_foreign_key(
                "fk_nodes_component_id", "components", ["component_id"], ["id"], ondelete="SET NULL"
            )
    else:
        op.add_column("nodes", sa.Column("component_id", sa.BigInteger(), nullable=True))
        op.create_foreign_key(
            "nodes_component_id_fkey",
            "nodes",
            "components",
            ["component_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("ix_nodes_component_id", "nodes", ["component_id"], unique=False)
