"""Admin panel API tests."""

from __future__ import annotations

from tests.helpers import auth_headers, signup

QUIZ = {
    "id": "qf3_admin_quiz",
    "title": "Admin test quiz",
    "public": True,
    "questions": [{"q": "1+1?", "options": ["1", "2"], "correct": 1, "type": "mcq"}],
}


def test_first_user_is_admin_and_others_are_not(client):
    admin = signup(client, "admin1")
    user = signup(client, "user1")
    assert admin.json()["user"]["isAdmin"] is True
    assert user.json()["user"]["isAdmin"] is False

    forbidden = client.get("/api/v1/admin/users", headers=auth_headers(user))
    assert forbidden.status_code == 403

    allowed = client.get("/api/v1/admin/users", headers=auth_headers(admin))
    assert allowed.status_code == 200
    assert {row["username"] for row in allowed.json()["users"]} == {"admin1", "user1"}


def test_admin_can_toggle_admin_and_delete_quiz(client):
    admin = signup(client, "admin2")
    user = signup(client, "user2")
    admin_headers = auth_headers(admin)

    client.post("/api/v1/sync", headers=auth_headers(user), json={"quizzes": [QUIZ]})

    toggle = client.post(
        "/api/v1/admin/toggle-admin", headers=admin_headers, json={"username": "user2"}
    )
    assert toggle.status_code == 200
    assert toggle.json()["isAdmin"] is True

    # The promoted user can now use the panel.
    assert client.get("/api/v1/admin/users", headers=auth_headers(user)).status_code == 200

    deleted = client.post(
        "/api/v1/admin/delete-quiz",
        headers=admin_headers,
        json={"username": "user2", "quizId": QUIZ["id"]},
    )
    assert deleted.status_code == 200
    assert client.get(f"/api/v1/quizzes/{QUIZ['id']}").status_code == 404


def test_admin_can_delete_user_but_not_self_or_primary(client):
    admin = signup(client, "admin3")
    signup(client, "victim")
    admin_headers = auth_headers(admin)

    deleted = client.post(
        "/api/v1/admin/delete-user", headers=admin_headers, json={"username": "victim"}
    )
    assert deleted.status_code == 200
    assert client.get("/api/v1/users/victim").status_code == 404

    self_delete = client.post(
        "/api/v1/admin/delete-user", headers=admin_headers, json={"username": "admin3"}
    )
    assert self_delete.status_code == 400

    signup(client, "adamtech2024")
    primary = client.post(
        "/api/v1/admin/delete-user", headers=admin_headers, json={"username": "adamtech2024"}
    )
    assert primary.status_code == 400


def test_admin_delete_quiz_checks_owner(client):
    admin = signup(client, "admin4")
    owner = signup(client, "owner4")
    other = signup(client, "other4")

    client.post("/api/v1/sync", headers=auth_headers(owner), json={"quizzes": [QUIZ]})

    wrong_owner = client.post(
        "/api/v1/admin/delete-quiz",
        headers=auth_headers(admin),
        json={"username": "other4", "quizId": QUIZ["id"]},
    )
    assert wrong_owner.status_code == 400

    assert client.get(f"/api/v1/quizzes/{QUIZ['id']}").status_code == 200


def test_audit_log_records_admin_actions(client):
    admin = signup(client, "admin5")
    signup(client, "user5")
    headers = auth_headers(admin)

    client.post("/api/v1/admin/delete-user", headers=headers, json={"username": "user5"})
    audit = client.get("/api/v1/admin/audit", headers=headers)
    assert audit.status_code == 200
    assert any(entry["action"] == "delete_user" for entry in audit.json()["entries"])
