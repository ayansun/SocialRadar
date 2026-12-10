"""Live Bluesky source, publication time and owner-scoped tracker names."""
from alembic import op
import sqlalchemy as sa
revision = "c91a6f2012de"
down_revision = "b72f4d9190ab"
branch_labels = None
depends_on = None

def upgrade():
    op.drop_constraint("ck_posts_source", "posts", type_="check")
    op.create_check_constraint("ck_posts_source", "posts", "source IN ('manual', 'demo', 'bluesky')")
    for column in ("external_id", "author"):
        op.alter_column("posts", column, type_=sa.String(2048), existing_type=sa.String(100))
    op.add_column("posts", sa.Column("published_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("trackers", sa.Column("last_scanned_at", sa.DateTime(timezone=True), nullable=True))
    op.drop_index("uq_trackers_name_lower", table_name="trackers")
    op.create_index("uq_trackers_name_lower", "trackers", ["owner_id", sa.text("lower(name)")], unique=True)

def downgrade():
    # PostgreSQL rejects incompatible live-source rows/long IDs/duplicate
    # global names rather than silently deleting or truncating user data.
    op.drop_index("uq_trackers_name_lower", table_name="trackers")
    op.create_index("uq_trackers_name_lower", "trackers", [sa.text("lower(name)")], unique=True)
    op.drop_constraint("ck_posts_source", "posts", type_="check")
    op.create_check_constraint("ck_posts_source", "posts", "source IN ('manual', 'demo')")
    for column in ("external_id", "author"):
        op.alter_column("posts", column, type_=sa.String(100), existing_type=sa.String(2048))
    op.drop_column("posts", "published_at")
    op.drop_column("trackers", "last_scanned_at")
