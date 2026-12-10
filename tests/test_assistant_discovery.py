"""Free-only AI configuration and real-source request discovery boundaries."""
import json
from datetime import timedelta
import httpx
import pytest
from sqlalchemy import func, select
from app import config
from app.models import AssistantUsage, Notification, Post, Tracker
from app.models.mixins import utcnow
from app.schemas.bluesky import BlueskySearchResponse
from app.services import assistant_service, bluesky_service
from app.services.intent_service import detect_request
from tests.conftest import create_tracker, create_post
from tests.test_radar import preview, release_cooldown

SUGGESTION = {"name": "Web clients", "keywords": ["web designer", "website", "сайт"],
              "excluded_keywords": ["tutorial"], "explanation": "Review these service phrases before searching."}
DESCRIPTION = {"description": "Создаю сайты и лендинги для малого бизнеса", "language": "ru"}


@pytest.mark.parametrize("text", [
    "Do you need a graphic designer? CSB Design and Printing designs logos. Contact us.",
    "Are you looking for a graphic designer? We can help.",
    "Hiring a graphic designer (Full Time) in Remote Argentina",
    "Hiring graphic designer. Salary $7000 per month. Apply here.",
    "Saw you're looking for a graphic designer for a new project. That's exactly what I do. Why me: a great portfolio.",
])
def test_live_search_noise_is_rejected(text):
    assert detect_request(text, ["graphic designer"])[0] is False


