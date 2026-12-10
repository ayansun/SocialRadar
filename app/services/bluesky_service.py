"""Read real public posts from the official Bluesky AppView, without credentials.

Search is a read-only preview: it never inserts demo posts, changes trackers,
or sends the SocialRadar JWT to Bluesky.
"""

import re
from datetime import datetime
from urllib.parse import quote

import httpx

from app.errors import AppError
from app.schemas.bluesky import BlueskyPost, BlueskySearchResponse

# Both hosts are official AppViews. The public CDN currently rejects search
# with HTTP 403; the direct AppView serves public search without credentials.
SEARCH_URL = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts"
TIMEOUT = httpx.Timeout(10.0, connect=4.0)
POST_URI = re.compile(r"^at://(did:[a-z0-9]+:[A-Za-z0-9._:%-]+)/app\.bsky\.feed\.post/([A-Za-z0-9._~:-]+)$")


class BlueskyUnavailableError(AppError):
    status_code = 502


class BlueskyTimeoutError(AppError):
    status_code = 504


class BlueskyRateLimitError(AppError):
    status_code = 429


def _post_preview(raw: object) -> BlueskyPost | None:
    if not isinstance(raw, dict):
        return None
    uri = raw.get("uri")
    record, author = raw.get("record"), raw.get("author")
    match = POST_URI.fullmatch(uri) if isinstance(uri, str) else None
    if not match or not isinstance(record, dict) or not isinstance(author, dict):
        return None
    text, handle = record.get("text"), author.get("handle")
    if not isinstance(text, str) or not isinstance(handle, str) or not handle:
        return None
    created_at = None
    if isinstance(record.get("createdAt"), str):
        try:
            created_at = datetime.fromisoformat(record["createdAt"].replace("Z", "+00:00"))
        except ValueError:
            pass

    def count(key: str) -> int:
        value = raw.get(key)
        return max(0, value) if type(value) is int else 0

    did, rkey = match.groups()
    return BlueskyPost(
        uri=uri,
        author=handle,
        display_name=author.get("displayName") if isinstance(author.get("displayName"), str) else None,
        text=text,
        # Construct the link from the AT URI; never trust an upstream URL.
        url=f"https://bsky.app/profile/{quote(did, safe=':')}/post/{quote(rkey, safe='')}",
        created_at=created_at,
        like_count=count("likeCount"),
        repost_count=count("repostCount"),
        reply_count=count("replyCount"),
    )


def search_posts(query: str, limit: int = 20, *, since: datetime | None = None,
                 until: datetime | None = None, cursor: str | None = None) -> BlueskySearchResponse:
    params = {"q": query, "limit": limit, "sort": "latest"}
    if since is not None:
        params['since'] = since.isoformat()
    if until is not None:
        params['until'] = until.isoformat()
    if cursor:
        params['cursor'] = cursor
    try:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=False) as client:
            response = client.get(
                SEARCH_URL,
                params=params,
                headers={"Accept": "application/json"},
            )
        if response.status_code == 429:
            raise BlueskyRateLimitError("Bluesky search rate limit reached. Please try again shortly.")
        if response.status_code != 200:
            raise BlueskyUnavailableError("Bluesky search is temporarily unavailable. Please try again.")
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("posts"), list):
            raise ValueError("Invalid post list")
        posts = [post for raw in payload["posts"][:limit] if (post := _post_preview(raw)) is not None]
        if payload["posts"] and not posts:
            raise ValueError("Invalid posts")
        return BlueskySearchResponse(
            query=query,
            posts=posts,
            cursor=payload.get("cursor") if isinstance(payload.get("cursor"), str) else None,
        )
    except httpx.TimeoutException:
        raise BlueskyTimeoutError("Bluesky took too long to respond. Please try again.") from None
    except (httpx.RequestError, ValueError):
        raise BlueskyUnavailableError("Bluesky returned an unreadable response or could not be reached. Please try again.") from None
