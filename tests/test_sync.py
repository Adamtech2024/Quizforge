"""Local-first sync, public discovery, and share-link tests."""

from __future__ import annotations

from tests.helpers import auth_headers, signup

QUIZ = {
    "id": "qf3_test_quiz_1",
    "title": "Photosynthesis",
    "desc": "A short quiz",
    "category": "Biology",
    "tags": ["biology", "plants"],
    "difficulty": "Easy",
    "type": "Mixed",
    "public": True,
    "createdAt": 1_700_000_000_000,
    "updatedAt": 1_700_000_100_000,
    "plays": 7,
    "questions": [
        {
            "q": "What gas do plants absorb?",
            "options": ["Oxygen", "Carbon dioxide", "Nitrogen", "Hydrogen"],
            "correct": 1,
            "explanation": "Plants absorb CO2 for photosynthesis.",
            "type": "mcq",
        },
        {
            "q": "Plants need sunlight.",
            "options": ["True", "False"],
            "correct": 0,
            "type": "tf",
        },
    ],
}


def test_sync_requires_auth(client):
    assert client.post("/api/v1/sync", json={"quizzes": []}).status_code == 401


def test_sync_quiz_and_public_discovery(client):
    response = signup(client, "alice")
    headers = auth_headers(response)

    synced = client.post(
        "/api/v1/sync",
        headers=headers,
        json={"user": {"username": "alice"}, "quizzes": [QUIZ], "scores": [80, 90]},
    )
    assert synced.status_code == 200, synced.text

    public = client.get("/api/v1/public/quizzes")
    assert public.status_code == 200
    quizzes = public.json()["quizzes"]
    assert len(quizzes) == 1
    assert quizzes[0]["id"] == QUIZ["id"]
    assert quizzes[0]["author"] == "alice"
    assert len(quizzes[0]["questions"]) == 2

    stats = client.get("/api/v1/stats")
    assert stats.json()["quizzes"] == 1
    assert stats.json()["users"] == 1
    assert stats.json()["plays"] == 7

    profile = client.get("/api/v1/users/alice")
    assert profile.status_code == 200
    assert profile.json()["storage"]["quizzes"][0]["id"] == QUIZ["id"]
    assert "email" in profile.json()["user"]

    shared = client.get(f"/api/v1/quizzes/{QUIZ['id']}")
    assert shared.status_code == 200
    assert shared.json()["quiz"]["title"] == "Photosynthesis"


def test_private_quiz_hidden_from_anonymous_but_visible_to_owner(client):
    response = signup(client, "bob")
    headers = auth_headers(response)
    private = {**QUIZ, "id": "qf3_private_1", "public": False, "title": "Private notes"}

    assert client.post("/api/v1/sync", headers=headers, json={"quizzes": [private]}).status_code == 200

    client.cookies.clear()
    assert client.get("/api/v1/public/quizzes").json()["quizzes"] == []
    assert client.get("/api/v1/quizzes/qf3_private_1").status_code == 404

    owner_view = client.get("/api/v1/users/bob", headers=headers)
    assert owner_view.json()["storage"]["quizzes"][0]["title"] == "Private notes"

    anonymous_view = client.get("/api/v1/users/bob")
    assert anonymous_view.json()["storage"]["quizzes"] == []


def test_sync_attempt_and_user_stats(client):
    response = signup(client, "carol")
    headers = auth_headers(response)
    client.post("/api/v1/sync", headers=headers, json={"quizzes": [QUIZ]})

    attempt = {
        "id": "att_test_1",
        "quizId": QUIZ["id"],
        "quizTitle": QUIZ["title"],
        "mode": "test",
        "score": 2,
        "total": 2,
        "percentage": 100,
        "date": 1_700_000_200_000,
        "answers": [1, 0],
    }
    synced = client.post("/api/v1/sync/attempts", headers=headers, json={"attempts": [attempt]})
    assert synced.status_code == 200
    assert synced.json()["count"] == 1

    stats = client.get("/api/v1/stats/user/carol", headers=headers)
    assert stats.status_code == 200
    assert stats.json()["summary"]["total"] == 1
    assert stats.json()["attempts"][0]["score"] == 2


def test_sync_cannot_write_another_user(client):
    first = signup(client, "first")
    second = signup(client, "second")
    headers = auth_headers(second)

    response = client.post(
        "/api/v1/sync",
        headers=headers,
        json={"user": {"username": "first"}, "quizzes": []},
    )
    assert response.status_code == 403


