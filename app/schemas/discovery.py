from datetime import datetime
from pydantic import BaseModel


class DiscoveryResponse(BaseModel):
    queries: list[str]
    keywords_not_searched: int
    checked: int
    imported: int
    duplicates: int
    rejected: int
    matches_created: int
    notifications_created: int
    scanned_at: datetime
    since: datetime
    until: datetime
    candidates: int
    limited: bool
