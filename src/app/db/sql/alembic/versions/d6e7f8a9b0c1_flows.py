"""Flows: projects of another kind, and their published versions

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
Create Date: 2026-12-22 17:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d6e7f8a9b0c1"
down_revision: str | None = "c5d6e7f8a9b0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ID = sa.Uuid(as_uuid=False)
_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "projects", sa.Column("kind", sa.String(20), nullable=False, server_default="project")
    )
    op.create_table(
        "flow_versions",
        sa.Column("id", _ID, primary_key=True),
        sa.Column(
            "project_id", _ID, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("nodes", _JSON, nullable=False),
        sa.Column("inputs", _JSON, nullable=False),
        sa.Column("outputs", _JSON, nullable=False),
        *(
            sa.Column(n, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)
            for n in ("created_at", "updated_at")
        ),
        sa.UniqueConstraint("project_id", "number", name="uq_flow_versions_number"),
    )
    op.create_index("ix_flow_versions_project_id", "flow_versions", ["project_id"])


def downgrade() -> None:
    op.drop_table("flow_versions")
    op.execute("DELETE FROM projects WHERE kind = 'flow'")
    op.drop_column("projects", "kind")
