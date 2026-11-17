"""Shared test helpers."""

from __future__ import annotations

from fastapi.testclient import TestClient


def signup(
    client: TestClient,
    username: str = "alice",
    password: str = "correct-horse-battery",
    email: str | None = None,
    display_name: str | None = None,
):
    payload = {"username": username, "password": password}
    if email:
        payload["email"] = email
    if display_name:
        payload["displayName"] = display_name
    return client.post("/api/v1/auth/signup", json=payload)


def auth_headers(response) -> dict[str, str]:
    token = response.json().get("token", "")
    return {"Authorization": f"Bearer {token}"} if token else {}
