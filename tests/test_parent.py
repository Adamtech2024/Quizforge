"""Parent Portal tests: invite codes, links, progress, pausing, messages."""

from __future__ import annotations

from tests.helpers import auth_headers, signup


def setup_family(client):
    """Teacher owns a class, student joins it, and student makes an invite."""
    teacher = auth_headers(signup(client, "teacher1", "correct-horse-battery"))
    classroom = client.post(
        "/api/v1/classrooms", json={"name": "Physics", "subject": "Science"}, headers=teacher
    ).json()
    student = auth_headers(signup(client, "student1", "correct-horse-battery"))
    joined = client.post(
        "/api/v1/classrooms/join", json={"code": classroom["joinCode"]}, headers=student
    )
    assert joined.status_code == 200
    invite = client.post("/api/v1/parent/invite", headers=student)
    assert invite.status_code == 200
    return teacher, student, classroom, invite.json()["code"]


def test_parent_endpoints_require_auth(client):
    assert client.get("/api/v1/parent/invite").status_code == 401
    assert client.get("/api/v1/parent/children").status_code == 401
    assert client.post("/api/v1/parent/link", json={"code": "ABCDEFGH"}).status_code == 401


def test_student_invite_lifecycle(client):
    headers = auth_headers(signup(client, "student1", "correct-horse-battery"))
    empty = client.get("/api/v1/parent/invite", headers=headers).json()
    assert empty["invite"] is None

    first = client.post("/api/v1/parent/invite", headers=headers).json()
    second = client.post("/api/v1/parent/invite", headers=headers).json()
    assert first["code"] == second["code"]

    assert client.delete("/api/v1/parent/invite", headers=headers).status_code == 200
    assert client.get("/api/v1/parent/invite", headers=headers).json()["invite"] is None


def test_parent_redeems_code_and_sees_child(client):
    teacher, student, classroom, code = setup_family(client)
    parent = auth_headers(signup(client, "parent1", "correct-horse-battery"))

    own = client.post("/api/v1/parent/link", json={"code": code}, headers=student)
    assert own.status_code == 400

    linked = client.post("/api/v1/parent/link", json={"code": code.lower()}, headers=parent)
    assert linked.status_code == 201, linked.text
    link = linked.json()
    assert link["status"] == "active"
    assert link["student"]["username"] == "student1"

    children = client.get("/api/v1/parent/children", headers=parent).json()["children"]
    assert len(children) == 1
    assert children[0]["classroomCount"] == 1

    detail = client.get(f"/api/v1/parent/children/{link['id']}", headers=parent).json()
    assert detail["role"] == "parent"
    assert detail["classrooms"][0]["name"] == "Physics"
    assert detail["classrooms"][0]["reportCard"] is not None

    student_side = client.get("/api/v1/parent/invite", headers=student).json()
    assert student_side["invite"] is None
    assert student_side["parents"][0]["id"] == link["id"]

    other_parent = auth_headers(signup(client, "parent2", "correct-horse-battery"))
    reused = client.post("/api/v1/parent/link", json={"code": code}, headers=other_parent)
    assert reused.status_code == 400


def test_parent_pause_and_student_revoke(client):
    teacher, student, _classroom, code = setup_family(client)
    parent = auth_headers(signup(client, "parent1", "correct-horse-battery"))
    link = client.post("/api/v1/parent/link", json={"code": code}, headers=parent).json()

    paused = client.patch(
        f"/api/v1/parent/children/{link['id']}", json={"status": "paused"}, headers=parent
    )
    assert paused.status_code == 200
    detail = client.get(f"/api/v1/parent/children/{link['id']}", headers=parent).json()
    assert detail["paused"] is True
    assert detail["classrooms"] == []

    resumed = client.patch(
        f"/api/v1/parent/children/{link['id']}", json={"status": "active"}, headers=parent
    )
    assert resumed.json()["status"] == "active"
    assert client.get(f"/api/v1/parent/children/{link['id']}", headers=parent).json()["classrooms"]

    denied = client.patch(
        f"/api/v1/parent/children/{link['id']}", json={"status": "revoked"}, headers=parent
    )
    assert denied.status_code == 403

    revoked = client.patch(
        f"/api/v1/parent/children/{link['id']}", json={"status": "revoked"}, headers=student
    )
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"

    resurrect = client.patch(
        f"/api/v1/parent/children/{link['id']}", json={"status": "active"}, headers=parent
    )
    assert resurrect.status_code == 403


def test_messages_thread_parent_student_and_teacher(client):
    teacher, student, _classroom, code = setup_family(client)
    parent = auth_headers(signup(client, "parent1", "correct-horse-battery"))
    link = client.post("/api/v1/parent/link", json={"code": code}, headers=parent).json()

    sent = client.post(
        f"/api/v1/parent/children/{link['id']}/messages",
        json={"body": "How is the physics unit going?"},
        headers=parent,
    )
    assert sent.status_code == 201, sent.text

    student_inbox = client.get("/api/v1/parent/invite", headers=student).json()["parents"]
    assert student_inbox[0]["hasUnread"] is True

    student_view = client.get(
        f"/api/v1/parent/children/{link['id']}/messages", headers=student
    ).json()["messages"]
    assert len(student_view) == 1
    assert student_view[0]["body"].startswith("How is")
    assert student_view[0]["mine"] is False

    # The teacher of the student's class can join the same thread.
    teacher_view = client.get(
        f"/api/v1/parent/children/{link['id']}/messages", headers=teacher
    ).json()["messages"]
    assert len(teacher_view) == 1
    reply = client.post(
        f"/api/v1/parent/children/{link['id']}/messages",
        json={"body": "We are covering forces this week."},
        headers=teacher,
    )
    assert reply.status_code == 201

    outsider = auth_headers(signup(client, "outsider", "correct-horse-battery"))
    assert (
        client.get(f"/api/v1/parent/children/{link['id']}/messages", headers=outsider).status_code
        == 404
    )
    assert (
        client.get(f"/api/v1/parent/children/{link['id']}", headers=outsider).status_code == 404
    )
    assert (
        client.post(
            f"/api/v1/parent/children/{link['id']}/messages",
            json={"body": "hello"},
            headers=outsider,
        ).status_code
        == 404
    )

    marked = client.post(f"/api/v1/parent/children/{link['id']}/messages/read", headers=parent)
    assert marked.status_code == 200
    assert marked.json()["read"] == 1

    student_inbox = client.get("/api/v1/parent/invite", headers=student).json()["parents"]
    assert student_inbox[0]["hasUnread"] is False


def test_student_cannot_link_own_code_twice(client):
    teacher, student, _classroom, code = setup_family(client)
    parent = auth_headers(signup(client, "parent1", "correct-horse-battery"))
    assert client.post("/api/v1/parent/link", json={"code": code}, headers=parent).status_code == 201
    again = client.post("/api/v1/parent/link", json={"code": code}, headers=parent)
    assert again.status_code == 201
    assert again.json()["status"] == "active"
    assert len(client.get("/api/v1/parent/children", headers=parent).json()["children"]) == 1
