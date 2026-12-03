"""Exercise a running deployment using two disposable, randomly named users.

Usage: python scripts/smoke_test.py https://actual-host.example
Creates test records (no administrator permissions needed). Prints no credentials.
"""
import secrets
import sys
import uuid

import httpx


def check(response, expected):
    if response.status_code != expected:
        raise RuntimeError(f"{response.request.method} {response.request.url.path}: expected {expected}, got {response.status_code}")
    return response.json() if response.content else None


def run(base_url):
    suffix = uuid.uuid4().hex[:12]
    password = secrets.token_urlsafe(24)
    clients = []
    for name in [f"smoke_a_{suffix}", f"smoke_b_{suffix}"]:
        client = httpx.Client(base_url=base_url.rstrip("/"), timeout=120)
        clients.append(client)
        check(client.post("/auth/register", json={"email": f"{name}@example.com", "username": name, "password": password}), 201)
        token = check(client.post("/auth/login", data={"username": name, "password": password}), 200)
        client.headers["Authorization"] = f"Bearer {token['access_token']}"
        check(client.get("/auth/me"), 200)
    alice, bob = clients
    try:
        alice.get("/").raise_for_status()
        check(alice.get("/ready"), 200)
        tracker = check(alice.post("/api/trackers", json={"name": f"Smoke {suffix}", "keywords": [f"smokekey{suffix}"], "excluded_keywords": [], "platforms": ["bluesky"]}), 201)
        result = check(alice.post("/api/posts", json={"platform": "bluesky", "external_id": f"smoke-{suffix}", "author": "assignment8-smoke", "text": f"Need smokekey{suffix}", "url": "https://example.com/assignment8-smoke"}), 201)
        assert result["matches_created"] == 1
        lead = result["matches"][0]
        check(bob.get(f"/api/trackers/{tracker['id']}"), 403)
        check(bob.get(f"/api/matches/{lead['id']}"), 403)
        assert check(bob.get("/api/matches"), 200) == []
        for state in ["saved", "contacted"]:
            assert check(alice.patch(f"/api/matches/{lead['id']}/status", json={"status": state}), 200)["status"] == state
        notice = check(alice.get("/api/notifications"), 200)[0]
        check(bob.patch(f"/api/notifications/{notice['id']}", json={"is_read": True}), 403)
        assert check(alice.patch(f"/api/notifications/{notice['id']}", json={"is_read": True}), 200)["is_read"]
        check(bob.delete(f"/api/posts/{result['post']['id']}"), 403)
        check(bob.post("/api/demo/seed"), 403)
        check(alice.delete(f"/api/trackers/{tracker['id']}"), 204)
        assert check(alice.get("/api/matches"), 200) == []
        print("PASS: registration, login, JWT, tracker/post/lead/notification workflow and cross-user/admin-only denials")
        print("Two disposable regular accounts and one shared smoke post remain; no credentials were printed.")
    finally:
        for client in clients:
            client.close()


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].startswith(("https://", "http://127.0.0.1:")):
        raise SystemExit("Usage: python scripts/smoke_test.py https://actual-deployment-url")
    run(sys.argv[1])
