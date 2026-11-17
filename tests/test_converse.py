"""Conversational tools: AI Tutor, Visual Tutor, Debate, Time Traveler."""

from __future__ import annotations

from app.api import converse as converse_api
from app.services import converse as converse_service

NOTES = """# Cell biology
- Nucleus stores DNA and controls the cell
- Mitochondria release energy as ATP
- Ribosomes build proteins
- Chloroplasts carry out photosynthesis
"""


# ─────────────────────────── AI TUTOR ───────────────────────────


def test_local_tutor_reply_per_mode():
    messages = [{"role": "user", "content": "What is osmosis?"}]
    for mode in ("socratic", "gentle", "challenging", "exam", "explain"):
        result = converse_service.local_tutor_reply(messages, mode)
        assert result["reply"]
        assert result["mode"] == mode
        assert result["provider"] == "local"
        assert "note" in result


def test_local_tutor_reply_strips_question_word():
    result = converse_service.local_tutor_reply([{"role": "user", "content": "what is osmosis?"}], "gentle")
    assert "osmosis" in result["reply"]


def test_parse_tutor_strips_fences():
    assert converse_service.parse_tutor("```\nHello there.\n```") == "Hello there."
    assert converse_service.parse_tutor("   ") is None


def test_tutor_endpoint_local_fallback(client):
    response = client.post("/api/v1/tutor/chat", json={"messages": [{"role": "user", "content": "Explain mitosis."}]})
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert data["reply"]
    assert data["mode"] == "socratic"


def test_tutor_endpoint_rejects_empty(client):
    assert client.post("/api/v1/tutor/chat", json={"messages": []}).status_code == 400


def test_tutor_endpoint_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        assert "Tutor:" in prompt
        assert "Socratic" in system
        return ("Ask yourself what a semi-permeable membrane does.", "openrouter")

    monkeypatch.setattr(converse_api, "generate", fake_generate)
    response = client.post(
        "/api/v1/tutor/chat",
        json={"messages": [{"role": "user", "content": "Osmosis?"}], "mode": "socratic"},
    )
    assert response.status_code == 200
    assert response.json()["provider"] == "openrouter"
    assert "semi-permeable" in response.json()["reply"]


def test_tutor_stream_falls_back_to_local(client):
    response = client.post("/api/v1/tutor/chat/stream", json={"messages": [{"role": "user", "content": "Hi"}]})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert '"provider": "local"' in response.text.replace("'", '"')
    assert response.text.rstrip().endswith("}")


def test_tutor_stream_rejects_empty(client):
    assert client.post("/api/v1/tutor/chat/stream", json={"messages": []}).status_code == 400


# ─────────────────────────── VISUAL TUTOR ───────────────────────────


def test_local_visual_builds_shapes_and_reveals():
    result = converse_service.local_visual("Cells", NOTES, "flow", 5)
    assert result["provider"] == "local"
    assert result["shapes"]
    assert result["steps"]
    reveals = [step["reveal"] for step in result["steps"]]
    assert reveals == sorted(reveals)
    assert reveals[-1] == len(result["shapes"])
    assert all(shape.get("label") for shape in result["shapes"] if shape["type"] == "rect")


def test_local_visual_styles():
    for style in ("flow", "timeline", "diagram"):
        result = converse_service.local_visual("Cells", NOTES, style, 4)
        assert result["style"] == style
        assert result["shapes"]
        assert all(0 <= shape.get("x", 0) <= result["width"] for shape in result["shapes"])


def test_parse_visual_validates_and_rejects_garbage():
    good = (
        '{"title":"T","width":800,"height":500,'
        '"shapes":[{"type":"rect","x":10,"y":10,"w":200,"h":60,"label":"A","tone":"gold"},'
        '{"type":"arrow","x1":0,"y1":0,"x2":5,"y2":5}],'
        '"steps":[{"caption":"S1","narration":"n","reveal":1},{"caption":"S2","narration":"n","reveal":2}]}'
    )
    parsed = converse_service.parse_visual(good, "T", NOTES, "flow", 5)
    assert parsed is not None
    assert parsed["width"] == 800
    assert parsed["shapes"][0]["label"] == "A"
    assert [step["reveal"] for step in parsed["steps"]] == [1, 2]
    assert converse_service.parse_visual("nope", "T", NOTES, "flow", 5) is None
    assert converse_service.parse_visual('{"shapes":[]}', "T", NOTES, "flow", 5) is None


def test_parse_visual_clamps_bad_shapes():
    raw = '{"shapes":[{"type":"rect","x":99999,"y":-50,"w":5,"h":5,"label":"x","tone":"nonsense"}],"steps":[]}'
    parsed = converse_service.parse_visual(raw, "T", NOTES, "flow", 5)
    assert parsed is not None
    shape = parsed["shapes"][0]
    assert shape["tone"] == "muted"
    assert shape["x"] <= parsed["width"]
    assert shape["y"] >= 0


