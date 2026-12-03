"""Deployment configuration must fail safely and health must reach PostgreSQL."""
import os
import subprocess
import sys

import pytest
from sqlalchemy.exc import OperationalError

from app.database import get_db
from app.main import app


def config_process(**overrides):
    env = os.environ.copy()
    env.update({"ENVIRONMENT": "production", "SECRET_KEY": "x" * 48,
                "DATABASE_URL": "postgres://example:example@localhost/example",
                "BCRYPT_ROUNDS": "12"})
    env.update(overrides)
    return subprocess.run([sys.executable, "-c",
                           "from app.config import DATABASE_URL; print(DATABASE_URL.split(':', 1)[0])"],
                          env=env, capture_output=True, text=True)


def test_provider_database_url_normalized():
    result = config_process()
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "postgresql+psycopg2"


@pytest.mark.parametrize("secret", ["", "short", "dev-secret-change-me", "change-me-to-a-long-random-string"])
def test_production_rejects_placeholder_secret(secret):
    result = config_process(SECRET_KEY=secret)
    assert result.returncode != 0
    assert "Set SECRET_KEY" in result.stderr


def test_production_rejects_test_hash_cost():
    result = config_process(BCRYPT_ROUNDS="4")
    assert result.returncode != 0
    assert "at least 12" in result.stderr


def test_health_and_database_readiness_are_public(anon_client):
    assert anon_client.get("/health").json() == {"status": "ok"}
    assert anon_client.get("/ready").json() == {"status": "ok", "database": "ok"}


def test_database_outage_is_unavailable_without_connection_details(anon_client):
    class Unavailable:
        def execute(self, query):
            raise OperationalError("SELECT 1", {}, Exception("private connection detail"))

    previous = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = lambda: Unavailable()
    try:
        response = anon_client.get("/ready")
        assert response.status_code == 503
        assert response.json() == {"detail": "Database is unavailable"}
    finally:
        app.dependency_overrides[get_db] = previous


def test_private_responses_cannot_be_cached(client):
    for path in ["/auth/me", "/api/trackers", "/api/posts", "/api/stats"]:
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
