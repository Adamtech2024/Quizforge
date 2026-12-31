"""Live quiz tests: sessions, joins, answers, scoring, host controls, access."""

from __future__ import annotations

from tests.helpers import auth_headers, signup

QUESTIONS = [
    {
        "q": "Which organelle makes ATP?",
        "options": ["Nucleus", "Mitochondria", "Ribosome", "Golgi"],
        "correct": 1,
        "explanation": "Mitochondria produce ATP.",
        "type": "mcq",
    },
    {"q": "The cell membrane is selectively permeable.", "options": ["True", "False"], "correct": 0, "type": "tf"},
]


def make_user(client, name):
    return auth_headers(signup(client, name, "correct-horse-battery"))


def create_live(client, headers, questions=None, title="Cell quiz", seconds=60):
    response = client.post(
        "/api/v1/live-quiz",
        json={
            "title": title,
            "questions": QUESTIONS if questions is None else questions,
            "questionSeconds": seconds,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def join_live(client, code, headers=None, name="", token=""):
    return client.post(
        "/api/v1/live-quiz/join",
        json={"code": code, "name": name, "playerToken": token},
        headers=headers or {},
    )


def live_state(client, code, headers=None, token=""):
    suffix = f"?playerToken={token}" if token else ""
    return client.get(f"/api/v1/live-quiz/{code}/state{suffix}", headers=headers or {})


def answer(client, code, token, index, choice):
    # Player tokens are anonymous; drop any ambient user cookie from signup.
    client.cookies.clear()
    return client.post(
        f"/api/v1/live-quiz/{code}/answer",
        json={"playerToken": token, "questionIndex": index, "choice": choice},
    )


def test_create_join_lobby_and_host_only_start(client):
    assert client.post("/api/v1/live-quiz", json={"questions": QUESTIONS}).status_code == 401

    host = make_user(client, "livehost")
    created = create_live(client, host)
    session = created["session"]
    assert session["status"] == "lobby"
    assert session["questionCount"] == 2
    assert session["isHost"] is True
    assert session["questionSeconds"] == 60
    assert len(session["code"]) >= 6
    assert created["question"] is None

    guest = make_user(client, "liveguest")
    joined = join_live(client, session["code"].lower(), guest)
    assert joined.status_code == 200, joined.text
    token = joined.json()["token"]
    assert joined.json()["state"]["player"]["name"] == "liveguest"
    assert joined.json()["state"]["playerCount"] == 1

    guest_again = join_live(client, session["code"], guest)
    assert guest_again.json()["token"] == token
    assert guest_again.json()["state"]["playerCount"] == 1

    client.cookies.clear()
    anon = join_live(client, session["code"], name="Guest Ada")
    assert anon.status_code == 200
    anon_token = anon.json()["token"]
    assert anon.json()["state"]["player"]["name"] == "Guest Ada"
    assert join_live(client, session["code"], name="").status_code == 400

    assert live_state(client, session["code"], token=anon_token).json()["player"]["score"] == 0
    assert client.post(f"/api/v1/live-quiz/{session['code']}/start", headers=guest).status_code == 403
    started = client.post(f"/api/v1/live-quiz/{session['code']}/start", headers=host)
    assert started.status_code == 200, started.text
    assert started.json()["session"]["status"] == "active"
    assert started.json()["question"]["index"] == 0
    assert started.json()["question"]["q"].startswith("Which organelle")
    assert "correct" not in started.json()["question"]

    player_view = live_state(client, session["code"], token=anon_token).json()
    assert player_view["question"]["options"] == ["Nucleus", "Mitochondria", "Ribosome", "Golgi"]
    assert "correct" not in player_view["question"]
    assert player_view["players"] == []


def test_answers_scoring_reveal_and_finish(client):
    host = make_user(client, "scorehost")
    created = create_live(client, host, seconds=60)
    code = created["session"]["code"]
    one_headers = make_user(client, "scoreone")
    player_one = join_live(client, code, one_headers).json()["token"]
    player_two = join_live(client, code, make_user(client, "scoretwo")).json()["token"]
    assert client.post(f"/api/v1/live-quiz/{code}/start", headers=host).status_code == 200

    right = answer(client, code, player_one, 0, 1)
    assert right.status_code == 200, right.text
    assert right.json()["correct"] is True
    assert 1000 <= right.json()["points"] <= 1500
    assert right.json()["score"] == right.json()["points"]

    duplicate = answer(client, code, player_one, 0, 1)
    assert duplicate.status_code == 200
    assert duplicate.json()["alreadyAnswered"] is True
    assert duplicate.json()["score"] == right.json()["score"]

    wrong = answer(client, code, player_two, 0, 0)
    assert wrong.status_code == 200
    assert wrong.json()["correct"] is False
    assert wrong.json()["points"] == 0

    host_view = live_state(client, code, host).json()
    assert host_view["answeredCount"] == 2
    assert host_view["answerCounts"] == [1, 1, 0, 0]
    assert host_view["question"]["revealed"] is False
    assert len(host_view["players"]) == 2
    assert sum(1 for row in host_view["players"] if row["answered"]) == 2
    assert host_view["leaderboard"][0]["name"] == "scoreone"

    revealed = client.post(f"/api/v1/live-quiz/{code}/reveal", headers=host).json()
    assert revealed["session"]["revealed"] is True
    assert revealed["question"]["correct"] == 1
    assert revealed["question"]["explanation"] == "Mitochondria produce ATP."
    player_view = live_state(client, code, token=player_two).json()
    assert player_view["question"]["correct"] == 1
    assert player_view["answer"]["correct"] is False

    assert client.post(f"/api/v1/live-quiz/{code}/next", headers=host).status_code == 200
    second = live_state(client, code, token=player_one).json()
    assert second["question"]["index"] == 1
    assert second["question"]["type"] == "tf"
    assert answer(client, code, player_one, 1, 0).json()["correct"] is True

    finished = client.post(f"/api/v1/live-quiz/{code}/finish", headers=host)
    assert finished.status_code == 200
    assert finished.json()["session"]["status"] == "finished"
    assert answer(client, code, player_one, 1, 0).status_code == 400
    assert join_live(client, code, name="Too late").status_code == 400

    mine = client.get("/api/v1/live-quiz/mine", headers=host).json()
    assert [row["code"] for row in mine["hosted"]] == [code]
    joined = client.get("/api/v1/live-quiz/mine", headers=one_headers).json()
    assert [row["code"] for row in joined["joined"]] == [code]


def test_question_types_and_playable_filter(client):
    host = make_user(client, "typehost")
    questions = [
        {"q": "Powerhouse?", "options": ["Nucleus", "Mitochondria"], "correct": 1, "type": "mcq"},
        {"q": "Water is H2O.", "options": ["True", "False"], "correct": 0, "type": "tf"},
        {"q": "Name the organelle that makes ATP.", "options": ["mitochondria"], "correct": 0, "type": "fill"},
        {"q": "What is pi to two decimals?", "options": [], "correct": "3.14", "type": "numeric"},
        {"q": "Pick the organelles.", "options": ["Nucleus", "Mitochondria", "Ribosome"], "correct": "0,2", "type": "multiselect"},
        {"q": "Put these in order.", "options": ["A", "B"], "correct": "0,1", "type": "ordering"},
    ]
    created = create_live(client, host, questions=questions, seconds=120)
    assert created["session"]["questionCount"] == 5
    code = created["session"]["code"]
    client.cookies.clear()
    player = join_live(client, code, name="Type Tester").json()["token"]
    assert client.post(f"/api/v1/live-quiz/{code}/start", headers=host).status_code == 200

    assert answer(client, code, player, 0, 1).json()["correct"] is True
    assert client.post(f"/api/v1/live-quiz/{code}/next", headers=host).status_code == 200
    assert answer(client, code, player, 1, 0).json()["correct"] is True
    assert client.post(f"/api/v1/live-quiz/{code}/next", headers=host).status_code == 200
    assert answer(client, code, player, 2, "Mitochondria.").json()["correct"] is True
    assert client.post(f"/api/v1/live-quiz/{code}/next", headers=host).status_code == 200
    assert answer(client, code, player, 3, "3.14").json()["correct"] is True
    assert client.post(f"/api/v1/live-quiz/{code}/next", headers=host).status_code == 200
    assert answer(client, code, player, 4, [0, 2]).json()["correct"] is True
    wrong_multi = answer(client, code, player, 4, [0])
    assert wrong_multi.json()["alreadyAnswered"] is True

    state = live_state(client, code, token=player).json()
    assert state["player"]["score"] >= 5000

    bad = client.post(
        "/api/v1/live-quiz",
        json={"title": "Bad", "questions": [{"q": "Order these", "options": ["A", "B"], "correct": "0,1", "type": "ordering"}]},
        headers=host,
    )
    assert bad.status_code == 400
    empty = client.post("/api/v1/live-quiz", json={"title": "Empty"}, headers=host)
    assert empty.status_code == 400


def test_quiz_id_visibility_and_host_permissions(client):
    owner = make_user(client, "quizowner")
    other = make_user(client, "quizother")
    public = client.post(
        "/api/v1/sync",
        json={
            "quizzes": [
                {
                    "id": "quiz_live_public",
                    "title": "Public cells",
                    "public": True,
                    "questions": QUESTIONS,
                },
                {
                    "id": "quiz_live_private",
                    "title": "Private cells",
                    "public": False,
                    "questions": QUESTIONS,
                },
            ]
        },
        headers=owner,
    )
    assert public.status_code == 200, public.text

    assert client.post(
        "/api/v1/live-quiz", json={"quizId": "quiz_live_private"}, headers=other
    ).status_code == 403
    created = client.post(
        "/api/v1/live-quiz", json={"quizId": "quiz_live_public"}, headers=other
    )
    assert created.status_code == 200, created.text
    assert created.json()["session"]["questionCount"] == 2
    assert created.json()["session"]["quizTitle"] == "Public cells"
    own_private = client.post(
        "/api/v1/live-quiz", json={"quizId": "quiz_live_private"}, headers=owner
    )
    assert own_private.status_code == 200

    code = created.json()["session"]["code"]
    assert client.patch(
        f"/api/v1/live-quiz/{code}", json={"questionSeconds": 30}, headers=other
    ).status_code == 200
    assert live_state(client, code, other).json()["session"]["questionSeconds"] == 30
    assert client.patch(
        f"/api/v1/live-quiz/{code}", json={"questionSeconds": 30}, headers=owner
    ).status_code == 403
    assert client.post(f"/api/v1/live-quiz/{code}/start", headers=owner).status_code == 403
    assert client.post(f"/api/v1/live-quiz/{code}/start", headers=other).status_code == 200
    assert client.patch(
        f"/api/v1/live-quiz/{code}", json={"questionSeconds": 40}, headers=other
    ).status_code == 400
    assert client.post(f"/api/v1/live-quiz/{code}/next", headers=owner).status_code == 403
    assert client.post(f"/api/v1/live-quiz/{code}/reveal", headers=owner).status_code == 403
    assert client.post(f"/api/v1/live-quiz/{code}/finish", headers=owner).status_code == 403
    assert client.delete(f"/api/v1/live-quiz/{code}", headers=owner).status_code == 403


def test_player_reconnect_kick_and_delete(client):
    host = make_user(client, "kickhost")
    created = create_live(client, host)
    code = created["session"]["code"]
    client.cookies.clear()
    anon = join_live(client, code, name="Kick Me").json()
    token = anon["token"]
    player_id = anon["state"]["player"]["id"]

    again = join_live(client, code, name="Ignored", token=token)
    assert again.status_code == 200
    assert again.json()["token"] == token
    assert again.json()["state"]["player"]["id"] == player_id

    assert client.post(
        f"/api/v1/live-quiz/{code}/players/{player_id}/remove", headers=host
    ).status_code == 200
    kicked = live_state(client, code, token=token).json()
    assert kicked["player"]["status"] == "removed"
    assert client.post(f"/api/v1/live-quiz/{code}/start", headers=host).status_code == 200
    assert answer(client, code, token, 0, 1).status_code == 403
    assert join_live(client, code, name="Kick Me", token=token).status_code == 403

    assert client.delete(f"/api/v1/live-quiz/{code}", headers=host).status_code == 200
    assert live_state(client, code).status_code == 404
    assert client.get("/api/v1/live-quiz/mine", headers=host).json()["hosted"] == []


def test_answer_validation_and_state_shape(client):
    host = make_user(client, "validhost")
    created = create_live(client, host)
    code = created["session"]["code"]
    client.cookies.clear()
    token = join_live(client, code, name="Validator").json()["token"]
    assert answer(client, code, token, 0, 1).status_code == 400  # lobby
    client.post(f"/api/v1/live-quiz/{code}/start", headers=host)
    assert answer(client, code, token, 9, 1).status_code == 400
    assert answer(client, code, token, 0, None).status_code == 400
    assert answer(client, code, token, 0, 99).status_code == 200  # valid shape, wrong answer
    assert client.post(
        f"/api/v1/live-quiz/{code}/answer",
        json={"playerToken": "not-a-real-token", "questionIndex": 0, "choice": 1},
    ).status_code == 404
    state = live_state(client, code, token=token).json()
    assert set(["session", "question", "answer", "leaderboard", "player"]).issubset(state)
    assert state["session"]["host"]["username"] == "validhost"
    assert state["question"]["secondsRemaining"] >= 0
    assert state["question"]["deadline"] > 0
