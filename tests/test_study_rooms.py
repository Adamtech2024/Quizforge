"""Study room tests: membership, chat, notes, goals, timers, and permissions."""

from __future__ import annotations

from tests.helpers import auth_headers, signup


def make_user(client, name):
    return auth_headers(signup(client, name, "correct-horse-battery"))


def create_room(client, headers, name="Cell study", topic="Biology"):
    response = client.post(
        "/api/v1/study-rooms", json={"name": name, "topic": topic}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def join_room(client, headers, code):
    response = client.post("/api/v1/study-rooms/join", json={"code": code}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def state(client, headers, room_id, after=0):
    return client.get(
        f"/api/v1/study-rooms/{room_id}/state?afterMessageId={after}", headers=headers
    )


def test_create_join_list_and_membership(client):
    assert client.get("/api/v1/study-rooms").status_code == 401
    assert client.post("/api/v1/study-rooms", json={"name": "x"}).status_code == 401

    host = make_user(client, "roomhost")
    guest = make_user(client, "roomguest")
    created = create_room(client, host)
    room = created["room"]
    assert room["name"] == "Cell study"
    assert room["topic"] == "Biology"
    assert room["role"] == "host"
    assert room["isHost"] is True
    assert len(room["code"]) >= 6
    assert room["memberCount"] == 1
    assert created["members"][0]["isYou"] is True

    joined = join_room(client, guest, room["code"].lower())
    assert joined["room"]["id"] == room["id"]
    assert joined["room"]["role"] == "member"
    assert joined["room"]["memberCount"] == 2
    assert {row["name"] for row in joined["members"]} == {"roomhost", "roomguest"}

    host_list = client.get("/api/v1/study-rooms", headers=host).json()["rooms"]
    guest_list = client.get("/api/v1/study-rooms", headers=guest).json()["rooms"]
    assert [row["id"] for row in host_list] == [room["id"]]
    assert [row["id"] for row in guest_list] == [room["id"]]
    assert guest_list[0]["memberCount"] == 2
    assert guest_list[0]["code"] == room["code"]

    assert client.post("/api/v1/study-rooms/join", json={"code": "ZZZZZZ"}, headers=guest).status_code == 404
    closed = client.patch(
        f"/api/v1/study-rooms/{room['id']}", json={"status": "closed"}, headers=host
    )
    assert closed.status_code == 200 and closed.json()["room"]["status"] == "closed"
    late = make_user(client, "roomlate")
    assert client.post(
        "/api/v1/study-rooms/join", json={"code": room["code"]}, headers=late
    ).status_code == 400
    assert client.patch(
        f"/api/v1/study-rooms/{room['id']}", json={"status": "open"}, headers=host
    ).status_code == 200
    assert client.post(
        "/api/v1/study-rooms/join", json={"code": room["code"]}, headers=late
    ).status_code == 200


def test_messages_notes_tasks_and_polling(client):
    host = make_user(client, "msg_host")
    guest = make_user(client, "msg_guest")
    outsider = make_user(client, "msg_outsider")
    room = create_room(client, host)["room"]

    assert state(client, outsider, room["id"]).status_code == 403
    join_room(client, guest, room["code"])

    first = client.post(
        f"/api/v1/study-rooms/{room['id']}/messages",
        json={"body": "Start with chapter 3"},
        headers=host,
    )
    assert first.status_code == 200, first.text
    first_id = first.json()["lastMessageId"]
    poll = state(client, guest, room["id"]).json()
    assert [row["body"] for row in poll["messages"]] == ["Start with chapter 3"]
    assert poll["lastMessageId"] == first_id

    second = client.post(
        f"/api/v1/study-rooms/{room['id']}/messages",
        json={"body": "Then the practice paper"},
        headers=guest,
    )
    assert second.status_code == 200
    after = state(client, host, room["id"], first_id).json()
    assert [row["body"] for row in after["messages"]] == ["Then the practice paper"]
    assert state(client, outsider, room["id"], first_id).status_code == 403

    notes = client.patch(
        f"/api/v1/study-rooms/{room['id']}/notes",
        json={"notes": "Mitochondria = powerhouse"},
        headers=guest,
    )
    assert notes.status_code == 200
    assert notes.json()["notesUpdatedBy"] == "msg_guest"
    host_state = state(client, host, room["id"]).json()
    assert host_state["room"]["notes"] == "Mitochondria = powerhouse"
    assert host_state["room"]["notesUpdatedBy"] == "msg_guest"

    task = client.post(
        f"/api/v1/study-rooms/{room['id']}/tasks",
        json={"title": "Finish 20 questions"},
        headers=guest,
    )
    assert task.status_code == 200, task.text
    task_id = task.json()["task"]["id"]
    assert task.json()["task"]["canEdit"] is True

    done = client.patch(
        f"/api/v1/study-rooms/{room['id']}/tasks/{task_id}",
        json={"done": True},
        headers=host,
    )
    assert done.status_code == 200
    assert done.json()["task"]["done"] is True
    assert done.json()["task"]["doneBy"] is not None
    assert state(client, guest, room["id"]).json()["tasks"][0]["done"] is True

    host_task = client.post(
        f"/api/v1/study-rooms/{room['id']}/tasks",
        json={"title": "Host-only goal"},
        headers=host,
    ).json()["task"]
    assert client.patch(
        f"/api/v1/study-rooms/{room['id']}/tasks/{host_task['id']}",
        json={"title": "Renamed by guest"},
        headers=guest,
    ).status_code == 403
    assert client.delete(
        f"/api/v1/study-rooms/{room['id']}/tasks/{host_task['id']}", headers=guest
    ).status_code == 403
    assert client.delete(
        f"/api/v1/study-rooms/{room['id']}/tasks/{host_task['id']}", headers=host
    ).status_code == 200


def test_timer_is_host_only_and_pauses_resumes_resets(client):
    host = make_user(client, "timer_host")
    guest = make_user(client, "timer_guest")
    room = create_room(client, host)["room"]
    join_room(client, guest, room["code"])

    started = client.post(
        f"/api/v1/study-rooms/{room['id']}/timer",
        json={"action": "start", "seconds": 600},
        headers=host,
    )
    assert started.status_code == 200, started.text
    timer = started.json()["timer"]
    assert timer["running"] is True
    assert 590 <= timer["remaining"] <= 600
    assert timer["seconds"] == 600

    assert client.post(
        f"/api/v1/study-rooms/{room['id']}/timer",
        json={"action": "start", "seconds": 60},
        headers=guest,
    ).status_code == 403

    paused = client.post(
        f"/api/v1/study-rooms/{room['id']}/timer", json={"action": "pause"}, headers=host
    ).json()["timer"]
    assert paused["running"] is False
    assert 0 < paused["remaining"] <= 600

    resumed = client.post(
        f"/api/v1/study-rooms/{room['id']}/timer", json={"action": "resume"}, headers=host
    ).json()["timer"]
    assert resumed["running"] is True
    assert resumed["remaining"] >= paused["remaining"] - 2

    reset = client.post(
        f"/api/v1/study-rooms/{room['id']}/timer", json={"action": "reset"}, headers=host
    ).json()["timer"]
    assert reset["running"] is False
    assert reset["remaining"] == 600

    assert client.post(
        f"/api/v1/study-rooms/{room['id']}/timer", json={"action": "explode"}, headers=host
    ).status_code == 400


def test_leave_rejoin_and_host_controls(client):
    host = make_user(client, "ctrl_host")
    guest = make_user(client, "ctrl_guest")
    room = create_room(client, host)["room"]
    join_room(client, guest, room["code"])

    assert client.patch(
        f"/api/v1/study-rooms/{room['id']}", json={"name": "Hijacked"}, headers=guest
    ).status_code == 403
    assert client.delete(f"/api/v1/study-rooms/{room['id']}", headers=guest).status_code == 403

    patched = client.patch(
        f"/api/v1/study-rooms/{room['id']}",
        json={"name": "Cell deep dive", "topic": "Exams"},
        headers=host,
    )
    assert patched.status_code == 200
    assert patched.json()["room"]["name"] == "Cell deep dive"
    assert patched.json()["room"]["topic"] == "Exams"

    assert client.post(f"/api/v1/study-rooms/{room['id']}/leave", headers=guest).status_code == 200
    assert state(client, guest, room["id"]).status_code == 403
    assert client.get("/api/v1/study-rooms", headers=guest).json()["rooms"] == []

    rejoined = join_room(client, guest, room["code"])
    assert rejoined["room"]["id"] == room["id"]
    assert rejoined["room"]["memberCount"] == 2

    # The host can leave and reopen their own room without losing it.
    assert client.post(f"/api/v1/study-rooms/{room['id']}/leave", headers=host).status_code == 200
    host_rooms = client.get("/api/v1/study-rooms", headers=host).json()["rooms"]
    assert [row["id"] for row in host_rooms] == [room["id"]]
    assert state(client, host, room["id"]).status_code == 200

    assert client.delete(f"/api/v1/study-rooms/{room['id']}", headers=host).status_code == 200
    assert state(client, host, room["id"]).status_code == 404


def test_join_is_idempotent_and_requires_active_membership(client):
    host = make_user(client, "idem_host")
    guest = make_user(client, "idem_guest")
    room = create_room(client, host)["room"]

    first = join_room(client, guest, room["code"])
    second = join_room(client, guest, room["code"])
    assert first["room"]["memberCount"] == 2
    assert second["room"]["memberCount"] == 2
    assert len(second["members"]) == 2

    client.cookies.clear()
    assert client.post(
        f"/api/v1/study-rooms/{room['id']}/messages", json={"body": "hi"}
    ).status_code == 401
    assert client.post(
        f"/api/v1/study-rooms/{room['id']}/messages", json={"body": "hi"}, headers=guest
    ).status_code == 200
    assert client.patch(
        f"/api/v1/study-rooms/{room['id']}/notes", json={"notes": "x"}, headers=guest
    ).status_code == 200
