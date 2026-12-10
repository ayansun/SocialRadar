"""Free-only AI suggestions, safe errors and durable quotas."""
import json
import httpx
import pytest
from sqlalchemy import func, select
from app import config
from app.models import AssistantUsage
from app.services import assistant_service

SUGGESTION = {"name": "Web clients", "keywords": ["web designer", "website", "сайт"],
              "excluded_keywords": ["tutorial"], "explanation": "Review these service phrases before searching."}
DESCRIPTION = {"description": "Создаю сайты и лендинги для малого бизнеса", "language": "ru"}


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
