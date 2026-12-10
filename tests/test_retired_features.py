"""Retired routes stay absent while current tracker operations remain valid."""
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from app.models import Tracker, User
from tests.conftest import create_tracker


def test_retired_routes_and_api_fields_are_absent(client):
    schema = client.get('/openapi.json').json()
    assert '/api/internal/monitor/tick' not in schema['paths']
    assert '/api/monitoring/status' not in schema['paths']
    assert '/api/trackers/{tracker_id}/scan' not in schema['paths']
    tracker = create_tracker(client)
    assert not any(name.startswith('monitoring_') for name in tracker)
    assert client.post(f"/api/trackers/{tracker['id']}/scan").status_code == 404
    assert client.post('/api/internal/monitor/tick').status_code == 404


def test_bridge_release_handles_already_removed_columns(test_engine):
    # Transactional DDL proves the bridge instance can keep serving CRUD after
    # the next release drops the columns. Rollback restores the test schema.
    with test_engine.connect() as connection:
        transaction = connection.begin()
        try:
            for column in Tracker.__mapper_args__['exclude_properties']:
                connection.execute(text(f'ALTER TABLE trackers DROP COLUMN "{column}"'))
            with Session(bind=connection, expire_on_commit=False) as db:
                user = User(email='bridge@example.com', username='bridge', hashed_password='local-test')
                db.add(user)
                db.flush()
                tracker = Tracker(owner_id=user.id, name='Bridge', keywords=['website'],
                                  excluded_keywords=[], platforms=['bluesky'], request_only=True)
                db.add(tracker)
                db.flush()
                tracker_id = tracker.id
                db.expire_all()
                stored = db.scalar(select(Tracker).where(Tracker.id == tracker_id))
                assert stored.name == 'Bridge' and stored.request_only
                stored.name = 'Updated'
                db.flush()
                db.delete(stored)
                db.flush()
        finally:
            if transaction.is_active:
                transaction.rollback()
