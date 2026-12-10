"""Bounded assistant usage and request-only trackers."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision = "e18ac671a302"
down_revision = "d04ba92e531c"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("trackers", sa.Column("request_only", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_table("assistant_usage",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("response", JSONB(), nullable=True))
    op.create_index("ix_assistant_usage_user_id", "assistant_usage", ["user_id"])


def downgrade():
    op.drop_table("assistant_usage")
    op.drop_column("trackers", "request_only")
