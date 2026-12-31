"""Authentication and session tests."""

from __future__ import annotations

from tests.helpers import auth_headers, signup


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_signup_signin_me_and_signout(client):
    response = signup(client, "alice", "correct-horse-battery", display_name="Alice")
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["username"] == "alice"
    assert body["token"]
    headers = auth_headers(response)

    me = client.get("/api/v1/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["user"]["username"] == "alice"
    assert me.json()["user"]["isAdmin"] is True  # first account becomes admin

    signout = client.post("/api/v1/auth/signout", headers=headers)
    assert signout.status_code == 200
    assert client.get("/api/v1/me", headers=headers).status_code == 401


def test_cookie_session_works_without_bearer(client):
    signup(client, "cookieuser", "correct-horse-battery")
    me = client.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json()["user"]["username"] == "cookieuser"


def test_signin_wrong_password_and_duplicate_username(client):
    signup(client, "bob", "correct-horse-battery")
    wrong = client.post("/api/v1/auth/signin", json={"username": "bob", "password": "nope-nope-nope"})
    assert wrong.status_code == 401

    duplicate = signup(client, "bob", "correct-horse-battery")
    assert duplicate.status_code == 409

    good = client.post("/api/v1/auth/signin", json={"username": "bob", "password": "correct-horse-battery"})
    assert good.status_code == 200
    assert good.json()["user"]["username"] == "bob"


def test_signup_validation(client):
    short = signup(client, "shorty", "1234567")
    assert short.status_code == 422

    bad_name = signup(client, "bad name!", "correct-horse-battery")
    assert bad_name.status_code == 400

    bad_email = signup(client, "emailuser", "correct-horse-battery", email="not-an-email")
    assert bad_email.status_code == 400


def test_me_requires_auth(client):
    assert client.get("/api/v1/me").status_code == 401


def test_profile_update_and_password_change(client):
    response = signup(client, "carol", "correct-horse-battery")
    headers = auth_headers(response)

    updated = client.post(
        "/api/v1/auth/update-profile",
        headers=headers,
        json={"displayName": "Carol C", "email": "carol@example.com", "bio": "hello"},
    )
    assert updated.status_code == 200
    assert updated.json()["user"]["displayName"] == "Carol C"

    changed = client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"currentPassword": "correct-horse-battery", "newPassword": "a-new-password"},
    )
    assert changed.status_code == 200
    new_headers = {"Authorization": f"Bearer {changed.json()['token']}"}

    # Drop the refreshed session cookie set by change-password so the request
    # exercises only the old bearer token (which must have been revoked).
    client.cookies.clear()
    assert client.get("/api/v1/me", headers=headers).status_code == 401
    assert client.get("/api/v1/me", headers=new_headers).status_code == 200


def test_password_reset_flow(client, monkeypatch):
    signup(client, "dave", "correct-horse-battery", email="dave@example.com")

    captured = {}

    async def fake_send(to, link):
        captured["to"] = to
        captured["link"] = link
        return True

    monkeypatch.setattr("app.accounts.api_auth.send_password_reset", fake_send)
    forgot = client.post("/api/v1/auth/forgot-password", json={"email": "dave@example.com"})
    assert forgot.status_code == 200
    payload = forgot.json()
    assert "reset_link" not in payload and "dev_reset_url" not in payload
    assert captured["to"] == "dave@example.com"
    token = captured["link"].split("reset_token=", 1)[1]

    reset = client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "password": "brand-new-password"},
    )
    assert reset.status_code == 200

    reuse = client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "password": "another-password"},
    )
    assert reuse.status_code == 400

    assert client.post(
        "/api/v1/auth/signin", json={"username": "dave", "password": "correct-horse-battery"}
    ).status_code == 401
    assert client.post(
        "/api/v1/auth/signin", json={"username": "dave", "password": "brand-new-password"}
    ).status_code == 200