def test_share_slug_survives_later_syncs(client):
    response = signup(client, "sharer")
    headers = auth_headers(response)
    quiz = {**QUIZ, "id": "qf3_slug_quiz", "shareSlug": "my-custom-link"}

    assert client.post("/api/v1/sync", headers=headers, json={"quizzes": [quiz]}).status_code == 200
    assert client.get("/api/v1/quizzes/my-custom-link").status_code == 200

    # A later sync without shareSlug must not reset the custom link.
    quiz_without_slug = {key: value for key, value in quiz.items() if key != "shareSlug"}
    assert client.post(
        "/api/v1/sync", headers=headers, json={"quizzes": [quiz_without_slug]}
    ).status_code == 200
    assert client.get("/api/v1/quizzes/my-custom-link").status_code == 200


def test_quiz_id_collision_is_skipped_for_other_owner(client):
    first = signup(client, "owner1")
    second = signup(client, "owner2")

    assert client.post(
        "/api/v1/sync", headers=auth_headers(first), json={"quizzes": [QUIZ]}
    ).status_code == 200

    response = client.post(
        "/api/v1/sync",
        headers=auth_headers(second),
        json={"quizzes": [{**QUIZ, "title": "Stolen"}]},
    )
    # A stale local copy of someone else's quiz must not abort the rest of
    # the sync; it is skipped and reported instead (see patch 5f5fc10).
    assert response.status_code == 200
    assert response.json()["skippedQuizzes"] == 1

    owner_view = client.get(f"/api/v1/quizzes/{QUIZ['id']}").json()
    assert owner_view["quiz"]["title"] == "Photosynthesis"


def test_sync_kv_full_state_roundtrip_and_merge(client):
    response = signup(client, "kvuser")
    headers = auth_headers(response)
    storage_url = "/api/v1/users/kvuser"

    first = client.post(
        "/api/v1/sync",
        headers=headers,
        json={
            "kv": {
                "qf3_streak": {"v": '{"days":["2026-12-28"],"best":4}', "ts": 1000},
                "qf3_notes": {"v": '["note one"]', "ts": 1000},
                "qf3_lang": {"v": '"es"', "ts": 1000},
                # Blocked / unsafe entries must never be persisted.
                "qf3_token": {"v": "secret-token", "ts": 1000},
                "qf3_user": {"v": '{"username":"kvuser"}', "ts": 1000},
                "qf_offline_queue": {"v": "[]", "ts": 1000},
                "other_app_key": {"v": "nope", "ts": 1000},
                "qf3_huge": {"v": "x" * 2_000_001, "ts": 1000},
            }
        },
    )
    assert first.status_code == 200, first.text

    # Stale update (older ts) must not overwrite a newer value; newer wins;
    # null is a tombstone so deletions propagate across devices.
    second = client.post(
        "/api/v1/sync",
        headers=headers,
        json={
            "kv": {
                "qf3_streak": {"v": '{"days":["2026-12-27"],"best":1}', "ts": 500},
                "qf3_notes": {"v": None, "ts": 2000},
                "qf3_mindmaps": {"v": '[{"id":"m1"}]', "ts": 2000},
            }
        },
    )
    assert second.status_code == 200, second.text

    owner_view = client.get(storage_url, headers=headers)
    assert owner_view.status_code == 200
    kv = owner_view.json()["storage"]["kv"]
    assert kv["qf3_streak"] == {"v": '{"days":["2026-12-28"],"best":4}', "ts": 1000}
    assert kv["qf3_notes"] == {"v": None, "ts": 2000}
    assert kv["qf3_mindmaps"] == {"v": '[{"id":"m1"}]', "ts": 2000}
    assert kv["qf3_lang"]["v"] == '"es"'
    assert "qf3_token" not in kv
    assert "qf3_user" not in kv
    assert "qf_offline_queue" not in kv
    assert "other_app_key" not in kv
    assert "qf3_huge" not in kv

    # Private study state is never exposed on anonymous/public profiles.
    client.cookies.clear()
    public_view = client.get(storage_url)
    assert public_view.status_code == 200
    assert public_view.json()["storage"]["kv"] == {}


def test_sync_progress_and_likes_roundtrip(client):
    response = signup(client, "progressuser")
    headers = auth_headers(response)
    client.post(
        "/api/v1/sync",
        headers=headers,
        json={"progress": [{"quizId": "q1", "at": 1}], "likes": ["q1"]},
    )
    view = client.get("/api/v1/users/progressuser", headers=headers).json()["storage"]
    assert view["progress"] == [{"quizId": "q1", "at": 1}]
    assert "q1" in view["likes"]
