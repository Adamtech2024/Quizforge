"""Classrooms tests: classes, rosters, assignments, grading, attendance."""

from __future__ import annotations

from tests.helpers import auth_headers, signup


def make_teacher(client):
    headers = auth_headers(signup(client, "teacher1", "correct-horse-battery"))
    created = client.post(
        "/api/v1/classrooms",
        json={"name": "Biology 101", "subject": "Science", "description": "Cells and systems."},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return headers, created.json()


def make_student(client, code):
    headers = auth_headers(signup(client, "student1", "correct-horse-battery"))
    joined = client.post("/api/v1/classrooms/join", json={"code": code}, headers=headers)
    assert joined.status_code == 200, joined.text
    return headers, joined.json()


def test_classrooms_require_auth(client):
    assert client.get("/api/v1/classrooms").status_code == 401
    assert client.post("/api/v1/classrooms", json={"name": "X"}).status_code == 401
    assert client.post("/api/v1/classrooms/join", json={"code": "ABCDEF"}).status_code == 401


def test_create_and_list_classroom(client):
    headers, classroom = make_teacher(client)
    assert classroom["name"] == "Biology 101"
    assert classroom["joinCode"]
    assert classroom["memberCount"] == 0
    assert classroom["role"] == "teacher"

    listed = client.get("/api/v1/classrooms", headers=headers).json()
    assert len(listed["teaching"]) == 1
    assert listed["joined"] == []


def test_student_joins_once_and_sees_own_detail(client):
    teacher, classroom = make_teacher(client)
    code = classroom["joinCode"]
    student, joined = make_student(client, code)
    assert joined["alreadyJoined"] is False
    assert joined["classroom"]["memberCount"] == 1

    again = client.post("/api/v1/classrooms/join", json={"code": code.lower()}, headers=student)
    assert again.status_code == 200
    assert again.json()["alreadyJoined"] is True

    student_detail = client.get(f"/api/v1/classrooms/{classroom['id']}", headers=student).json()
    assert student_detail["role"] == "student"
    assert "joinCode" not in student_detail
    assert "roster" not in student_detail

    teacher_detail = client.get(f"/api/v1/classrooms/{classroom['id']}", headers=teacher).json()
    assert teacher_detail["role"] == "teacher"
    assert teacher_detail["roster"][0]["name"] == "student1"
    assert teacher_detail["joinCode"] == code


def test_join_rejects_bad_or_archived_code(client):
    teacher, classroom = make_teacher(client)
    student = auth_headers(signup(client, "student2", "correct-horse-battery"))
    assert (
        client.post("/api/v1/classrooms/join", json={"code": "NOPE00"}, headers=student).status_code
        == 404
    )
    client.patch(
        f"/api/v1/classrooms/{classroom['id']}", json={"status": "archived"}, headers=teacher
    )
    assert (
        client.post(
            "/api/v1/classrooms/join", json={"code": classroom["joinCode"]}, headers=student
        ).status_code
        == 400
    )


def test_rotate_code_retires_old_code(client):
    teacher, classroom = make_teacher(client)
    rotated = client.post(f"/api/v1/classrooms/{classroom['id']}/rotate-code", headers=teacher)
    assert rotated.status_code == 200
    new_code = rotated.json()["joinCode"]
    assert new_code != classroom["joinCode"]
    student = auth_headers(signup(client, "student3", "correct-horse-battery"))
    assert (
        client.post(
            "/api/v1/classrooms/join", json={"code": classroom["joinCode"]}, headers=student
        ).status_code
        == 404
    )
    assert (
        client.post("/api/v1/classrooms/join", json={"code": new_code}, headers=student).status_code
        == 200
    )


def test_manual_member_add_and_remove(client):
    teacher, classroom = make_teacher(client)
    added = client.post(
        f"/api/v1/classrooms/{classroom['id']}/members", json={"name": "Guest Learner"}, headers=teacher
    )
    assert added.status_code == 201
    member = added.json()
    assert member["name"] == "Guest Learner"
    assert member["userId"] is None

    detail = client.get(f"/api/v1/classrooms/{classroom['id']}", headers=teacher).json()
    assert len(detail["roster"]) == 1

    removed = client.delete(
        f"/api/v1/classrooms/{classroom['id']}/members/{member['id']}", headers=teacher
    )
    assert removed.status_code == 200
    assert client.get(f"/api/v1/classrooms/{classroom['id']}", headers=teacher).json()["roster"] == []


def test_assignment_submit_grade_and_report_card(client):
    teacher, classroom = make_teacher(client)
    student, _ = make_student(client, classroom["joinCode"])

    created = client.post(
        f"/api/v1/classrooms/{classroom['id']}/assignments",
        json={"title": "Cell worksheet", "instructions": "Label the diagram.", "points": 50,
              "due": "2030-01-01"},
        headers=teacher,
    )
    assert created.status_code == 201, created.text
    assignment = created.json()
    assert assignment["points"] == 50
    assert assignment["due"]

    detail = client.get(f"/api/v1/classrooms/{classroom['id']}", headers=student).json()
    assert detail["assignments"][0]["submission"] is None

    submitted = client.post(
        f"/api/v1/classrooms/{classroom['id']}/assignments/{assignment['id']}/submit",
        json={"note": "Done in class"},
        headers=student,
    )
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "submitted"

    detail = client.get(f"/api/v1/classrooms/{classroom['id']}", headers=student).json()
    assert detail["assignments"][0]["submission"]["status"] == "submitted"
    assert detail["reportCard"]["submitted"] == 1

    member_id = detail["reportCard"]["member"]["id"]
    graded = client.post(
        f"/api/v1/classrooms/{classroom['id']}/assignments/{assignment['id']}/grade",
        json={"memberId": member_id, "score": 45, "total": 50, "feedback": "Nice work"},
        headers=teacher,
    )
    assert graded.status_code == 200, graded.text
    assert graded.json()["percentage"] == 90.0
    assert graded.json()["status"] == "graded"

    cards = client.get(f"/api/v1/classrooms/{classroom['id']}/report-cards", headers=teacher)
    assert cards.status_code == 200
    card = cards.json()["cards"][0]
    assert card["average"] == 90.0
    assert card["letter"] == "A-"
    assert card["rows"][0]["feedback"] == "Nice work"

    resubmit = client.post(
        f"/api/v1/classrooms/{classroom['id']}/assignments/{assignment['id']}/submit",
        json={},
        headers=student,
    )
    assert resubmit.status_code == 400


def test_attendance_upsert_and_summary(client):
    teacher, classroom = make_teacher(client)
    student, _ = make_student(client, classroom["joinCode"])
    detail = client.get(f"/api/v1/classrooms/{classroom['id']}", headers=teacher).json()
    member_id = detail["roster"][0]["id"]

    saved = client.post(
        f"/api/v1/classrooms/{classroom['id']}/attendance",
        json={"day": "2026-05-04", "records": [{"memberId": member_id, "status": "present"}]},
        headers=teacher,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["saved"] == 1

    again = client.post(
        f"/api/v1/classrooms/{classroom['id']}/attendance",
        json={"day": "2026-05-04", "records": [{"memberId": member_id, "status": "late", "note": "Bus"}]},
        headers=teacher,
    )
    assert again.json()["summary"]["counts"]["late"] == 1

    day = client.get(
        f"/api/v1/classrooms/{classroom['id']}/attendance?day=2026-05-04", headers=teacher
    ).json()
    assert day["records"][0]["status"] == "late"
    assert day["records"][0]["note"] == "Bus"
    assert day["summary"]["rate"] == 100.0

    bad = client.post(
        f"/api/v1/classrooms/{classroom['id']}/attendance",
        json={"day": "not-a-day", "records": []},
        headers=teacher,
    )
    assert bad.status_code == 400

    student_view = client.get(f"/api/v1/classrooms/{classroom['id']}", headers=student).json()
    assert student_view["attendance"]["summary"]["counts"]["late"] == 1


def test_permissions_and_delete(client):
    teacher, classroom = make_teacher(client)
    outsider = auth_headers(signup(client, "outsider", "correct-horse-battery"))
    assert client.get(f"/api/v1/classrooms/{classroom['id']}", headers=outsider).status_code == 404
    assert (
        client.patch(
            f"/api/v1/classrooms/{classroom['id']}", json={"name": "Hijacked"}, headers=outsider
        ).status_code
        == 403
    )
    assert (
        client.get(f"/api/v1/classrooms/{classroom['id']}/report-cards", headers=outsider).status_code
        == 403
    )

    deleted = client.delete(f"/api/v1/classrooms/{classroom['id']}", headers=teacher)
    assert deleted.status_code == 200
    assert client.get(f"/api/v1/classrooms/{classroom['id']}", headers=teacher).status_code == 404
