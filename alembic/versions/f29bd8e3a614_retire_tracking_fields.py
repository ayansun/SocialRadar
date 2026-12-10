"""Drop retired tracking checkpoints after the 0.8.0 bridge is live.

Only obsolete scheduler settings/checkpoints are removed. Customer records,
saved leads, notifications and the on-demand search timestamp are preserved.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "f29bd8e3a614"
down_revision = "e18ac671a302"
branch_labels = None
depends_on = None

DATE_COLUMNS = (
    "monitoring_started_at", "monitoring_watermark", "monitoring_window_end",
    "monitoring_next_run_at", "monitoring_last_attempt_at",
)


def upgrade():
    for name in (*DATE_COLUMNS, "monitoring_enabled", "monitoring_cursors",
                 "monitoring_last_error", "monitoring_last_summary"):
        op.drop_column("trackers", name)


def downgrade():
    # Restore a compatible schema, not retired checkpoint values. All customer
    # records remain intact in both directions; tracking defaults to disabled.
    op.add_column("trackers", sa.Column("monitoring_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("trackers", sa.Column("monitoring_cursors", JSONB(), nullable=False, server_default='{}'))
    op.add_column("trackers", sa.Column("monitoring_last_error", sa.Text(), nullable=True))
    op.add_column("trackers", sa.Column("monitoring_last_summary", JSONB(), nullable=True))
    for name in DATE_COLUMNS:
        op.add_column("trackers", sa.Column(name, sa.DateTime(timezone=True), nullable=True))
