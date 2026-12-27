"""Google Classroom integration tests: OAuth grant, course linking, push + pull."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from app import models
from app.api import gclass as gclass_api
from app.config import settings
from app.db import SessionLocal
from app.accounts.oauth import CLASSROOM_SCOPES
from app.security import hash_token
from app.services import gclass
from app.services.gclass import GClassAPIError, GClassAuthError
from app.services.rate_limit import _RATE_LIMIT_MEMORY
from tests.helpers import auth_headers, signup

PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    _RATE_LIMIT_MEMORY.clear()
    yield
    _RATE_LIMIT_MEMORY.clear()


@contextmanager
def gclass_enabled():
    """Temporarily enable the Classroom OAuth client despite frozen settings."""
    fields = {
        "google_classroom_enabled": True,
        "google_client_id": "test-google-client",
        "google_client_secret": "test-google-secret",
    }
    previous = {key: getattr(settings, key) for key in fields}
    for key, value in fields.items():
        object.__setattr__(settings, key, value)
    try:
        yield
    finally:
        for key, value in previous.items():
            object.__setattr__(settings, key, value)


def make_user(client, username, email=None, display=None):
    """Sign up a user and return headers that work without cookie ambiguity."""
    response = signup(client, username, PASSWORD, email=email, display_name=display)
    assert response.status_code == 200, response.text
    token = response.json()["token"]
    with SessionLocal() as db:
        csrf = db.scalar(
            select(models.AuthSession.csrf_token).where(
                models.AuthSession.token_hash == hash_token(token)
            )
        )
        user_id = db.scalar(select(models.User.id).where(models.User.username == username))
    client.cookies.clear()
    return {"Authorization": f"Bearer {token}", "X-CSRF-Token": csrf or ""}, user_id


def add_connection(user_id, email="teacher@example.com", **overrides):
    values = {
        "user_id": user_id,
        "google_user_id": "g-teacher-1",
        "email": email,
        "name": "Teacher Google",
        "access_token": "at-valid",
        "refresh_token": "rt-valid",
        "token_expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        "scope": CLASSROOM_SCOPES,
        "status": "connected",
    }
    values.update(overrides)
    with SessionLocal() as db:
        row = models.GClassConnection(**values)
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def setup_class(client, monkeypatch, with_quiz=True):
    """Teacher with a connected Google account, one classroom and one quiz."""
    teacher, teacher_id = make_user(client, "teacher1", email="teacher@example.com")
    add_connection(teacher_id)
    created = client.post(
        "/api/v1/classrooms",
        json={"name": "Biology 101", "subject": "Science", "description": "Cells."},
        headers=teacher,
    )
    assert created.status_code == 201, created.text
    classroom = created.json()
    if with_quiz:
        with SessionLocal() as db:
            db.add(
                models.Quiz(
                    id="q_cells",
                    owner_id=teacher_id,
                    title="Cells Quiz",
                    category="Science",
                    is_public=True,
                    share_slug="cells-quiz",
                )
            )
            db.commit()
    return teacher, teacher_id, classroom


def fake_course(course_id="gc1", **kw):
    return gclass.normalize_course(
        {
            "id": course_id,
            "name": kw.get("name", "Biology 101"),
            "section": kw.get("section", "Period 2"),
            "ownerId": kw.get("ownerId", "g-teacher-1"),
            "enrollmentCode": kw.get("enrollmentCode", "ENR123"),
            "alternateLink": kw.get("alternateLink", f"https://classroom.google.com/c/{course_id}"),
            "courseState": "ACTIVE",
        }
    )


# ───────────────────────────── pure helpers ─────────────────────────────


def test_coursework_payload_and_grade_mapping():
    due = datetime(2026, 4, 1, 14, 30, tzinfo=timezone.utc)
    payload = gclass.build_coursework_payload(
        title="Cells homework", description="Do it", due_at=due, points=50
    )
    assert payload["workType"] == "ASSIGNMENT"
    assert payload["state"] == "PUBLISHED"
    assert payload["maxPoints"] == 50.0
    assert payload["dueDate"] == {"year": 2026, "month": 4, "day": 1}
    assert payload["dueTime"] == {"hours": 14, "minutes": 30, "seconds": 0}
    assert gclass.build_coursework_payload(title="X", description="", points=0).get("maxPoints") is None
    assert gclass.build_coursework_payload(title="X", description="", state="draft")["state"] == "DRAFT"
    assert gclass.coursework_update_mask(payload) == "title,description,state,maxPoints,dueDate,dueTime"

    assert gclass.local_grade(42.5, 50, 100) == (85.0, 100.0, 85.0)
    assert gclass.local_grade(8.5, 10, 100) == (85.0, 100.0, 85.0)
    assert gclass.local_grade(10, 10, 20) == (20.0, 20.0, 100.0)
    assert gclass.local_grade(None, 10, 100) == (0.0, 100.0, 0.0)

    remote = {
        "state": "RETURNED",
        "assignedGrade": 8.5,
        "draftGrade": 8.5,
        "maxPoints": 10,
        "turnedInAt": "2026-04-01T09:00:00Z",
        "returnedAt": "2026-04-02T10:00:00Z",
        "updateTime": "2026-04-02T10:00:00Z",
        "late": False,
    }
    plan = gclass.plan_local_update(remote, local_points=100, local_status="assigned")
    assert plan["status"] == "graded" and plan["score"] == 85.0 and plan["percentage"] == 85.0
    assert plan["graded_at"] == datetime(2026, 4, 2, 10, tzinfo=timezone.utc)
    assert (
        gclass.plan_local_update(
            remote, local_points=100, local_status="graded", local_score=85.0, local_total=100.0
        )
        is None
    )
    turned_in = {
        "state": "TURNED_IN",
        "late": True,
        "assignedGrade": None,
        "turnedInAt": "2026-04-03T12:00:00Z",
    }
    plan = gclass.plan_local_update(turned_in, local_points=100, local_status="assigned")
    assert plan["status"] == "late" and "score" not in plan
    # Never downgrade a locally graded row from an ungraded remote state.
    assert (
        gclass.plan_local_update(
            turned_in, local_points=100, local_status="graded", local_score=90.0, local_total=100.0
        )
        is None
    )
    assert gclass.plan_local_update({"state": "NEW"}, local_points=100, local_status="submitted") is None

    desc = gclass.compose_description(
        "Read chapter 3.",
        quiz_url="https://qf.example/quiz/q1",
        join_code="ABC123",
        site_url="https://qf.example",
    )
    assert "Read chapter 3." in desc and "/quiz/q1" in desc and "ABC123" in desc
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert gclass.token_needs_refresh(None, now) is True
    assert gclass.token_needs_refresh(now + timedelta(seconds=60), now) is True
    assert gclass.token_needs_refresh(now + timedelta(seconds=600), now) is False


# ─────────────────────────── status + connect ───────────────────────────


def test_status_requires_auth_and_disabled_by_default(client):
    assert client.get("/api/v1/gclass/status").status_code == 401
    headers, _ = make_user(client, "teacher1")
    body = client.get("/api/v1/gclass/status", headers=headers).json()
    assert body == {
        "enabled": False,
        "configured": False,
        "connected": False,
        "account": None,
        "links": {},
    }
    # Disabled connect sends the browser back to Classrooms with a message.
    response = client.get("/api/v1/gclass/connect", headers=headers, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/classrooms?gclass_error=")
    # Anonymous visitor is sent to login.
    anonymous = client.get("/api/v1/gclass/connect", follow_redirects=False)
    assert anonymous.status_code == 303
    assert anonymous.headers["location"] == "/login?next=%2Fclassrooms"


def test_connect_builds_offline_classroom_authorize_url(client):
    headers, _ = make_user(client, "teacher1")
    with gclass_enabled():
        client.cookies.clear()
        response = client.get("/api/v1/gclass/connect", headers=headers, follow_redirects=False)
    assert response.status_code == 303
    parsed = urlparse(response.headers["location"])
    query = parse_qs(parsed.query)
    assert parsed.netloc == "accounts.google.com"
    assert query["client_id"] == ["test-google-client"]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["code_challenge_method"] == ["S256"] and query["code_challenge"][0]
    assert query["redirect_uri"] == [f"{settings.app_base_url}/api/v1/gclass/callback"]
    scope = query["scope"][0]
    for needed in (
        "classroom.courses.readonly",
        "classroom.rosters.readonly",
        "classroom.coursework.students",
        "openid",
    ):
        assert needed in scope
    assert "qf_gclass" in response.cookies


def test_callback_rejects_bad_state_and_stores_tokens(client, monkeypatch):
    headers, user_id = make_user(client, "teacher1", email="teacher@example.com")

    async def fake_exchange(provider, code, verifier, redirect=None):
        assert code == "good-code" and verifier
        assert redirect.endswith("/api/v1/gclass/callback")
        return {
            "access_token": "at-new",
            "refresh_token": "rt-new",
            "expires_in": 3600,
            "scope": provider.scope,
        }

    async def fake_profile(provider, token):
        assert token == "at-new"
        return {"id": "g-1", "email": "teacher@example.com", "name": "Teacher G", "email_verified": True}

    monkeypatch.setattr("app.api.gclass.exchange_code_full", fake_exchange)
    monkeypatch.setattr("app.api.gclass.fetch_profile", fake_profile)

    with gclass_enabled():
        # Wrong state: rejected cleanly and cookie cleared.
        response = client.get(
            "/api/v1/gclass/callback?code=good-code&state=wrong", follow_redirects=False
        )
        assert response.status_code == 303
        assert response.headers["location"].startswith("/classrooms?gclass_error=")

        client.cookies.clear()
        start = client.get("/api/v1/gclass/connect", headers=headers, follow_redirects=False)
        state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
        response = client.get(
            f"/api/v1/gclass/callback?code=good-code&state={state}", follow_redirects=False
        )
        assert response.status_code == 303
        assert response.headers["location"] == "/classrooms?gclass=connected"

        # Pressing "connect" again without a new refresh_token keeps the old one.
        async def fake_exchange_no_rt(provider, code, verifier, redirect=None):
            return {"access_token": "at-2", "expires_in": 3600}

        monkeypatch.setattr("app.api.gclass.exchange_code_full", fake_exchange_no_rt)

        async def fake_profile_2(provider, token):
            return {"id": "g-1", "email": "teacher@example.com", "name": "Teacher G", "email_verified": True}

        monkeypatch.setattr("app.api.gclass.fetch_profile", fake_profile_2)
        client.cookies.clear()
        start = client.get("/api/v1/gclass/connect", headers=headers, follow_redirects=False)
        state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
        response = client.get(
            f"/api/v1/gclass/callback?code=good-code&state={state}", follow_redirects=False
        )
        assert response.headers["location"] == "/classrooms?gclass=connected"

    with SessionLocal() as db:
        conn = db.scalar(
            select(models.GClassConnection).where(models.GClassConnection.user_id == user_id)
        )
        assert conn is not None
        assert conn.email == "teacher@example.com" and conn.google_user_id == "g-1"
        assert conn.refresh_token == "rt-new" and conn.access_token == "at-2"
        assert conn.status == "connected"

    status = client.get("/api/v1/gclass/status", headers=headers).json()
    assert status["connected"] is True and status["account"]["email"] == "teacher@example.com"


# ─────────────────────────────── courses ───────────────────────────────


def test_courses_refreshes_expired_token_and_reauth_on_auth_error(client, monkeypatch):
    headers, teacher_id = make_user(client, "teacher1")
    conn_id = add_connection(
        teacher_id, token_expires_at=datetime.now(timezone.utc) - timedelta(minutes=5)
    )
    refreshed = []

    async def fake_refresh(provider, refresh_token):
        refreshed.append((provider.client_id, refresh_token))
        return {"access_token": "at-refreshed", "expires_in": 1800}

    async def fake_list(token):
        assert token == "at-refreshed"
        return [fake_course("gc1"), fake_course("gc2", name="Chem 201", ownerId="someone-else")]

    monkeypatch.setattr("app.api.gclass.refresh_access_token", fake_refresh)
    monkeypatch.setattr(gclass, "list_courses", fake_list)
    with gclass_enabled():
        response = client.get("/api/v1/gclass/courses", headers=headers)
    assert response.status_code == 200, response.text
    assert refreshed == [("test-google-client", "rt-valid")]
    courses = response.json()["courses"]
    assert [c["id"] for c in courses] == ["gc1", "gc2"]
    assert courses[0]["isOwner"] is True and courses[1]["isOwner"] is False
    with SessionLocal() as db:
        conn = db.get(models.GClassConnection, conn_id)
        assert conn.access_token == "at-refreshed"
        assert conn.token_expires_at is not None

    async def fake_forbidden(token):
        raise GClassAPIError("The caller does not have permission", status_code=403)

    monkeypatch.setattr(gclass, "list_courses", fake_forbidden)
    with gclass_enabled():
        forbidden = client.get("/api/v1/gclass/courses", headers=headers)
        assert forbidden.status_code == 403
        assert "refused" in forbidden.json()["detail"]

        async def fake_unauthorized(token):
            raise GClassAuthError()

        monkeypatch.setattr(gclass, "list_courses", fake_unauthorized)
        expired = client.get("/api/v1/gclass/courses", headers=headers)
        assert expired.status_code == 409
        assert "reconnect" in expired.json()["detail"].lower()
        status = client.get("/api/v1/gclass/status", headers=headers).json()
        assert status["connected"] is False
        assert status["account"]["reauthRequired"] is True
        # While reauth is required, Google-backed routes refuse until reconnected.
        assert client.get("/api/v1/gclass/courses", headers=headers).status_code == 409


# ──────────────────────── linking + roster import ────────────────────────


def test_link_course_permissions_and_detail(client, setup_gclass):
    monkeypatch = setup_gclass["monkeypatch"]
    teacher = setup_gclass["teacher"]
    classroom = setup_gclass["classroom"]
    other, _ = make_user(client, "other1")
    with gclass_enabled():
        assert client.post(
            "/api/v1/gclass/classrooms/" + classroom["id"] + "/link", json={}, headers=teacher
        ).status_code == 400
        assert client.post(
            "/api/v1/gclass/classrooms/" + classroom["id"] + "/link",
            json={"courseId": "gc1"},
            headers=other,
        ).status_code == 403

        async def fake_get_course(token, course_id):
            if course_id == "gc1":
                return fake_course("gc1")
            if course_id == "gc2":
                return fake_course("gc2", name="Chem 201")
            raise GClassAPIError("That Google Classroom item was not found.", status_code=404)

        monkeypatch.setattr(gclass, "get_course", fake_get_course)
        linked = client.post(
            "/api/v1/gclass/classrooms/" + classroom["id"] + "/link",
            json={"courseId": "gc1"},
            headers=teacher,
        )
        assert linked.status_code == 200, linked.text
        link = linked.json()["link"]
        assert link["courseId"] == "gc1" and link["courseName"] == "Biology 101"
        assert link["enrollmentCode"] == "ENR123"

        missing = client.post(
            "/api/v1/gclass/classrooms/" + classroom["id"] + "/link",
            json={"courseId": "nope"},
            headers=teacher,
        )
        assert missing.status_code == 404

        status = client.get("/api/v1/gclass/status", headers=teacher).json()
        assert status["links"][classroom["id"]]["courseId"] == "gc1"

        detail = client.get(f"/api/v1/classrooms/{classroom['id']}", headers=teacher).json()
        assert detail["gclass"]["courseId"] == "gc1" and detail["gclass"]["courseName"] == "Biology 101"

        unlinked = client.delete(
            f"/api/v1/gclass/classrooms/{classroom['id']}/link", headers=teacher
        )
        assert unlinked.status_code == 200 and unlinked.json() == {"ok": True, "linked": False}
        assert client.delete(
            f"/api/v1/gclass/classrooms/{classroom['id']}/link", headers=other
        ).status_code == 403
        detail = client.get(f"/api/v1/classrooms/{classroom['id']}", headers=teacher).json()
        assert detail["gclass"] is None


def test_import_roster_matches_accounts_and_is_idempotent(client, setup_gclass):
    monkeypatch = setup_gclass["monkeypatch"]
    teacher = setup_gclass["teacher"]
    classroom = setup_gclass["classroom"]
    ada, ada_id = make_user(client, "ada1", email="ada@example.com", display="Ada Lovelace")

    students = [
        {
            "userId": "gs-ada",
            "email": "ada@example.com",
            "fullName": "Ada Lovelace",
            "givenName": "Ada",
            "familyName": "Lovelace",
            "photoUrl": "",
        },
        {
            "userId": "gs-grace",
            "email": "grace@example.com",
            "fullName": "Grace Hopper",
            "givenName": "Grace",
            "familyName": "Hopper",
            "photoUrl": "",
        },
    ]

    async def fake_get_course(token, course_id):
        return fake_course(course_id)

    async def fake_students(token, course_id):
        assert course_id == "gc1"
        return list(students)

    monkeypatch.setattr(gclass, "get_course", fake_get_course)
    monkeypatch.setattr(gclass, "list_students", fake_students)
    with gclass_enabled():
        assert client.post(
            "/api/v1/gclass/classrooms/" + classroom["id"] + "/link",
            json={"courseId": "gc1"},
            headers=teacher,
        ).status_code == 200
        first = client.post(
            f"/api/v1/gclass/classrooms/{classroom['id']}/import-roster", headers=teacher
        )
        assert first.status_code == 200, first.text
        res = first.json()
        assert res["ok"] and res["total"] == 2 and res["imported"] == 2
        assert res["linkedAccounts"] == 1
        by_google = {row["googleUserId"]: row for row in res["students"]}
        assert by_google["gs-ada"]["linkedAccount"] is True
        assert by_google["gs-grace"]["linkedAccount"] is False

        second = client.post(
            f"/api/v1/gclass/classrooms/{classroom['id']}/import-roster", headers=teacher
        ).json()
        assert second["imported"] == 0 and second["matched"] == 2 and second["linkedAccounts"] == 1

        detail = client.get(f"/api/v1/classrooms/{classroom['id']}", headers=teacher).json()
        roster = {m["name"]: m for m in detail["roster"]}
        assert set(roster) == {"Ada Lovelace", "Grace Hopper"}
        assert roster["Ada Lovelace"]["userId"] == ada_id
        assert roster["Grace Hopper"]["userId"] is None
        # Linked by email so the existing student account owns the row.
        assert client.get("/api/v1/classrooms/" + classroom["id"], headers=ada).status_code == 200

    with SessionLocal() as db:
        links = db.scalars(select(models.GClassRosterLink)).all()
        assert len(links) == 2
        assert {link.google_user_id for link in links} == {"gs-ada", "gs-grace"}


# ─────────────────────── push: post assignments ───────────────────────


def test_post_assignment_create_update_and_repost(client, setup_gclass):
    monkeypatch = setup_gclass["monkeypatch"]
    teacher = setup_gclass["teacher"]
    teacher_id = setup_gclass["teacher_id"]
    classroom = setup_gclass["classroom"]
    other, _ = make_user(client, "other1")

    cid = classroom["id"]
    created = client.post(
        f"/api/v1/classrooms/{cid}/assignments",
        json={
            "title": "Cells homework",
            "instructions": "Read chapter 3.",
            "quizId": "q_cells",
            "due": "2026-04-01T14:30:00Z",
            "points": 50,
        },
        headers=teacher,
    )
    assert created.status_code == 201, created.text
    assignment = created.json()

    async def fake_get_course(token, course_id):
        return fake_course(course_id)

    calls = []

    async def fake_create(token, course_id, payload):
        calls.append(("create", course_id, payload))
        return {
            "id": "cw-100",
            "courseId": course_id,
            "title": payload["title"],
            "state": payload["state"],
            "alternateLink": f"https://classroom.google.com/c/{course_id}/a/cw-100",
            "maxPoints": payload.get("maxPoints"),
            "updateTime": "",
        }

    async def fake_update(token, course_id, coursework_id, payload):
        calls.append(("update", course_id, coursework_id, payload))
        if payload["title"] == "Force 404":
            raise GClassAPIError("That Google Classroom item was not found.", status_code=404)
        return {
            "id": coursework_id,
            "courseId": course_id,
            "title": payload["title"],
            "state": payload["state"],
            "alternateLink": f"https://classroom.google.com/c/{course_id}/a/{coursework_id}",
            "maxPoints": payload.get("maxPoints"),
            "updateTime": "",
        }

    monkeypatch.setattr(gclass, "get_course", fake_get_course)
    monkeypatch.setattr(gclass, "create_coursework", fake_create)
    monkeypatch.setattr(gclass, "update_coursework", fake_update)

    with gclass_enabled():
        # Must link the class first.
        unlinked = client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/post",
            json={},
            headers=teacher,
        )
        assert unlinked.status_code == 409

        assert client.post(
            f"/api/v1/gclass/classrooms/{cid}/link", json={"courseId": "gc1"}, headers=teacher
        ).status_code == 200

        posted = client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/post",
            json={},
            headers=teacher,
        )
        assert posted.status_code == 200, posted.text
        assert posted.json()["action"] == "posted"
        assert posted.json()["coursework"]["courseworkId"] == "cw-100"

        kind, course_id, payload = calls[-1]
        assert kind == "create" and course_id == "gc1"
        assert payload["title"] == "Cells homework"
        assert payload["workType"] == "ASSIGNMENT" and payload["state"] == "PUBLISHED"
        assert payload["maxPoints"] == 50.0
        assert payload["dueDate"] == {"year": 2026, "month": 4, "day": 1}
        assert payload["dueTime"] == {"hours": 14, "minutes": 30, "seconds": 0}
        description = payload["description"]
        assert "Read chapter 3." in description
        assert f"/quiz/q_cells" in description and classroom["joinCode"] in description
        assert "Powered by QuizForge" in description

        # Posting again updates the existing Google assignment.
        updated = client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/post",
            json={"state": "DRAFT"},
            headers=teacher,
        )
        assert updated.status_code == 200 and updated.json()["action"] == "updated"
        kind, course_id, coursework_id, payload = calls[-1]
        assert kind == "update" and coursework_id == "cw-100" and payload["state"] == "DRAFT"

        # Classroom detail exposes the mapping for the UI.
        detail = client.get(f"/api/v1/classrooms/{cid}", headers=teacher).json()
        assert detail["assignments"][0]["gclass"]["courseworkId"] == "cw-100"
        assert detail["assignments"][0]["gclass"]["state"] == "DRAFT"

        # A Google-side deletion (404 on update) transparently re-creates it.
        with SessionLocal() as db:
            db.add(
                models.ClassroomAssignment(
                    id="asg_force", classroom_id=cid, title="Force 404", points=10
                )
            )
            db.commit()
        first = client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/asg_force/post", json={}, headers=teacher
        )
        assert first.status_code == 200 and first.json()["action"] == "posted"
        second = client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/asg_force/post", json={}, headers=teacher
        )
        assert second.status_code == 200 and second.json()["action"] == "reposted"

        # Only the class teacher can post.
        assert client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/post",
            json={},
            headers=other,
        ).status_code == 403
        assert client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/nope/post", json={}, headers=teacher
        ).status_code == 404


# ───────────────────── pull: sync grades + completion ─────────────────────


def test_sync_grades_pull_completion_and_grades(client, setup_gclass):
    monkeypatch = setup_gclass["monkeypatch"]
    teacher = setup_gclass["teacher"]
    classroom = setup_gclass["classroom"]
    ada, ada_id = make_user(client, "ada1", email="ada@example.com", display="Ada Lovelace")
    cid = classroom["id"]

    assignment = client.post(
        f"/api/v1/classrooms/{cid}/assignments",
        json={"title": "Cells homework", "quizId": "q_cells", "points": 50},
        headers=teacher,
    ).json()

    students = [
        {"userId": "gs-ada", "email": "ada@example.com", "fullName": "Ada Lovelace"},
        {"userId": "gs-grace", "email": "grace@example.com", "fullName": "Grace Hopper"},
    ]
    state = {"submissions": []}

    async def fake_get_course(token, course_id):
        return fake_course(course_id)

    async def fake_create(token, course_id, payload):
        return {
            "id": "cw-100",
            "courseId": course_id,
            "title": payload["title"],
            "state": payload["state"],
            "alternateLink": f"https://classroom.google.com/c/{course_id}/a/cw-100",
            "maxPoints": payload.get("maxPoints"),
            "updateTime": "",
        }

    async def fake_students(token, course_id):
        return list(students)

    async def fake_submissions(token, course_id, coursework_id):
        return list(state["submissions"])

    monkeypatch.setattr(gclass, "get_course", fake_get_course)
    monkeypatch.setattr(gclass, "create_coursework", fake_create)
    monkeypatch.setattr(gclass, "list_students", fake_students)
    monkeypatch.setattr(gclass, "list_student_submissions", fake_submissions)

    with gclass_enabled():
        assert client.post(
            f"/api/v1/gclass/classrooms/{cid}/link", json={"courseId": "gc1"}, headers=teacher
        ).status_code == 200

        # Sync before the assignment is posted is rejected.
        assert client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/sync",
            headers=teacher,
        ).status_code == 409

        assert client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/post",
            json={},
            headers=teacher,
        ).status_code == 200

        state["submissions"] = [
            {
                "id": "s1",
                "userId": "gs-ada",
                "state": "RETURNED",
                "late": False,
                "assignedGrade": 42.5,
                "draftGrade": 42.5,
                "updateTime": "2026-04-02T10:00:00Z",
                "turnedInAt": "2026-04-01T09:00:00Z",
                "returnedAt": "2026-04-02T10:00:00Z",
            },
            {
                "id": "s2",
                "userId": "gs-grace",
                "state": "TURNED_IN",
                "late": True,
                "assignedGrade": None,
                "draftGrade": None,
                "updateTime": "2026-04-03T12:00:00Z",
                "turnedInAt": "2026-04-03T12:00:00Z",
                "returnedAt": None,
            },
        ]
        synced = client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/sync",
            headers=teacher,
        )
        assert synced.status_code == 200, synced.text
        res = synced.json()
        assert res["ok"] and res["graded"] == 1 and res["markedSubmitted"] == 1 and res["updated"] == 2
        by_google = {row["googleUserId"]: row for row in res["students"]}
        assert by_google["gs-ada"]["status"] == "graded"
        assert by_google["gs-ada"]["score"] == 42.5
        assert by_google["gs-ada"]["percentage"] == 85.0
        assert by_google["gs-grace"]["status"] == "late"
        assert by_google["gs-grace"]["percentage"] is None

        detail = client.get(f"/api/v1/classrooms/{cid}", headers=teacher).json()
        roster = {m["name"]: m for m in detail["roster"]}
        ada_member = roster["Ada Lovelace"]["id"]
        grace_member = roster["Grace Hopper"]["id"]
        grades = detail["assignments"][0]["grades"]
        assert grades[str(ada_member)]["status"] == "graded"
        assert grades[str(ada_member)]["score"] == 42.5
        assert grades[str(grace_member)]["status"] == "late"
        assert detail["assignments"][0]["gclass"]["syncedAt"]

        # Re-syncing identical state is a no-op.
        again = client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/sync",
            headers=teacher,
        ).json()
        assert again["updated"] == 0 and again["unchanged"] == 2

        # Grades improve / arrive; a new Google student is reported unmatched.
        state["submissions"] = [
            {
                "id": "s1",
                "userId": "gs-ada",
                "state": "RETURNED",
                "late": False,
                "assignedGrade": 50,
                "draftGrade": 50,
                "updateTime": "2026-04-04T10:00:00Z",
                "turnedInAt": "2026-04-01T09:00:00Z",
                "returnedAt": "2026-04-04T10:00:00Z",
            },
            {
                "id": "s2",
                "userId": "gs-grace",
                "state": "RETURNED",
                "late": True,
                "assignedGrade": 25,
                "draftGrade": 25,
                "updateTime": "2026-04-04T11:00:00Z",
                "turnedInAt": "2026-04-03T12:00:00Z",
                "returnedAt": "2026-04-04T11:00:00Z",
            },
            {
                "id": "s3",
                "userId": "gs-unknown",
                "state": "TURNED_IN",
                "late": False,
                "assignedGrade": None,
                "draftGrade": None,
                "updateTime": "2026-04-04T11:00:00Z",
            },
        ]
        improved = client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/sync",
            headers=teacher,
        ).json()
        assert improved["graded"] == 2 and improved["updated"] == 2
        assert len(improved["unmatched"]) == 1 and improved["unmatched"][0]["googleUserId"] == "gs-unknown"
        detail = client.get(f"/api/v1/classrooms/{cid}", headers=teacher).json()
        grades = detail["assignments"][0]["grades"]
        assert grades[str(ada_member)]["score"] == 50.0 and grades[str(ada_member)]["percentage"] == 100.0
        assert grades[str(grace_member)]["status"] == "graded"
        assert grades[str(grace_member)]["score"] == 25.0 and grades[str(grace_member)]["percentage"] == 50.0

        # A remote NEW state must not downgrade a locally graded submission.
        state["submissions"] = [
            {
                "id": "s1",
                "userId": "gs-ada",
                "state": "NEW",
                "late": False,
                "assignedGrade": None,
                "draftGrade": None,
                "updateTime": "",
                "turnedInAt": None,
                "returnedAt": None,
            }
        ]
        downgrade = client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/sync",
            headers=teacher,
        ).json()
        assert downgrade["updated"] == 0 and downgrade["unchanged"] == 1
        detail = client.get(f"/api/v1/classrooms/{cid}", headers=teacher).json()
        assert detail["assignments"][0]["grades"][str(ada_member)]["status"] == "graded"

    with SessionLocal() as db:
        states = db.scalars(select(models.GClassSubmissionState)).all()
        assert {row.google_user_id for row in states} == {"gs-ada", "gs-grace", "gs-unknown"}
        work = db.scalar(
            select(models.ClassroomSubmission).where(
                models.ClassroomSubmission.member_id == ada_member
            )
        )
        assert work.status == "graded" and work.score == 50.0 and work.total == 50.0


# ──────────────────── relink / unlink / disconnect ────────────────────


def test_relink_unlink_disconnect_preserve_local_data(client, setup_gclass):
    monkeypatch = setup_gclass["monkeypatch"]
    teacher = setup_gclass["teacher"]
    classroom = setup_gclass["classroom"]
    cid = classroom["id"]

    async def fake_get_course(token, course_id):
        return fake_course(course_id, name="Chem 201" if course_id == "gc2" else "Biology 101")

    async def fake_create(token, course_id, payload):
        return {
            "id": "cw-1",
            "courseId": course_id,
            "title": payload["title"],
            "state": payload["state"],
            "alternateLink": f"https://classroom.google.com/c/{course_id}/a/cw-1",
            "maxPoints": payload.get("maxPoints"),
            "updateTime": "",
        }

    async def fake_students(token, course_id):
        return [{"userId": "gs-ada", "email": "ada@example.com", "fullName": "Ada Lovelace"}]

    monkeypatch.setattr(gclass, "get_course", fake_get_course)
    monkeypatch.setattr(gclass, "create_coursework", fake_create)
    monkeypatch.setattr(gclass, "list_students", fake_students)

    with gclass_enabled():
        assert client.post(
            f"/api/v1/gclass/classrooms/{cid}/link", json={"courseId": "gc1"}, headers=teacher
        ).status_code == 200
        assignment = client.post(
            f"/api/v1/classrooms/{cid}/assignments",
            json={"title": "Cells homework", "points": 100},
            headers=teacher,
        ).json()
        assert client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/post",
            json={},
            headers=teacher,
        ).status_code == 200
        roster = client.post(f"/api/v1/gclass/classrooms/{cid}/import-roster", headers=teacher).json()
        assert roster["total"] == 1
        member_id = roster["students"][0]["memberId"]
        graded = client.post(
            f"/api/v1/classrooms/{cid}/assignments/{assignment['id']}/grade",
            json={"memberId": member_id, "score": 91, "status": "graded"},
            headers=teacher,
        )
        assert graded.status_code == 200, graded.text

        # Relinking to another Google course clears mappings, keeps local grades.
        relinked = client.post(
            f"/api/v1/gclass/classrooms/{cid}/link", json={"courseId": "gc2"}, headers=teacher
        )
        assert relinked.status_code == 200 and relinked.json()["link"]["courseName"] == "Chem 201"
        with SessionLocal() as db:
            assert db.scalar(select(models.GClassCourseworkLink)) is None
            assert db.scalar(select(models.GClassRosterLink)) is None
            work = db.scalar(select(models.ClassroomSubmission))
            assert work is not None and work.score == 91

        detail = client.get(f"/api/v1/classrooms/{cid}", headers=teacher).json()
        assert detail["gclass"]["courseId"] == "gc2"
        assert "gclass" not in detail["assignments"][0]

        # Post again under the new link, then disconnect wipes all Google state.
        assert client.post(
            f"/api/v1/gclass/classrooms/{cid}/assignments/{assignment['id']}/post",
            json={},
            headers=teacher,
        ).status_code == 200
        disconnected = client.post("/api/v1/gclass/disconnect", headers=teacher)
        assert disconnected.status_code == 200
        assert disconnected.json() == {"ok": True, "connected": False}

    with SessionLocal() as db:
        assert db.scalar(select(models.GClassConnection)) is None
        assert db.scalar(select(models.GClassCourseLink)) is None
        assert db.scalar(select(models.GClassCourseworkLink)) is None
        assert db.scalar(select(models.GClassRosterLink)) is None
        assert db.scalar(select(models.GClassSubmissionState)) is None
        assert db.get(models.Classroom, cid) is not None
        assert db.get(models.ClassroomAssignment, assignment["id"]) is not None
        assert db.scalar(select(models.ClassroomSubmission)) is not None

    with gclass_enabled():
        status = client.get("/api/v1/gclass/status", headers=teacher).json()
        assert status["connected"] is False and status["account"] is None
        # Disconnecting again is harmless.
        assert client.post("/api/v1/gclass/disconnect", headers=teacher).json() == {
            "ok": True,
            "connected": False,
        }


@pytest.fixture()
def setup_gclass(client, monkeypatch):
    teacher, teacher_id, classroom = setup_class(client, monkeypatch)
    return {
        "teacher": teacher,
        "teacher_id": teacher_id,
        "classroom": classroom,
        "monkeypatch": monkeypatch,
    }
