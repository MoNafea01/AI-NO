"""What to call the owner of an account.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
"""

import sqlalchemy as sa
from alembic import op

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Empty for accounts from before: their owners are asked.
    op.add_column("accounts", sa.Column("first_name", sa.String(50)))
    op.add_column("accounts", sa.Column("last_name", sa.String(50)))


def downgrade() -> None:
    op.drop_column("accounts", "last_name")
    op.drop_column("accounts", "first_name")
