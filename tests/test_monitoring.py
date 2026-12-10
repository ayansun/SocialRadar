"""Intent precision, durable background checkpoints, and scheduler boundaries."""
from datetime import timedelta
import pytest
from sqlalchemy import select, func, text
from app.models import Tracker, Post, Match, Notification
from app.models.mixins import utcnow
from app.schemas.bluesky import BlueskySearchResponse
from app.services import bluesky_service, monitor_service
from app.services.intent_service import detect_request
from tests.conftest import create_tracker
from tests.test_radar import preview


@pytest.mark.parametrize('body,keywords', [
    ('Looking for a website developer. Budget $500', ['website']),
    ('We are hiring a graphic designer for a paid project', ['graphic designer']),
    ('Нужен сайт для магазина. Бюджет 200000 тенге', ['сайт']),
    ('Ищу разработчика сайта для кафе', ['разработчика']),
    ('Посоветуйте дизайнера для логотипа', ['дизайнера']),
    ('Website developer needed for a paid project', ['website developer']),
    ('Need help with a React project', ['react']),
    ('Looking for an illustrator; please send your portfolio', ['illustrator']),
])
def test_explicit_client_requests(body, keywords):
    assert detect_request(body, keywords)[0]


@pytest.mark.parametrize('body,keywords', [
    ('I build websites. Available for hire!', ['websites']),
    ('Looking for website developer jobs', ['website']),
    ('Looking for work as a website developer', ['website']),
    ('Ищу работу. Разработка сайтов', ['сайтов']),
    ('Предлагаю разработку сайтов под ключ', ['сайтов']),
    ('Учу React, нужен хороший учебник', ['react']),
    ('I need a React tutorial for my homework', ['react']),
    ('I do not need a website developer anymore', ['website']),
    ('Не нужен сайт, уже нашли разработчика', ['сайт']),
    ('Not hiring a website developer', ['website']),
    ('My website is live. Looking for a nice coffee shop', ['website']),
    ('Need a reaction gif', ['react']),
    ('Discussing website accessibility today', ['website']),
    ('I am seeking clients for my website services', ['website']),
])
def test_non_client_posts_are_rejected(body, keywords):
    assert not detect_request(body, keywords)[0]


def enabled(client, test_session, **kwargs):
    tracker = create_tracker(client, keywords=['website'], excluded_keywords=['unpaid'],
                             platforms=['bluesky'], monitoring_enabled=True, **kwargs)
    with test_session() as db:
        row = db.get(Tracker, tracker['id'])
        row.monitoring_started_at = utcnow() - timedelta(minutes=5)
        row.monitoring_watermark = row.monitoring_started_at
        db.commit()
    return tracker


def new_post(key='new', body='Looking for a website developer. Budget $500'):
    post = preview(key, body)
    post.created_at = utcnow() - timedelta(minutes=1)
    return post


def due_again(test_session, tracker_id):
    with test_session() as db:
        db.get(Tracker, tracker_id).monitoring_next_run_at = utcnow() - timedelta(seconds=1)
        db.commit()


def test_background_tick_only_saves_new_client_requests(client, test_session, test_engine, monkeypatch):
    tracker = enabled(client, test_session)
    old = new_post('old'); old.created_at = utcnow() - timedelta(days=2)
    calls = []
    def search(q, limit, **kwargs):
        calls.append(kwargs)
        return BlueskySearchResponse(query=q, posts=[new_post(), new_post('ad','I offer website services'),
            new_post('chat','My website is live'), new_post('unpaid','Need a website developer, unpaid'), old])
    monkeypatch.setattr(bluesky_service,'search_posts',search)
    result = monitor_service.run_due(test_session, test_engine)
    assert result == {'status':'ok','processed':1,'failed':0}
    lead = client.get('/api/matches').json()[0]
    assert lead['demand_detected'] and lead['post']['source'] == 'bluesky'
    assert len(client.get('/api/notifications').json()) == 1
    with test_session() as db:
        assert db.scalar(select(func.count()).select_from(Post)) == 1
        row = db.get(Tracker,tracker['id'])
        assert row.monitoring_last_summary['rejected'] == 4
        assert row.monitoring_last_summary['matches_created'] == 1
        assert row.monitoring_watermark > row.monitoring_started_at
    assert calls[0]['since'] and calls[0]['until'] and calls[0]['cursor'] is None
    due_again(test_session,tracker['id'])
    assert monitor_service.run_due(test_session,test_engine)['processed'] == 1
    assert len(client.get('/api/notifications').json()) == 1
    assert len(client.get('/api/matches').json()) == 1


