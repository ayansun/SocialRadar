"""72-hour discovery, ownership, publication dates and deduplication."""
from datetime import timedelta
import pytest
from sqlalchemy import func, select
from app.models import Notification, Post
from app.models.mixins import utcnow
from app.schemas.bluesky import BlueskySearchResponse
from app.services import bluesky_service
from tests.conftest import create_tracker, create_post
from tests.helpers import preview, release_cooldown


def mock_discovery(monkeypatch, posts):
    calls = []
    def search(query, limit, **kwargs):
        calls.append((query, limit, kwargs))
        return BlueskySearchResponse(query=query, posts=posts, cursor="more")
    monkeypatch.setattr(bluesky_service, "search_posts", search)
    return calls


def test_discovery_filters_window_intent_exclusions_and_deduplicates(client, monkeypatch, test_session):
    tracker = create_tracker(client, keywords=["website"], excluded_keywords=["unpaid"],
                             platforms=["bluesky"], request_only=True)
    now = utcnow()
    good = preview("good", "Looking for a website designer. Budget $500")
    good.created_at = now - timedelta(hours=20)  # Historical requests inside the 72-hour window are eligible.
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


def test_search_is_bounded_and_empty_results_are_honest(client, monkeypatch):
    tracker = create_tracker(client, keywords=['website', 'designer', 'landing page', 'react'])
    calls = mock_discovery(monkeypatch, [])
    result = client.post(f"/api/trackers/{tracker['id']}/discover")
    assert result.status_code == 200, result.text
    assert len(calls) == 3 and all(call[1] == 100 for call in calls)
    assert result.json()['keywords_not_searched'] == 1
    assert result.json()['checked'] == result.json()['matches_created'] == 0


def test_threads_only_and_missing_tracker_do_not_search(client, monkeypatch):
    tracker = create_tracker(client, platforms=['threads'])
    calls = mock_discovery(monkeypatch, [])
    assert client.post(f"/api/trackers/{tracker['id']}/discover").status_code == 422
    assert client.post('/api/trackers/99999/discover').status_code == 404
    assert calls == []


def test_existing_manual_record_cannot_impersonate_a_bluesky_request(client, monkeypatch):
    post = preview()
    create_post(client, platform='bluesky', external_id=post.uri, author=post.author,
                text=post.text, url=post.url)
    tracker = create_tracker(client, keywords=['website'], request_only=True, platforms=['bluesky'])
    mock_discovery(monkeypatch, [post])
    result = client.post(f"/api/trackers/{tracker['id']}/discover").json()
    assert result['candidates'] == result['matches_created'] == 0
    assert client.get('/api/notifications').json() == []


def test_saved_status_survives_repeat_discovery(client, monkeypatch, test_session):
    tracker = create_tracker(client, keywords=['website'], request_only=True, platforms=['bluesky'])
    mock_discovery(monkeypatch, [preview()])
    url = f"/api/trackers/{tracker['id']}/discover"
    assert client.post(url).json()['matches_created'] == 1
    lead = client.get('/api/matches').json()[0]
    client.patch(f"/api/matches/{lead['id']}/status", json={'status': 'saved'})
    release_cooldown(test_session, tracker['id'])
    assert client.post(url).json()['matches_created'] == 0
    assert client.get('/api/matches').json()[0]['status'] == 'saved'
    assert len(client.get('/api/notifications').json()) == 1
