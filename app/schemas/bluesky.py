"""Public post previews returned by the Bluesky AppView search API."""

from datetime import datetime

from pydantic import BaseModel


class BlueskyPost(BaseModel):
    uri: str
    author: str
    display_name: str | None = None
    text: str
    url: str
    created_at: datetime | None = None
    like_count: int = 0
    repost_count: int = 0
    reply_count: int = 0


class BlueskySearchResponse(BaseModel):
    query: str
    posts: list[BlueskyPost]
    cursor: str | None = None
