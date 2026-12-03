"""Complete Assignment 8 workflows across multiple authenticated accounts."""

from tests.conftest import create_post, create_tracker


def test_two_users_work_independently_on_the_same_shared_post(make_client, admin_client):
    alice, bob = make_client("alice"), make_client("bob")
    alice_tracker = create_tracker(alice, name="Alice clients")
    bob_tracker = create_tracker(bob, name="Bob clients")
    result = create_post(alice)
    post_id = result["post"]["id"]
    alice_lead = alice.get("/api/matches").json()[0]
    bob_lead = bob.get("/api/matches").json()[0]
    alice_notice = alice.get("/api/notifications").json()[0]
    bob_notice = bob.get("/api/notifications").json()[0]

    assert result["matches_created"] == result["notifications_created"] == 1
    assert alice_lead["post_id"] == bob_lead["post_id"] == post_id
    assert alice_lead["tracker_id"] == alice_tracker["id"]
    assert bob_lead["tracker_id"] == bob_tracker["id"]
    assert alice_lead["id"] != bob_lead["id"]

    # The same public post leads to two independent private pipelines.
    assert alice.patch(f"/api/matches/{alice_lead['id']}/status", json={"status": "contacted"}).status_code == 409
    assert alice.patch(f"/api/matches/{alice_lead['id']}/status", json={"status": "saved"}).status_code == 200
    assert alice.patch(f"/api/matches/{alice_lead['id']}/status", json={"status": "contacted"}).status_code == 200
    assert bob.patch(f"/api/matches/{alice_lead['id']}/status", json={"status": "dismissed"}).status_code == 403
    assert bob.get(f"/api/matches/{bob_lead['id']}").json()["status"] == "new"
    assert alice.patch(f"/api/notifications/{alice_notice['id']}", json={"is_read": True}).status_code == 200
    assert alice.get("/api/stats").json()["notifications_unread"] == 0
    assert bob.get("/api/stats").json()["notifications_unread"] == 1
    assert bob.get("/api/notifications").json()[0]["id"] == bob_notice["id"]
    assert len(admin_client.get("/api/matches").json()) == 2
    assert admin_client.get("/api/stats").json()["notifications_unread"] == 1

    # Pausing stops new matches; activating rechecks stored posts.
    assert bob.patch(f"/api/trackers/{bob_tracker['id']}", json={"is_active": False}).status_code == 200
    create_post(alice, external_id="post-while-bob-paused")
    assert len(bob.get("/api/matches").json()) == 1
    assert bob.patch(f"/api/trackers/{bob_tracker['id']}", json={"is_active": True}).status_code == 200
    assert len(bob.get("/api/matches").json()) == 2

    # Removing Alice's tracker cannot remove Bob's leads or the shared post.
    assert alice.delete(f"/api/trackers/{alice_tracker['id']}").status_code == 204
    assert alice.get("/api/matches").json() == []
    assert alice.get("/api/notifications").json() == []
    assert len(bob.get("/api/matches").json()) == 2
    assert bob.get(f"/api/posts/{post_id}").status_code == 200
    assert bob.delete(f"/api/posts/{post_id}").status_code == 403

    # An administrator can remove shared source data and its dependent rows.
    assert admin_client.delete(f"/api/posts/{post_id}").status_code == 204
    assert len(bob.get("/api/matches").json()) == 1
    assert all(n["post_id"] != post_id for n in bob.get("/api/notifications").json())
    assert bob.get(f"/api/matches/{bob_lead['id']}").status_code == 404
    assert bob.get(f"/api/trackers/{bob_tracker['id']}").json()["match_count"] == 1


def test_anonymous_cannot_use_mutating_workflows(anon_client):
    requests = [
        ("post", "/api/trackers", {"name": "Unauthenticated", "keywords": ["site"], "platforms": ["bluesky"]}),
        ("patch", "/api/trackers/1", {"is_active": False}),
        ("delete", "/api/trackers/1", None),
        ("post", "/api/posts", {"platform": "bluesky", "external_id": "anon", "author": "anon", "text": "website", "url": "https://example.com/anon"}),
        ("delete", "/api/posts/1", None),
        ("patch", "/api/matches/1/status", {"status": "saved"}),
        ("patch", "/api/notifications/1", {"is_read": True}),
        ("delete", "/api/notifications/1", None),
        ("post", "/api/demo/seed", None),
    ]
    for method, path, body in requests:
        response = anon_client.request(method, path, json=body)
        assert response.status_code == 401, (method, path, response.text)
