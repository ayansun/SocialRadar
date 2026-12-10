"""Retired routes stay absent while current tracker operations remain valid."""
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
