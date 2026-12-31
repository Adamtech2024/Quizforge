"""Public Courses tests: authoring CRUD, publishing, enrolment, certificates."""

from __future__ import annotations

from app.api import courses as courses_api
from tests.helpers import auth_headers, signup


def course_payload(**overrides):
    payload = {
        "title": "Intro to Astronomy",
        "description": "A short tour of the night sky.",
        "level": "beginner",
        "category": "Science",
        "tags": ["space", "stars"],
        "certificateEnabled": True,
        "modules": [
            {
                "id": "m1",
                "title": "The sky at night",
                "summary": "Orientation",
                "lessons": [
                    {"id": "m1l1", "title": "Finding north", "minutes": 20,
                     "objectives": ["Use Polaris"], "content": "Look up.",
                     "keyTerms": [{"term": "Polaris", "definition": "The north star."}],
                     "quiz": [{"q": "Which star is north?", "options": ["Polaris", "Sirius"],
                               "correct": 0, "type": "mcq"}]},
                    {"id": "m1l2", "title": "Star colours", "minutes": 25, "content": "Hot and cold."},
                ],
            },
            {
                "id": "m2",
                "title": "Our solar system",
                "summary": "Planets",
                "lessons": [
                    {"id": "m2l1", "title": "Rocky worlds", "minutes": 30, "content": "Inner planets."},
                ],
            },
        ],
    }
    payload.update(overrides)
    return payload


# ─────────────────────────── authoring ───────────────────────────


