from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, ForeignKey, Index, String, Text, false, func, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.mixins import created_at_column, utcnow


class Tracker(Base):
    """A saved search: keywords to look for on selected platforms."""

    __tablename__ = "trackers"
    # Bridge release: retain schema metadata for Alembic, but never map or
    # read/write retired columns. Once this release is live they can be dropped
    # without breaking the instance being replaced during the next deployment.
    __mapper_args__ = {"exclude_properties": ['monitoring_enabled', 'monitoring_started_at', 'monitoring_watermark', 'monitoring_window_end', 'monitoring_cursors', 'monitoring_next_run_at', 'monitoring_last_attempt_at', 'monitoring_last_error', 'monitoring_last_summary'], "eager_defaults": False}
    __table_args__ = (
        CheckConstraint("jsonb_array_length(keywords) > 0", name="ck_trackers_keywords_not_empty"),
        CheckConstraint("jsonb_array_length(platforms) > 0", name="ck_trackers_platforms_not_empty"),
        Column("monitoring_enabled", Boolean(), nullable=False, server_default=false()),
        Column("monitoring_cursors", JSONB(), nullable=False, server_default='{}'),
        Column("monitoring_last_error", Text(), nullable=True),
        Column("monitoring_last_summary", JSONB(), nullable=True),
        Column("monitoring_started_at", DateTime(timezone=True), nullable=True),
        Column("monitoring_watermark", DateTime(timezone=True), nullable=True),
        Column("monitoring_window_end", DateTime(timezone=True), nullable=True),
        Column("monitoring_next_run_at", DateTime(timezone=True), nullable=True),
        Column("monitoring_last_attempt_at", DateTime(timezone=True), nullable=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    # The user who owns this tracker. NULL only for trackers created before
    # authentication existed; only an admin can see those.
    owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    keywords: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    excluded_keywords: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    platforms: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    request_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    last_scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False
    )

    # One tracker -> many matches. Deleting a tracker deletes its matches
    # (and, through them, their notifications).
    matches: Mapped[list["Match"]] = relationship(  # noqa: F821
        back_populates="tracker", cascade="all, delete-orphan", passive_deletes=True
    )


# Tracker names are unique per owner, ignoring letter case.
Index("uq_trackers_name_lower", Tracker.owner_id, func.lower(Tracker.name), unique=True)
