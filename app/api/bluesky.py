from fastapi import APIRouter, Depends, Query

from app.dependencies import get_current_user
from app.errors import BusinessRuleError
from app.schemas.bluesky import BlueskySearchResponse
from app.schemas.common import ErrorResponse
from app.services import bluesky_service

router = APIRouter(
    prefix="/api/bluesky", tags=["Bluesky"], dependencies=[Depends(get_current_user)]
)


@router.get(
    "/search",
    response_model=BlueskySearchResponse,
    summary="Search real public Bluesky posts",
    description="Reads app.bsky.feed.searchPosts from the official AppView. Results are live previews, not saved posts.",
    responses={code: {"model": ErrorResponse} for code in (401, 429, 502, 504)},
)
def search_posts(
    q: str = Query(min_length=1, max_length=300, description="Keyword or Bluesky search query"),
    limit: int = Query(default=20, ge=1, le=50),
):
    query = q.strip()
    if not query:
        raise BusinessRuleError("Enter a keyword to search Bluesky")
    return bluesky_service.search_posts(query, limit)
