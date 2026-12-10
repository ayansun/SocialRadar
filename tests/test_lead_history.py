"""Lead history and explained priorities survive settings changes."""
from datetime import timedelta
import pytest
from app.models import Post
from app.models.mixins import utcnow
from app.services.scoring_service import score_post
from tests.conftest import create_tracker, create_post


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