def test_failed_tick_keeps_checkpoint_and_retries(client,test_session,test_engine,monkeypatch):
    tracker = enabled(client,test_session)
    def fail(*args,**kwargs):
        raise bluesky_service.BlueskyTimeoutError('Bluesky took too long to respond. Please try again.')
    monkeypatch.setattr(bluesky_service,'search_posts',fail)
    result=monitor_service.run_due(test_session,test_engine)
    assert result['failed'] == 1
    with test_session() as db:
        row=db.get(Tracker,tracker['id'])
        assert row.monitoring_watermark == row.monitoring_started_at
        assert row.monitoring_window_end is None
        assert row.monitoring_next_run_at > utcnow()
        assert 'Bluesky' in row.monitoring_last_error
        assert db.scalar(select(func.count()).select_from(Notification)) == 0


def test_cursor_and_window_survive_next_process(client,test_session,test_engine,monkeypatch):
    tracker=enabled(client,test_session)
    windows=[]
    def search(q,limit,**kwargs):
        windows.append(kwargs)
        return BlueskySearchResponse(query=q,posts=[new_post(kwargs.get('cursor') or 'page1')],
                                      cursor='page2' if not kwargs.get('cursor') else None)
    monkeypatch.setattr(bluesky_service,'search_posts',search)
    monitor_service.run_due(test_session,test_engine)
    with test_session() as db:
        row=db.get(Tracker,tracker['id'])
        assert row.monitoring_cursors == {'website':'page2'}
        assert row.monitoring_watermark == row.monitoring_started_at
        end=row.monitoring_window_end
    due_again(test_session,tracker['id'])
    monitor_service.run_due(test_session,test_engine)
    assert windows[1]['cursor']=='page2' and windows[1]['until']==end
    with test_session() as db:
        row=db.get(Tracker,tracker['id'])
        assert row.monitoring_cursors == {} and row.monitoring_window_end is None
        assert row.monitoring_watermark == end
    assert len(client.get('/api/notifications').json()) == 2


def test_disabled_paused_and_private_monitoring(client,make_client,test_session,test_engine,monkeypatch):
    tracker=enabled(client,test_session)
    bob=make_client('bob')
    assert bob.patch(f"/api/trackers/{tracker['id']}",json={'monitoring_enabled':False}).status_code==403
    assert client.patch(f"/api/trackers/{tracker['id']}",json={'is_active':False}).status_code==200
    monkeypatch.setattr(bluesky_service,'search_posts',lambda *a,**kw:pytest.fail('Paused tracker searched'))
    assert monitor_service.run_due(test_session,test_engine)['processed']==0
    assert client.patch(f"/api/trackers/{tracker['id']}",json={'monitoring_enabled':False}).status_code==200
    assert monitor_service.run_due(test_session,test_engine)['processed']==0


def test_monitoring_opt_in_validation_and_no_reset_on_rename(client,test_session):
    tracker=enabled(client,test_session)
    before=client.get(f"/api/trackers/{tracker['id']}").json()['monitoring_started_at']
    result=client.patch(f"/api/trackers/{tracker['id']}",json={'name':'Renamed','monitoring_enabled':True})
    assert result.status_code==200 and result.json()['monitoring_started_at']==before
    assert client.patch(f"/api/trackers/{tracker['id']}",json={'keywords':['a','b','c','d']}).status_code==422
    assert client.patch(f"/api/trackers/{tracker['id']}",json={'platforms':['threads']}).status_code==422


def test_single_worker_lock_prevents_overlap(test_session,test_engine):
    with test_engine.connect() as lock:
        lock.execute(text('SELECT pg_advisory_lock(:key)'),{'key':monitor_service.LOCK_ID})
        try:
            assert monitor_service.run_due(test_session,test_engine)['status']=='busy'
        finally:
            lock.execute(text('SELECT pg_advisory_unlock(:key)'),{'key':monitor_service.LOCK_ID})
            lock.commit()


def test_scheduler_secret_cannot_be_replaced_with_user_jwt(client,anon_client,monkeypatch):
    monkeypatch.delenv('MONITOR_JOB_TOKEN',raising=False)
    assert anon_client.post('/api/internal/monitor/tick').status_code==503
    token='scheduler-test-only-'+'x'*40
    monkeypatch.setenv('MONITOR_JOB_TOKEN',token)
    assert anon_client.post('/api/internal/monitor/tick').status_code==401
    assert client.post('/api/internal/monitor/tick').status_code==401
    monkeypatch.setattr(monitor_service,'run_due',lambda:{'status':'ok','processed':0,'failed':0})
    assert anon_client.post('/api/internal/monitor/tick',headers={'Authorization':'Bearer '+token}).status_code==200
    assert anon_client.get('/api/monitoring/status').status_code==401
    assert client.get('/api/monitoring/status').json()['scheduler_configured'] is True