def test_visual_endpoint_local_fallback(client):
    response = client.post("/api/v1/tools/visual", json={"topic": "Cells", "text": NOTES, "style": "flow"})
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert data["shapes"]
    assert "note" in data


def test_visual_endpoint_rejects_empty(client):
    assert client.post("/api/v1/tools/visual", json={"topic": "", "text": ""}).status_code == 400


def test_visual_endpoint_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        return (
            '{"title":"AI diagram","shapes":[{"type":"rect","x":10,"y":10,"w":100,"h":40,"label":"One","tone":"gold"}],'
            '"steps":[{"caption":"S","narration":"n","reveal":1}]}',
            "openrouter",
        )

    monkeypatch.setattr(converse_api, "generate", fake_generate)
    response = client.post("/api/v1/tools/visual", json={"topic": "Cells", "text": NOTES})
    assert response.status_code == 200
    assert response.json()["provider"] == "openrouter"
    assert response.json()["title"] == "AI diagram"


# ─────────────────────────── DEBATE ───────────────────────────


def test_local_debate_covers_rounds():
    result = converse_service.local_debate("Schools should ban phones", "", 4)
    assert result["provider"] == "local"
    assert len(result["rounds"]) == 4
    for row in result["rounds"]:
        assert row["for"]["argument"]
        assert row["against"]["argument"]
        assert row["for"]["rebuttal"]
    assert result["verdict"]["winner"] == "draw"


def test_parse_debate_normalizes_and_rejects_garbage():
    good = (
        '{"motion":"M","for_name":"A","against_name":"B",'
        '"rounds":[{"round":1,"for":{"argument":"fa","rebuttal":"fr"},"against":{"argument":"aa","rebuttal":"ar"}}],'
        '"verdict":{"winner":"for","reasoning":"r","key_points":["k"]}}'
    )
    parsed = converse_service.parse_debate(good, "M", "", 3)
    assert parsed is not None
    assert parsed["rounds"][0]["for"]["argument"] == "fa"
    assert parsed["verdict"]["winner"] == "for"
    assert converse_service.parse_debate("junk", "M", "", 3) is None
    assert converse_service.parse_debate('{"rounds":[{"for":{}}]}', "M", "", 3) is None


def test_debate_endpoint_local_fallback(client):
    response = client.post("/api/v1/tools/debate", json={"motion": "Homework should be banned", "rounds": 2})
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert len(data["rounds"]) == 2
    assert "note" in data


def test_debate_endpoint_rejects_empty(client):
    assert client.post("/api/v1/tools/debate", json={"motion": "", "text": ""}).status_code == 400


# ─────────────────────────── TIME TRAVELER ───────────────────────────


def test_local_interview_is_grounded():
    result = converse_service.local_interview("Marie Curie", "1867-1934", "radioactivity", "")
    assert result["figure"] == "Marie Curie"
    assert result["questions"]
    assert result["confidence"] == "uncertain"
    assert result["provider"] == "local"


def test_parse_interview_normalizes_and_rejects_garbage():
    good = '{"answer":"I sought the isolation of radium.","confidence":"documented","questions":["Why?"]}'
    parsed = converse_service.parse_interview(good, "Marie Curie", "", "radium", "q")
    assert parsed is not None
    assert parsed["confidence"] == "documented"
    assert parsed["questions"] == ["Why?"]
    assert converse_service.parse_interview("nope", "x", "", "", "q") is None
    assert converse_service.parse_interview('{"questions":["x"]}', "x", "", "", "q") is None


def test_interview_endpoint_returns_start_profile(client):
    response = client.post("/api/v1/tools/interview", json={"figure": "Marie Curie", "topic": "radioactivity"})
    assert response.status_code == 200
    data = response.json()
    assert data["figure"] == "Marie Curie"
    assert len(data["questions"]) >= 3


def test_interview_endpoint_local_fallback(client):
    response = client.post(
        "/api/v1/tools/interview",
        json={"figure": "Marie Curie", "question": "What did you discover?"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert data["answer"]
    assert "note" in data


def test_interview_endpoint_rejects_empty(client):
    assert client.post("/api/v1/tools/interview", json={"figure": ""}).status_code == 422


def test_interview_endpoint_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        return ('{"answer":"I worked with pitchblende.","confidence":"documented","questions":["Tell me more."]}', "openrouter")

    monkeypatch.setattr(converse_api, "generate", fake_generate)
    response = client.post("/api/v1/tools/interview", json={"figure": "Marie Curie", "question": "Your work?"})
    assert response.status_code == 200
    assert response.json()["provider"] == "openrouter"
    assert response.json()["answer"] == "I worked with pitchblende."
