"""What each version answered to the examples, in place of its score when it was published.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None

_JSON = JSONB().with_variant(sa.JSON(), "sqlite")


def upgrade() -> None:
    with op.batch_alter_table("inference_versions") as table:
        table.drop_column("score")
        table.add_column(sa.Column("tried", _JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("inference_versions") as table:
        table.drop_column("tried")
        table.add_column(sa.Column("score", _JSON, nullable=True))
