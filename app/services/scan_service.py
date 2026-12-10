"""Bounded, on-demand Bluesky scans; no hidden background monitoring."""
from datetime import timedelta, timezone
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from pydantic import ValidationError
from app.errors import BusinessRuleError, ConflictError, NotFoundError
from app.models import Post, Tracker
from app.models.mixins import utcnow
from app.schemas.post import PostCreate
from app.services.common import ensure_access
from app.services import bluesky_service, matching_service

MAX_QUERIES = 3
RESULTS_PER_QUERY = 20
COOLDOWN_SECONDS = 60


def _tracker(db, user, tracker_id, lock=False):
    query = select(Tracker).where(Tracker.id == tracker_id).execution_options(populate_existing=True)
    if lock:
        query = query.with_for_update()
    tracker = db.scalar(query)
    if tracker is None:
        raise NotFoundError("Tracker not found")
    ensure_access(user, tracker.owner_id)
    if not tracker.is_active or "bluesky" not in tracker.platforms:
        raise BusinessRuleError("Activate a Bluesky tracker before scanning")
    if tracker.last_scanned_at and utcnow() - tracker.last_scanned_at < timedelta(seconds=COOLDOWN_SECONDS):
        raise ConflictError("Please wait 60 seconds between successful scans of this tracker")
    return tracker


def scan_tracker(db: Session, user, tracker_id: int):
    tracker = _tracker(db, user, tracker_id)
    settings = (list(tracker.keywords), list(tracker.excluded_keywords), tracker.updated_at)
    queries = settings[0][:MAX_QUERIES]
    # Don't hold a database row lock during network calls. Upstream failure
    # leaves all stored posts, leads and the last successful scan untouched.
    previews = {}
    for query in queries:
        for post in bluesky_service.search_posts(query, RESULTS_PER_QUERY).posts:
            previews[post.uri] = post
    tracker = _tracker(db, user, tracker_id, lock=True)
    if (tracker.keywords, tracker.excluded_keywords, tracker.updated_at) != settings:
        raise ConflictError("Tracker changed during the scan. Please scan again")
    imported = duplicates = rejected = created = 0
    for preview in previews.values():
        try:
            data = PostCreate(platform="bluesky", external_id=preview.uri,
                              author=preview.author, text=preview.text, url=preview.url)
        except ValidationError:
            rejected += 1
            continue
        published = preview.created_at
        if published and published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        candidate = Post(**data.model_dump(mode="json"), source="bluesky", published_at=published)
        keywords = matching_service.find_matched_keywords(tracker, candidate)
        if not keywords:
            rejected += 1
            continue
        post = db.scalar(select(Post).where(Post.platform == "bluesky", Post.external_id == preview.uri))
        if post is None:
            try:
                with db.begin_nested():
                    db.add(candidate)
                    db.flush()
                post = candidate
                imported += 1
            except IntegrityError:
                post = db.scalar(select(Post).where(Post.platform == "bluesky", Post.external_id == preview.uri))
                if post is None:
                    raise
                duplicates += 1
        else:
            duplicates += 1
        if matching_service.find_match(db, tracker.id, post.id) is None:
            matching_service._create_match(db, tracker, post, keywords)
            created += 1
    tracker.last_scanned_at = utcnow()
    result = dict(queries=queries, keywords_not_searched=max(0, len(settings[0])-MAX_QUERIES),
                  checked=len(previews), imported=imported, duplicates=duplicates, rejected=rejected,
                  matches_created=created, notifications_created=created, scanned_at=tracker.last_scanned_at)
    db.commit()
    return result
