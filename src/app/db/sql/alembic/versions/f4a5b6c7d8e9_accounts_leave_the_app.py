"""Users only own things here. Accounts and tokens are in tables of the server.

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
"""

from alembic import op

revision = "f4a5b6c7d8e9"
down_revision = "e3f4a5b6c7d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("refresh_tokens")
    op.drop_index("ix_users_email", table_name="users")
    with op.batch_alter_table("users") as table:
        for column in ("email", "hashed_password", "is_active", "is_admin"):
            table.drop_column(column)


def downgrade() -> None:
    raise NotImplementedError("The accounts are gone")
