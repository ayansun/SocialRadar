"""Durable, opt-in monitoring checkpoints and status."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision = "d04ba92e531c"
down_revision = "c91a6f2012de"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('trackers', sa.Column('monitoring_enabled', sa.Boolean(), nullable=False, server_default=sa.false()))
    for name in ('monitoring_started_at', 'monitoring_watermark', 'monitoring_window_end',
                 'monitoring_next_run_at', 'monitoring_last_attempt_at'):
        op.add_column('trackers', sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.add_column('trackers', sa.Column('monitoring_cursors', postgresql.JSONB(), nullable=False, server_default='{}'))
    op.add_column('trackers', sa.Column('monitoring_last_error', sa.Text(), nullable=True))
    op.add_column('trackers', sa.Column('monitoring_last_summary', postgresql.JSONB(), nullable=True))


def downgrade():
    for name in ('monitoring_enabled', 'monitoring_started_at', 'monitoring_watermark',
                 'monitoring_window_end', 'monitoring_cursors', 'monitoring_next_run_at',
                 'monitoring_last_attempt_at', 'monitoring_last_error', 'monitoring_last_summary'):
        op.drop_column('trackers', name)
