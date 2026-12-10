"""Restart-safe monitoring. A scheduler tick is independent of browser sessions."""
from datetime import timedelta, timezone
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from pydantic import ValidationError
from app.database import SessionLocal, engine
from app.models import Match, Post, Tracker
from app.models.mixins import utcnow
from app.schemas.post import PostCreate
from app.services import bluesky_service, matching_service
from app.services.intent_service import detect_request

INTERVAL_SECONDS = 600
BATCH_SIZE = 3
LOCK_ID = 628104813
DONE = "__complete__"


def process_tracker(db, tracker_id):
    # Serialize settings changes, manual scans and successful checkpoint writes.
    # PostgreSQL rolls back both imports and checkpoints on failure.
    tracker = db.scalar(select(Tracker).where(Tracker.id == tracker_id).with_for_update())
    now = utcnow()
    if not tracker or not tracker.monitoring_enabled or not tracker.is_active or 'bluesky' not in tracker.platforms:
        return None
    if tracker.monitoring_next_run_at and tracker.monitoring_next_run_at > now:
        return None
    if not tracker.monitoring_window_end:
        tracker.monitoring_window_end = now
    window_end = tracker.monitoring_window_end
    watermark = tracker.monitoring_watermark or tracker.monitoring_started_at
    cursors = dict(tracker.monitoring_cursors or {})
    summary = dict(checked=0, rejected=0, duplicates=0, imported=0, matches_created=0)
    for query in tracker.keywords[:3]:
        if cursors.get(query) == DONE:
            continue
        page = bluesky_service.search_posts(query, 100,
            since=watermark-timedelta(minutes=2), until=window_end, cursor=cursors.get(query))
        for preview in page.posts:
            summary['checked'] += 1
            published = preview.created_at
            if published and published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
            if not published or published < tracker.monitoring_started_at or published > window_end:
                summary['rejected'] += 1
                continue
            if not detect_request(preview.text, tracker.keywords)[0]:
                summary['rejected'] += 1
                continue
            try:
                data = PostCreate(platform='bluesky', external_id=preview.uri,
                                  author=preview.author, text=preview.text, url=preview.url)
            except ValidationError:
                summary['rejected'] += 1
                continue
            candidate = Post(**data.model_dump(mode='json'), source='bluesky', published_at=published)
            keywords = matching_service.find_matched_keywords(tracker, candidate)
            if not keywords:
                summary['rejected'] += 1
                continue
            post = db.scalar(select(Post).where(Post.platform == 'bluesky', Post.external_id == preview.uri))
            if post is None:
                try:
                    with db.begin_nested():
                        db.add(candidate)
                        db.flush()
                    post = candidate
                    summary['imported'] += 1
                except IntegrityError:
                    post = db.scalar(select(Post).where(Post.platform == 'bluesky', Post.external_id == preview.uri))
                    if post is None:
                        raise
            else:
                summary['duplicates'] += 1
            # A manually supplied record cannot impersonate an API-verified
            # original with the same URI. Upgrade it from the canonical preview.
            if post.source != 'bluesky':
                for field in ('author', 'text', 'url', 'published_at', 'source'):
                    setattr(post, field, getattr(candidate, field))
            if matching_service.find_match(db, tracker.id, post.id) is None:
                # Manual ingestion can race a tick. A duplicate is harmless and
                # its savepoint also removes the uncommitted notification.
                try:
                    with db.begin_nested():
                        matching_service._create_match(db, tracker, post, keywords)
                    summary['matches_created'] += 1
                except IntegrityError:
                    if matching_service.find_match(db, tracker.id, post.id) is None:
                        raise
        cursors[query] = page.cursor or DONE
    complete = all(cursors.get(query) == DONE for query in tracker.keywords[:3])
    if complete:
        tracker.monitoring_watermark = window_end
        tracker.monitoring_window_end = None
        cursors = {}
    tracker.monitoring_cursors = cursors
    tracker.monitoring_last_attempt_at = now
    tracker.monitoring_last_error = None
    tracker.monitoring_last_summary = {**summary, 'catching_up': not complete}
    tracker.monitoring_next_run_at = now + timedelta(seconds=INTERVAL_SECONDS)
    tracker.last_scanned_at = now
    db.commit()
    return summary


def run_due(session_factory=SessionLocal, db_engine=engine):
    """One bounded tick. Advisory lock prevents overlapping scheduler workers."""
    with db_engine.connect() as lock:
        acquired = lock.scalar(text('SELECT pg_try_advisory_lock(:key)'), {'key': LOCK_ID})
        if not acquired:
            return {'status': 'busy', 'processed': 0, 'failed': 0}
        try:
            with session_factory() as db:
                ids = list(db.scalars(select(Tracker.id).where(
                    Tracker.monitoring_enabled, Tracker.is_active,
                    Tracker.platforms.contains(['bluesky']),
                    (Tracker.monitoring_next_run_at.is_(None)) | (Tracker.monitoring_next_run_at <= utcnow()),
                ).order_by(Tracker.monitoring_next_run_at.asc().nullsfirst(), Tracker.id).limit(BATCH_SIZE)))
            processed = failed = 0
            for tracker_id in ids:
                try:
                    with session_factory() as db:
                        if process_tracker(db, tracker_id) is not None:
                            processed += 1
                except Exception as error:
                    failed += 1
                    # Only known safe public errors are persisted. Never save
                    # URLs, connection strings, tokens or upstream response bodies.
                    from app.errors import AppError
                    message = error.message if isinstance(error, AppError) else 'Monitoring failed; it will retry automatically'
                    with session_factory() as db:
                        tracker = db.get(Tracker, tracker_id)
                        if tracker:
                            tracker.monitoring_last_attempt_at = utcnow()
                            tracker.monitoring_last_error = message
                            tracker.monitoring_next_run_at = utcnow() + timedelta(seconds=INTERVAL_SECONDS)
                            db.commit()
            return {'status': 'ok' if not failed else 'partial', 'processed': processed, 'failed': failed}
        finally:
            lock.execute(text('SELECT pg_advisory_unlock(:key)'), {'key': LOCK_ID})
            lock.commit()
