"""Lead processing (Workflow 3).

Every match is a potential client (a lead) with a status. This service
lists leads and controls how their status is allowed to change.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ConflictError, NotFoundError
from app.models import Match, Post, Tracker, User
from app.models.mixins import utcnow
from app.schemas.common import LeadStatus, Platform
from app.services.common import ensure_access, post_view
from app.services.scoring_service import score_post
from app.services.matching_service import find_matched_keywords

# Which statuses a lead can move to from each status.
# Note: dismissed -> contacted is not allowed. A dismissed lead must be
# restored to "new" first.
ALLOWED_TRANSITIONS: dict[str, list[str]] = {
    "new": ["saved", "dismissed"],
    "saved": ["contacted", "dismissed"],
    "contacted": ["dismissed"],
    "dismissed": ["new"],
}


def to_response(db: Session, match: Match, user: User | None = None) -> dict:
    """Add tracker name, post and allowed next statuses to a match."""
    return {
        "id": match.id,
        **score_post(match.post, bool(find_matched_keywords(match.tracker, match.post)), keywords=match.tracker.keywords),
        "tracker_id": match.tracker_id,
        "tracker_name": match.tracker.name,
        "post_id": match.post_id,
        "post": post_view(db, match.post, user),
        "matched_keywords": match.matched_keywords,
        "status": match.status,
        "allowed_statuses": ALLOWED_TRANSITIONS[match.status],
        "created_at": match.created_at,
        "updated_at": match.updated_at,
    }


def _get(db: Session, user: User, match_id: int) -> Match:
    """A lead belongs to the owner of its tracker."""
    match = db.get(Match, match_id)
    if match is None:
        raise NotFoundError("Match not found")
    ensure_access(user, match.tracker.owner_id)
    return match


def list_matches(
    db: Session,
    user: User,
    platform: Platform | None = None,
    tracker_id: int | None = None,
    status: LeadStatus | None = None,
    search: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    """Newest first, with optional filters."""
    if tracker_id is not None:
        tracker = db.get(Tracker, tracker_id)
        if tracker is None:
            raise NotFoundError("Tracker not found")
        ensure_access(user, tracker.owner_id)

    query = select(Match).join(Post, Match.post_id == Post.id).order_by(Match.id.desc())
    if user.role != "admin":  # only leads of the user's own trackers
        query = query.join(Tracker, Match.tracker_id == Tracker.id).where(
            Tracker.owner_id == user.id
        )
    if platform is not None:
        query = query.where(Post.platform == platform.value)
    if tracker_id is not None:
        query = query.where(Match.tracker_id == tracker_id)
    if status is not None:
        query = query.where(Match.status == status.value)
    if search and search.strip():
        needle = search.lower().strip()
        query = query.where(
            (Post.text + " " + Post.author).ilike(f"%{_escape_like(needle)}%", escape="\\")
        )
    if limit is not None:
        query = query.limit(limit)
    return [to_response(db, m, user) for m in db.scalars(query)]


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get_match(db: Session, user: User, match_id: int) -> dict:
    return to_response(db, _get(db, user, match_id), user)


def update_status(db: Session, user: User, match_id: int, new_status: LeadStatus) -> dict:
    match = _get(db, user, match_id)
    current = match.status

    # Repeating the same status is harmless: nothing changes.
    if new_status.value == current:
        return to_response(db, match, user)

    if new_status.value not in ALLOWED_TRANSITIONS[current]:
        raise ConflictError(
            f"Invalid lead status transition: {current} -> {new_status.value}"
        )

    match.status = new_status.value
    match.updated_at = utcnow()
    db.commit()
    return to_response(db, match, user)
