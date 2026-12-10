"""Reusable public-post fixtures; never production data."""
from datetime import timedelta
from app.models import Tracker
from app.models.mixins import utcnow
from app.schemas.bluesky import BlueskyPost


def preview(key="1", text="Looking for a website developer. Budget $500"):
    return BlueskyPost(uri=f"at://did:plc:test/app.bsky.feed.post/{key}", author="real.bsky.social",
        text=text, url=f"https://bsky.app/profile/did:plc:test/post/{key}", created_at=utcnow())


def release_cooldown(test_session, tracker_id):
    with test_session() as db:
        db.get(Tracker, tracker_id).last_scanned_at = utcnow() - timedelta(minutes=2)
        db.commit()

