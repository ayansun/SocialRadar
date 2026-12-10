"""End-to-end radar behavior with genuine PostgreSQL and deterministic upstream."""
from datetime import timedelta
import pytest
from sqlalchemy import select, func
from app.models import Match, Notification, Post, Tracker
from app.models.mixins import utcnow
from app.schemas.bluesky import BlueskyPost, BlueskySearchResponse
from app.services import bluesky_service
from app.services.scoring_service import score_post
from tests.conftest import create_tracker, create_post


def preview(key="1", text="Looking for a website developer. Budget $500"):
    return BlueskyPost(uri=f"at://did:plc:test/app.bsky.feed.post/{key}", author="real.bsky.social",
        text=text, url=f"https://bsky.app/profile/did:plc:test/post/{key}", created_at=utcnow())


def mock_results(monkeypatch, posts):
    calls = []
    def search(query, limit):
        calls.append((query, limit))
        return BlueskySearchResponse(query=query, posts=posts)
    monkeypatch.setattr(bluesky_service, "search_posts", search)
    return calls


def release_cooldown(test_session, tracker_id):
    with test_session() as db:
        db.get(Tracker, tracker_id).last_scanned_at = utcnow() - timedelta(minutes=2)
        db.commit()


def test_scan_imports_ranks_and_rescans_without_duplicates(client, monkeypatch, test_session):
    tracker = create_tracker(client, keywords=["website", "developer"], excluded_keywords=["free"], platforms=["bluesky"])
    calls = mock_results(monkeypatch, [preview(), preview("2", "Free website developer"), preview("3", "Nothing relevant")])
    url = f"/api/trackers/{tracker['id']}/scan"
    response = client.post(url)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['checked'] == 3 and result['imported'] == 1 and result['rejected'] == 2
    assert result['matches_created'] == result['notifications_created'] == 1
    assert calls == [("website",20),("developer",20)]
    lead = client.get('/api/matches').json()[0]
    assert lead['priority_score'] == 100 and len(lead['priority_reasons']) == 4
    assert lead['post']['source'] == 'bluesky' and lead['post']['published_at']
    assert client.post(url).status_code == 409
    assert len(calls) == 2  # cooldown avoids upstream requests
    client.patch(f"/api/matches/{lead['id']}/status", json={"status":"saved"})
    release_cooldown(test_session, tracker['id'])
    again = client.post(url).json()
    assert again['duplicates'] == 1 and again['matches_created'] == 0
    with test_session() as db:
        assert db.scalar(select(func.count()).select_from(Post)) == 1
        assert db.scalar(select(func.count()).select_from(Notification)) == 1
    assert client.get('/api/matches').json()[0]['status'] == 'saved'


def test_scan_rejects_anonymous_foreign_paused_and_threads(anon_client, make_client, monkeypatch):
    alice, bob = make_client('alice'), make_client('bob')
    tracker = create_tracker(alice, platforms=['bluesky'])
    calls = mock_results(monkeypatch, [])
    url = f"/api/trackers/{tracker['id']}/scan"
    assert anon_client.post(url).status_code == 401
    assert bob.post(url).status_code == 403
    alice.patch(f"/api/trackers/{tracker['id']}",json={"is_active":False})
    assert alice.post(url).status_code == 422
    alice.patch(f"/api/trackers/{tracker['id']}",json={"is_active":True, "platforms":['threads']})
    assert alice.post(url).status_code == 422
    assert calls == []


def test_failed_scan_preserves_previous_data(client, monkeypatch, test_session):
    tracker = create_tracker(client, keywords=['website','developer'])
    original = create_post(client, text='website needed')
    def search(query, limit):
        if query == 'developer':
            raise bluesky_service.BlueskyTimeoutError('Bluesky timed out')
        return BlueskySearchResponse(query=query, posts=[preview()])
    monkeypatch.setattr(bluesky_service,'search_posts',search)
    assert client.post(f"/api/trackers/{tracker['id']}/scan").status_code == 504
    assert len(client.get('/api/posts').json()) == 1
    assert client.get('/api/trackers').json()[0]['last_scanned_at'] is None


def test_scan_is_bounded_and_empty_is_honest(client, monkeypatch):
    tracker = create_tracker(client, keywords=['a','b','c','d'])
    calls = mock_results(monkeypatch, [])
    result = client.post(f"/api/trackers/{tracker['id']}/scan").json()
    assert len(calls) == 3 and result['keywords_not_searched'] == 1
    assert result['checked'] == result['matches_created'] == 0


def test_two_users_can_use_same_tracker_name(make_client):
    create_tracker(make_client('alice'))
    create_tracker(make_client('bob'))


@pytest.mark.parametrize('status', ['saved','contacted'])
def test_processed_lead_history_survives_keyword_edit(client, status):
    tracker = create_tracker(client)
    post = create_post(client)
    lead = post['matches'][0]
    client.patch(f"/api/matches/{lead['id']}/status",json={'status':'saved'})
    if status == 'contacted':
        client.patch(f"/api/matches/{lead['id']}/status",json={'status':status})
    assert client.patch(f"/api/trackers/{tracker['id']}",json={'keywords':['unrelated']}).status_code == 200
    kept = client.get('/api/matches').json()[0]
    assert kept['status'] == status and not kept['still_matches'] and kept['priority_score'] == 0
    assert len(client.get('/api/notifications').json()) == 1


def test_scoring_uses_publication_date_not_import_time():
    post = Post(text='website', published_at=utcnow()-timedelta(days=20))
    assert score_post(post)['priority_score'] == 40
    post.published_at = None
    assert score_post(post)['priority_score'] == 40
    post.text = 'I offer my services: website'
    assert score_post(post)['priority_score'] == 5
    post.published_at = utcnow()+timedelta(days=1)
    assert score_post(post)['priority_score'] == 5