def enable(monkeypatch, payload=SUGGESTION, status=200):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "private-test-key")
    monkeypatch.setattr(config, "GEMINI_FREE_TIER_CONFIRMED", True)
    calls = []
    def post(url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(status, json={"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(payload)}]}}]})
    monkeypatch.setattr(assistant_service.httpx, "post", post)
    return calls


def test_assistant_requires_auth_and_verified_free_configuration(anon_client, client, monkeypatch):
    calls = enable(monkeypatch)
    assert anon_client.post("/api/assistant/suggest", json=DESCRIPTION).status_code == 401
    monkeypatch.setattr(config, "GEMINI_FREE_TIER_CONFIRMED", False)
    assert client.get("/api/assistant/status").json()["enabled"] is False
    assert client.post("/api/assistant/suggest", json=DESCRIPTION).status_code == 503
    assert calls == []


def test_assistant_returns_validated_proposal_without_changing_trackers(client, monkeypatch, test_session):
    calls = enable(monkeypatch)
    result = client.post("/api/assistant/suggest", json=DESCRIPTION)
    assert result.status_code == 200, result.text
    assert result.json()["keywords"] == SUGGESTION["keywords"]
    assert result.json()["model"] == assistant_service.MODEL
    assert "private-test-key" not in result.text
    assert client.get("/api/trackers").json() == []
    url, kwargs = calls[0]
    assert url.endswith("gemini-3.5-flash-lite:generateContent") and "key=" not in url
    assert kwargs["headers"] == {"x-goog-api-key": "private-test-key"}
    assert "tools" not in kwargs["json"]
    again = client.post("/api/assistant/suggest", json=DESCRIPTION).json()
    assert again["cached"] and len(calls) == 1
    assert client.post("/api/assistant/suggest", json={"description": "Design logos and branding"}).status_code == 429
    with test_session() as db:
        row = db.scalar(select(AssistantUsage))
        assert len(row.input_hash) == 64 and row.response == SUGGESTION


@pytest.mark.parametrize("status", [400, 403, 429, 500])
def test_provider_errors_are_safe_and_no_fallback(client, monkeypatch, status):
    calls = enable(monkeypatch, status=status)
    result = client.post("/api/assistant/suggest", json=DESCRIPTION)
    assert result.status_code == (429 if status == 429 else 502)
    assert "private-test-key" not in result.text
    assert len(calls) == 1


@pytest.mark.parametrize("payload", [dict(SUGGESTION, keywords=[]), dict(SUGGESTION, keywords=["a"]*4),
    dict(SUGGESTION, excluded_keywords=["web"]), dict(SUGGESTION, name="x"*81)])
def test_invalid_model_suggestions_are_not_saved(client, monkeypatch, payload, test_session):
    enable(monkeypatch, payload=payload)
    assert client.post("/api/assistant/suggest", json=DESCRIPTION).status_code == 502
    with test_session() as db:
        assert db.scalar(select(AssistantUsage)).response is None


def test_global_quota_counts_failed_attempts(client, monkeypatch, test_session):
    calls = enable(monkeypatch)
    monkeypatch.setattr(assistant_service, "DAILY_LIMIT", 1)
    with test_session() as db:
        # User id 1 belongs to client; failure reservations have no response.
        db.add(AssistantUsage(user_id=1, input_hash="0"*64))
        db.commit()
    assert client.post("/api/assistant/suggest", json=DESCRIPTION).status_code == 429
    assert calls == []


def mock_discovery(monkeypatch, posts):
    calls = []
    def search(query, limit, **kwargs):
        calls.append((query, limit, kwargs))
        return BlueskySearchResponse(query=query, posts=posts, cursor="more")
    monkeypatch.setattr(bluesky_service, "search_posts", search)
    return calls


def test_discovery_filters_window_intent_exclusions_and_deduplicates(client, monkeypatch, test_session):
    tracker = create_tracker(client, keywords=["website"], excluded_keywords=["unpaid"],
                             platforms=["bluesky"], request_only=True, monitoring_enabled=True)
    now = utcnow()
    good = preview("good", "Looking for a website designer. Budget $500")
    good.created_at = now - timedelta(hours=20)  # Older than legacy monitor start.
    old = preview("old"); old.created_at = now - timedelta(hours=73)
    missing = preview("missing"); missing.created_at = None
    future = preview("future"); future.created_at = now + timedelta(hours=1)
    posts = [good, good, old, missing, future,
             preview("seller", "I offer website services"),
             preview("closed", "No longer need a website designer"),
             preview("tutorial", "I need a website tutorial"),
             preview("unpaid", "Looking for unpaid website work"),
             preview("mention", "My website is online")]
    calls = mock_discovery(monkeypatch, posts)
    url = f"/api/trackers/{tracker['id']}/discover"
    result = client.post(url)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["checked"] == 9 and data["rejected"] == 8
    assert data["candidates"] == data["matches_created"] == data["notifications_created"] == 1
    assert data["limited"] is True
    assert calls[0][1] == 100
    assert calls[0][2]["until"] - calls[0][2]["since"] == timedelta(hours=72)
    assert client.post(url).status_code == 409
    release_cooldown(test_session, tracker["id"])
    assert client.post(url).json()["matches_created"] == 0
    with test_session() as db:
        assert db.scalar(select(func.count()).select_from(Post)) == 1
        assert db.scalar(select(func.count()).select_from(Notification)) == 1


def test_request_only_tracker_never_inherits_manual_demo_mentions(client):
    create_post(client, text="Looking for a website developer")
    tracker = create_tracker(client, keywords=["website"], platforms=["bluesky"], request_only=True)
    assert tracker["match_count"] == 0


def test_discovery_requires_owner_and_active_bluesky(anon_client, make_client, monkeypatch):
    alice, bob = make_client("alice"), make_client("bob")
    tracker = create_tracker(alice, platforms=["bluesky"])
    calls = mock_discovery(monkeypatch, [])
    url = f"/api/trackers/{tracker['id']}/discover"
    assert anon_client.post(url).status_code == 401
    assert bob.post(url).status_code == 403
    alice.patch(f"/api/trackers/{tracker['id']}", json={"is_active": False})
    assert alice.post(url).status_code == 422
    assert calls == []


def test_discovery_failure_does_not_partially_import(client, monkeypatch):
    tracker = create_tracker(client, keywords=["website", "designer"], platforms=["bluesky"])
    def search(query, *args, **kwargs):
        if query == "designer":
            raise bluesky_service.BlueskyTimeoutError("Search timed out")
        return BlueskySearchResponse(query=query, posts=[preview()])
    monkeypatch.setattr(bluesky_service, "search_posts", search)
    assert client.post(f"/api/trackers/{tracker['id']}/discover").status_code == 504
    assert client.get("/api/posts").json() == []
    assert client.get("/api/trackers").json()[0]["last_scanned_at"] is None
