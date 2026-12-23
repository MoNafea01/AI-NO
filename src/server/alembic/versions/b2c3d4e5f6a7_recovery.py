"""A question that lets the owner of an account choose a new password.

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
"""

import sqlalchemy as sa
from alembic import op

revision = "b2c3d4e5f6a7"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Accounts from before have no question, so these may be empty.
    op.add_column("accounts", sa.Column("recovery_question", sa.String(200)))
    op.add_column("accounts", sa.Column("hashed_answer", sa.String(255)))
    op.add_column(
        "accounts", sa.Column("wrong_answers", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column("accounts", sa.Column("recovery_blocked_until", sa.DateTime(timezone=True)))


def downgrade() -> None:
    for name in (
        "recovery_blocked_until",
        "wrong_answers",
        "hashed_answer",
        "recovery_question",
    ):
        op.drop_column("accounts", name)
