"""Published versions of inference flows, and what saved models were trained on.

Revision ID: a1b2c3d4e5f6
Revises: e9f0a1b2c3d4
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a1b2c3d4e5f6"
down_revision = "e9f0a1b2c3d4"
branch_labels = None
depends_on = None

_ID = sa.Uuid(as_uuid=False)
_TIME = sa.DateTime(timezone=True)
_JSONB = postgresql.JSONB().with_variant(sa.JSON(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "inference_versions",
        sa.Column("id", _ID, nullable=False),
        sa.Column("project_id", _ID, nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("nodes", _JSONB, nullable=False),
        sa.Column("created_at", _TIME, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", _TIME, server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "number", name="uq_inference_versions_number"),
    )
    op.create_index("ix_inference_versions_project_id", "inference_versions", ["project_id"])
    op.add_column("saved_nodes", sa.Column("trained_on", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("saved_nodes", "trained_on")
    op.drop_table("inference_versions")
