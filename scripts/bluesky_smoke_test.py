"""Verify real JWT-protected Bluesky search; creates one ordinary test account.

Usage: python scripts/bluesky_smoke_test.py https://socialradar-app-912h.onrender.com
Passwords and tokens stay in memory and are never printed.
"""

import secrets
import sys

import httpx


def main():
    base_url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    username = "bskycheck_" + secrets.token_hex(6)
    password = secrets.token_urlsafe(24)
    with httpx.Client(base_url=base_url.rstrip("/"), timeout=60) as client:
        assert client.get("/ready").status_code == 200, "App/database not ready"
        path = "/api/bluesky/search"
        assert client.get(path, params={"q": "Python"}).status_code == 401, "Search must require JWT"
        registration = client.post("/auth/register", json={
            "username": username, "email": f"{username}@example.com", "password": password,
        })
        assert registration.status_code == 201, f"Registration failed ({registration.status_code})"
        login = client.post("/auth/login", data={"username": username, "password": password})
        assert login.status_code == 200, f"Login failed ({login.status_code})"
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        result = client.get(path, params={"q": "Python", "limit": 3})
        assert result.status_code == 200, f"Live search failed ({result.status_code}): {result.json().get('detail', 'Unknown error')}"
        posts = result.json()["posts"]
        assert posts, "No real posts returned for Python; try another query"
        for post in posts:
            assert post["uri"].startswith("at://did:")
            assert post["url"].startswith("https://bsky.app/profile/")
            assert post["author"] and isinstance(post["text"], str)
        print(f"PASS: readiness, registration/login, JWT protection, real Bluesky search ({len(posts)} posts)")
        print("Original post:", posts[0]["url"])


if __name__ == "__main__":
    main()
