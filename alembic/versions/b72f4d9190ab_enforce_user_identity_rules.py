"""Enforce the same account identity rules as case-insensitive login.

Revision ID: b72f4d9190ab
Revises: 8ab45c387b5a
"""

from alembic import op
import sqlalchemy as sa

revision = "b72f4d9190ab"
down_revision = "8ab45c387b5a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Do not silently merge or delete existing accounts. If an older database
    # contains conflicting identities, PostgreSQL stops this migration so the
    # owner can resolve them explicitly before retrying.
    op.create_index("uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True)
    op.create_index("uq_users_username_lower", "users", [sa.text("lower(username)")], unique=True)
    op.create_check_constraint("ck_users_role", "users", "role IN ('user', 'admin')")


def downgrade() -> None:
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.drop_index("uq_users_username_lower", table_name="users")
    op.drop_index("uq_users_email_lower", table_name="users")