def test_course_crud_and_stats(client):
    assert client.get("/api/v1/courses").status_code == 401
    assert client.post("/api/v1/courses", json=course_payload()).status_code == 401

    headers = auth_headers(signup(client, "teacher1", "correct-horse-battery"))
    created = client.post("/api/v1/courses", json=course_payload(), headers=headers)
    assert created.status_code == 200
    course = created.json()
    assert course["status"] == "draft"
    assert course["slug"]
    assert course["stats"] == {"modules": 2, "lessons": 3, "minutes": 75, "questions": 1, "hours": 1.2}

    listed = client.get("/api/v1/courses", headers=headers).json()["courses"]
    assert [c["id"] for c in listed] == [course["id"]]
    assert "modules" not in listed[0]

    updated = client.patch(
        f"/api/v1/courses/{course['id']}",
        json=course_payload(title="Astronomy 101", level="intermediate"),
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Astronomy 101"
    assert updated.json()["level"] == "intermediate"

    assert client.delete(f"/api/v1/courses/{course['id']}", headers=headers).status_code == 200
    assert client.get(f"/api/v1/courses/{course['id']}", headers=headers).status_code == 404


def test_publish_requires_a_lesson(client):
    headers = auth_headers(signup(client, "teacher2", "correct-horse-battery"))
    empty = client.post("/api/v1/courses", json=course_payload(modules=[]), headers=headers).json()
    assert client.post(f"/api/v1/courses/{empty['id']}/publish", headers=headers).status_code == 400

    full = client.post("/api/v1/courses", json=course_payload(), headers=headers).json()
    published = client.post(f"/api/v1/courses/{full['id']}/publish", headers=headers)
    assert published.status_code == 200
    assert published.json()["status"] == "published"
    assert published.json()["learnUrl"].endswith(full["slug"])

    assert client.post(f"/api/v1/courses/{full['id']}/unpublish", headers=headers).json()["status"] == "draft"


def test_course_ownership(client):
    alice = auth_headers(signup(client, "teacher3", "correct-horse-battery"))
    bob = auth_headers(signup(client, "teacher4", "correct-horse-battery"))
    course = client.post("/api/v1/courses", json=course_payload(), headers=alice).json()
    assert client.get(f"/api/v1/courses/{course['id']}", headers=bob).status_code == 404
    assert client.delete(f"/api/v1/courses/{course['id']}", headers=bob).status_code == 404
    assert client.get(f"/api/v1/courses/{course['id']}/roster", headers=bob).status_code == 404


# ─────────────────────────── public + learning ───────────────────────────


def test_public_catalog_and_enrolment_flow(client):
    headers = auth_headers(signup(client, "teacher5", "correct-horse-battery"))
    course = client.post("/api/v1/courses", json=course_payload(), headers=headers).json()
    assert client.get("/api/v1/courses/public").json()["courses"] == []
    assert client.get(f"/api/v1/courses/public/{course['slug']}").status_code == 404

    client.post(f"/api/v1/courses/{course['id']}/publish", headers=headers)
    catalog = client.get("/api/v1/courses/public").json()["courses"]
    assert len(catalog) == 1
    assert catalog[0]["title"] == "Intro to Astronomy"

    public = client.get(f"/api/v1/courses/public/{course['slug']}").json()
    assert public["stats"]["lessons"] == 3

    client.cookies.clear()
    enrolled = client.post(
        f"/api/v1/courses/public/{course['slug']}/enroll", json={"name": "Sam"}
    )
    assert enrolled.status_code == 200
    token = enrolled.json()["token"]
    assert enrolled.json()["percent"] == 0
    assert enrolled.json()["course"]["title"] == "Intro to Astronomy"

    # Unknown lesson rejected.
    bad = client.post(
        f"/api/v1/courses/public/{course['slug']}/progress",
        json={"token": token, "lessonId": "nope", "done": True},
    )
    assert bad.status_code == 404

    # Certificate blocked until 100%.
    early = client.post(
        f"/api/v1/courses/public/{course['slug']}/certificate", json={"token": token, "name": "Sam"}
    )
    assert early.status_code == 400

    for lesson in ("m1l1", "m1l2", "m2l1"):
        res = client.post(
            f"/api/v1/courses/public/{course['slug']}/progress",
            json={"token": token, "lessonId": lesson, "done": True},
        )
        assert res.status_code == 200
    final = res.json()
    assert final["percent"] == 100
    assert final["completedAt"]

    resumed = client.get(f"/api/v1/courses/public/{course['slug']}/progress/{token}")
    assert resumed.status_code == 200
    assert resumed.json()["percent"] == 100
    assert set(resumed.json()["done"]) == {"m1l1", "m1l2", "m2l1"}
    assert client.get("/api/v1/courses/public/nope/progress/zzz").status_code == 404

    cert = client.post(
        f"/api/v1/courses/public/{course['slug']}/certificate", json={"token": token, "name": "Sam Lee"}
    )
    assert cert.status_code == 200
    code = cert.json()["certificateCode"]
    assert code.startswith("QF-")

    verified = client.get(f"/api/v1/courses/certificate/{code}")
    assert verified.status_code == 200
    assert verified.json()["learnerName"] == "Sam Lee"
    assert verified.json()["percent"] == 100
    assert client.get("/api/v1/courses/certificate/QF-NOPE").status_code == 404

    # Un-completing a lesson lowers progress again.
    undone = client.post(
        f"/api/v1/courses/public/{course['slug']}/progress",
        json={"token": token, "lessonId": "m2l1", "done": False},
    )
    assert undone.json()["percent"] == 67


def test_roster_reports_learners_and_completion(client):
    headers = auth_headers(signup(client, "teacher6", "correct-horse-battery"))
    course = client.post("/api/v1/courses", json=course_payload(), headers=headers).json()
    client.post(f"/api/v1/courses/{course['id']}/publish", headers=headers)

    client.cookies.clear()
    token = client.post(
        f"/api/v1/courses/public/{course['slug']}/enroll", json={"name": "Alex"}
    ).json()["token"]
    for lesson in ("m1l1", "m1l2", "m2l1"):
        client.post(
            f"/api/v1/courses/public/{course['slug']}/progress",
            json={"token": token, "lessonId": lesson},
        )

    roster = client.get(f"/api/v1/courses/{course['id']}/roster", headers=headers)
    assert roster.status_code == 200
    body = roster.json()
    assert body["total"] == 1
    assert body["completed"] == 1
    assert body["learners"][0]["learnerName"] == "Alex"


def test_enrolled_list_for_signed_in_learner(client):
    assert client.get("/api/v1/courses/enrolled").status_code == 401

    teacher = auth_headers(signup(client, "teacher7", "correct-horse-battery"))
    course = client.post("/api/v1/courses", json=course_payload(), headers=teacher).json()
    client.post(f"/api/v1/courses/{course['id']}/publish", headers=teacher)

    learner = auth_headers(signup(client, "pupil7", "correct-horse-battery"))
    client.post(
        f"/api/v1/courses/public/{course['slug']}/enroll", json={"name": ""}, headers=learner
    )
    enrolled = client.get("/api/v1/courses/enrolled", headers=learner).json()["enrollments"]
    assert len(enrolled) == 1
    assert enrolled[0]["learnerName"] == "pupil7"


def test_certificates_can_be_disabled(client):
    headers = auth_headers(signup(client, "teacher8", "correct-horse-battery"))
    course = client.post(
        "/api/v1/courses", json=course_payload(certificateEnabled=False), headers=headers
    ).json()
    client.post(f"/api/v1/courses/{course['id']}/publish", headers=headers)
    client.cookies.clear()
    token = client.post(f"/api/v1/courses/public/{course['slug']}/enroll", json={}).json()["token"]
    for lesson in ("m1l1", "m1l2", "m2l1"):
        client.post(
            f"/api/v1/courses/public/{course['slug']}/progress",
            json={"token": token, "lessonId": lesson},
        )
    res = client.post(f"/api/v1/courses/public/{course['slug']}/certificate", json={"token": token})
    assert res.status_code == 400


def test_publish_route_helper_still_exported():
    # Guard against accidental removal of the module-level import seams.
    assert hasattr(courses_api, "generate")
    assert courses_api.router.prefix == "/api/v1"
