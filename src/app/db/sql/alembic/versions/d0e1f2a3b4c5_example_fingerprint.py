"""The fingerprint of the image that an example was made from.

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
"""

import sqlalchemy as sa
from alembic import op

revision = "d0e1f2a3b4c5"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("inference_examples", sa.Column("fingerprint", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("inference_examples", "fingerprint")
