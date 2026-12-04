"""JWT boundary and deterministic upstream failure cases; no network in CI."""

import httpx
import pytest
from sqlalchemy import func, select

from app.models import Post
from app.services import bluesky_service


@pytest.fixture
def mock_bluesky(monkeypatch):
    real_client = httpx.Client

    def install(handler):
        def client(**kwargs):
            return real_client(transport=httpx.MockTransport(handler), **kwargs)
        monkeypatch.setattr(bluesky_service.httpx, "Client", client)
    return install


def upstream_post():
    return {
        "uri": "at://did:plc:example/app.bsky.feed.post/3test123",
        "author": {"handle": "author.bsky.social", "displayName": "An author"},
        "record": {"text": "Learning Python <script>text</script>", "createdAt": "2026-12-04T10:00:00Z"},
        "likeCount": 3, "repostCount": 2, "replyCount": 1,
    }


def test_bluesky_search_requires_jwt(anon_client, mock_bluesky):
    def unexpected(request):
        pytest.fail("Unauthenticated request reached Bluesky")
    mock_bluesky(unexpected)
    assert anon_client.get("/api/bluesky/search", params={"q": "Python"}).status_code == 401
    assert anon_client.get("/api/bluesky/search", params={"q": "Python"},
                           headers={"Authorization": "Bearer invalid"}).status_code == 401


def test_bluesky_search_uses_official_api_without_forwarding_jwt(client, mock_bluesky, test_session):
    def upstream(request):
        assert str(request.url).startswith(bluesky_service.SEARCH_URL + "?")
        assert dict(request.url.params) == {"q": "Python & web", "limit": "2", "sort": "latest"}
        assert "authorization" not in request.headers
        assert request.extensions["timeout"]["connect"] == 4.0
        assert request.extensions["timeout"]["read"] == 10.0
        return httpx.Response(200, json={"posts": [upstream_post()], "cursor": "next-page"})
    mock_bluesky(upstream)
    response = client.get("/api/bluesky/search", params={"q": "  Python & web  ", "limit": 2})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["query"] == "Python & web"
    assert result["cursor"] == "next-page"
    post = result["posts"][0]
    assert post["text"] == upstream_post()["record"]["text"]
    assert post["author"] == "author.bsky.social"
    assert post["url"] == "https://bsky.app/profile/did:plc:example/post/3test123"
    assert post["like_count"] == 3
    assert post["created_at"].startswith("2026-12-04T10:00:00")
    assert response.headers["cache-control"] == "no-store"
    with test_session() as db:
        assert db.scalar(select(func.count()).select_from(Post)) == 0


def test_bluesky_empty_results_are_not_replaced_with_demo_posts(client, mock_bluesky):
    mock_bluesky(lambda request: httpx.Response(200, json={"posts": []}))
    assert client.get("/api/bluesky/search?q=nothing").json()["posts"] == []


@pytest.mark.parametrize("params", [{}, {"q": ""}, {"q": "   "}, {"q": "a" * 301},
                                   {"q": "Python", "limit": 0}, {"q": "Python", "limit": 51}])
def test_bluesky_validates_search_before_upstream(client, mock_bluesky, params):
    def unexpected(request):
        pytest.fail("Invalid request reached Bluesky")
    mock_bluesky(unexpected)
    assert client.get("/api/bluesky/search", params=params).status_code == 422


@pytest.mark.parametrize("upstream_status, expected", [(429, 429), (403, 502), (500, 502)])
def test_bluesky_upstream_errors_are_safe(client, mock_bluesky, upstream_status, expected):
    mock_bluesky(lambda request: httpx.Response(upstream_status, text="private upstream detail"))
    response = client.get("/api/bluesky/search?q=Python")
    assert response.status_code == expected
    assert "private upstream detail" not in response.text
    assert "Bluesky" in response.json()["detail"]


@pytest.mark.parametrize("error, expected", [(httpx.ReadTimeout, 504), (httpx.ConnectError, 502)])
def test_bluesky_network_failures(client, mock_bluesky, error, expected):
    def fail(request):
        raise error("private transport detail", request=request)
    mock_bluesky(fail)
    response = client.get("/api/bluesky/search?q=Python")
    assert response.status_code == expected
    assert "private transport detail" not in response.text


@pytest.mark.parametrize("body", ["<html>broken</html>", "[]", '{"posts": null}', '{"posts": [{}]}'])
def test_bluesky_invalid_response_is_not_success(client, mock_bluesky, body):
    mock_bluesky(lambda request: httpx.Response(200, text=body))
    response = client.get("/api/bluesky/search?q=Python")
    assert response.status_code == 502


def test_bluesky_ignores_unsafe_uri_and_tolerates_missing_optional_fields(client, mock_bluesky):
    valid = upstream_post()
    valid["record"]["createdAt"] = "invalid date"
    valid["likeCount"] = -1
    valid["author"].pop("displayName")
    unsafe = {**upstream_post(), "uri": "javascript:alert(1)"}
    mock_bluesky(lambda request: httpx.Response(200, json={"posts": [unsafe, valid]}))
    posts = client.get("/api/bluesky/search?q=Python").json()["posts"]
    assert len(posts) == 1
    assert posts[0]["created_at"] is None
    assert posts[0]["display_name"] is None
    assert posts[0]["like_count"] == 0
