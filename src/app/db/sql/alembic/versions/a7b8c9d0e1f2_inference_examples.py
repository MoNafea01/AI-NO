"""Examples with known answers for inference flows, and how each version did with them.

Revision ID: a7b8c9d0e1f2
Revises: c3d4e5f6a7b8
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "a7b8c9d0e1f2"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None

_ID = sa.Uuid(as_uuid=False)
_JSON = JSONB().with_variant(sa.JSON(), "sqlite")
_TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "inference_examples",
        sa.Column("id", _ID, nullable=False),
        sa.Column("project_id", _ID, nullable=False),
        sa.Column("row", _JSON, nullable=True),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("answer", _JSON, nullable=False),
        sa.Column("created_at", _TIME, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", _TIME, server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_inference_examples_project_id", "inference_examples", ["project_id"])
    op.add_column("inference_versions", sa.Column("score", _JSON, nullable=True))


def downgrade() -> None:
    op.drop_column("inference_versions", "score")
    op.drop_index("ix_inference_examples_project_id", table_name="inference_examples")
    op.drop_table("inference_examples")
