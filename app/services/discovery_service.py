"""On-demand, bounded 72-hour discovery of explicit public client requests."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.errors import BusinessRuleError, ConflictError, NotFoundError
from app.models import Post, Tracker
from app.models.mixins import utcnow
from app.schemas.post import PostCreate
from app.services import bluesky_service, matching_service
from app.services.common import ensure_access

MAX_QUERIES = 3
RESULTS_PER_QUERY = 100
COOLDOWN_SECONDS = 60


def _get_tracker(db, user, tracker_id, *, lock=False):
    query = select(Tracker).where(Tracker.id == tracker_id).execution_options(populate_existing=True)
    if lock:
        query = query.with_for_update()
    tracker = db.scalar(query)
    if tracker is None:
        raise NotFoundError("Tracker not found")
    ensure_access(user, tracker.owner_id)
    if not tracker.is_active or "bluesky" not in tracker.platforms:
        raise BusinessRuleError("Activate a Bluesky tracker before searching")
    if tracker.last_scanned_at and utcnow() - tracker.last_scanned_at < timedelta(seconds=COOLDOWN_SECONDS):
        raise ConflictError("Please wait 60 seconds between successful searches of this tracker")
    return tracker


def discover_requests(db, user, tracker_id):
    tracker = _get_tracker(db, user, tracker_id)
    settings = (list(tracker.keywords), list(tracker.excluded_keywords), tracker.updated_at)
    queries = settings[0][:MAX_QUERIES]
    until = utcnow()
    since = until - timedelta(hours=72)
    def search(query):
        return bluesky_service.search_posts(query, RESULTS_PER_QUERY, since=since, until=until)
    # Independent read-only requests run together; never share the DB session.
    with ThreadPoolExecutor(max_workers=3) as executor:
        pages = list(executor.map(search, queries))
    previews = {post.uri: post for page in pages for post in page.posts}
    tracker = _get_tracker(db, user, tracker_id, lock=True)
    if (tracker.keywords, tracker.excluded_keywords, tracker.updated_at) != settings:
        raise ConflictError("Tracker changed during discovery. Search again.")
    imported = duplicates = rejected = created = candidates = 0
    for preview in previews.values():
        published = preview.created_at
        if published and published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        if published is None or not since <= published <= until:
            rejected += 1
            continue
        try:
            data = PostCreate(platform="bluesky", external_id=preview.uri,
                              author=preview.author, text=preview.text, url=preview.url)
        except ValidationError:
            rejected += 1
            continue
        candidate = Post(**data.model_dump(mode="json"), source="bluesky", published_at=published)
        keywords = matching_service.find_matched_keywords(tracker, candidate, discovery=True)
        if not keywords:
            rejected += 1
            continue
        candidates += 1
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
            # Only verified Bluesky records may be reused; never promote a manual
            # record that happened to claim the same identity into a real lead.
            if post.source != "bluesky" or not matching_service.find_matched_keywords(tracker, post, discovery=True):
                rejected += 1
                candidates -= 1
                continue
        if matching_service.find_match(db, tracker.id, post.id) is None:
            matching_service._create_match(db, tracker, post, keywords)
            created += 1
    tracker.last_scanned_at = utcnow()
    result = dict(queries=queries, keywords_not_searched=max(0, len(settings[0])-MAX_QUERIES),
                  checked=len(previews), imported=imported, duplicates=duplicates, rejected=rejected,
                  matches_created=created, notifications_created=created, scanned_at=tracker.last_scanned_at,
                  since=since, until=until, candidates=candidates, limited=any(page.cursor for page in pages))
    db.commit()
    return result
