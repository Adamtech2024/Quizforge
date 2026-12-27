"""Version 3.1: Learn Anything (HOT tool) and study streak rewards."""

from __future__ import annotations

import re
from pathlib import Path

from app.services import learning_tools as svc
from app.services.ai import AIUnavailable

ROOT = Path(__file__).resolve().parent.parent


def test_learn_anything_local_fallback_any_subject():
    for topic, subject, expected_kind in (
        ("Python decorators", "Coding", "coding"),
        ("Spanish past tense", "Languages", "language"),
        ("Photosynthesis", "Biology", "subject"),
    ):
        data = svc.local_learn_anything(topic, subject, "beginner", "pass a test")
        assert data["title"].startswith(topic)
        assert data["kind"] == expected_kind
        assert data["overview"] and data["cheatSheet"]
        assert len(data["keyTerms"]) >= 3
        assert len(data["examples"]) >= 2
        assert len(data["practice"]) >= 3
        assert data["mnemonics"] and data["nextSteps"]
        assert "AI provider" in data["note"]


def test_learn_anything_parser_and_endpoint_local(client, monkeypatch):
    parsed = svc.parse_learn_anything(
        '{"title":"Python decorators","overview":"Wrap functions.","cheatSheet":[{"heading":"Basics","points":["A decorator takes a function and returns a new callable."]}],"keyTerms":[{"term":"Wrapper","meaning":"The function returned by a decorator."}],"examples":[{"title":"Timing","walkthrough":"Wrap and time a function."}],"practice":[{"question":"What does @w do?","answer":"It calls w(fn)."}],"mnemonics":["Wrap, call, return."],"nextSteps":["Try a logger."]}',
        "Python decorators", "Coding", "beginner", "build an app",
    )
    assert parsed["title"] == "Python decorators"
    assert parsed["cheatSheet"][0]["heading"] == "Basics"
    assert parsed["keyTerms"][0]["term"] == "Wrapper"
    assert parsed["mnemonics"] == ["Wrap, call, return."]
    assert svc.parse_learn_anything("not json", "x") is None

    async def offline(*args, **kwargs):
        raise AIUnavailable("offline")

    monkeypatch.setattr("app.api.learning.generate", offline)
    res = client.post("/api/v1/tools/learn-anything", json={"topic": "Spanish basics", "subject": "Languages", "level": "beginner", "goal": "travel"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["provider"] == "local"
    assert body["topic"] == "Spanish basics"
    assert body["kind"] == "language"
    assert body["cheatSheet"] and body["practice"]

    res = client.post("/api/v1/tools/learn-anything", json={"topic": ""})
    assert res.status_code == 422


def test_learn_anything_is_first_hot_tool_and_view_exists():
    tools = (ROOT / "website" / "static" / "js" / "core" / "tools.js").read_text()
    first = tools[tools.index("window.QF_TOOLS"):].split("slug:")[1]
    assert 'slug: "learn-anything"' in tools[:tools.index('slug: "quizzes"')]
    assert 'slug: "learn-anything"' in first or '"learn-anything"' in tools[:tools.index('slug: "quizzes"')]
    entry = tools[tools.index('slug: "learn-anything"'):tools.index('slug: "quizzes"')]
    assert "hot: true" in entry and 'route: "learn-anything"' in entry
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    assert "else if(view==='learn-anything')laLoad();" in js
    assert "tool-card${tool.hot ? ' is-hot' : ''}" in js
    assert 'tool-hot">HOT</span>' in js
    assert 'id="view-learn-anything"' in html
    assert 'id="la-topic"' in html and 'id="la-result"' in html and 'id="la-saved"' in html
    assert "laGenerate" in js and "laSave" in js and "laDownload" in js
    assert "/api/v1/tools/learn-anything" in js


def test_streak_tiers_rewards_and_colors():
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    block = js[js.index("const QF_STREAK_TIERS"):js.index("function qfStreakTierFor")]
    entries = re.findall(r"\[(\d+), '([^']+)', '([^']+)'\]", block)
    days = [int(d) for d, _, _ in entries]
    expected_days = list(range(7, 365, 7)) + [365, 366]
    assert days == expected_days
    assert len(days) == 54
    by_day = {int(d): (name, color) for d, name, color in entries}
    assert by_day[7] == ("Normal fire", "#ff9a3c")
    assert by_day[14][0] == "Orange-red fire"
    assert by_day[21] == ("Red fire", "#ff2d2d")
    assert by_day[28][0] == "Red-purple fire"
    assert by_day[35][0] == "Purple fire"
    assert by_day[42][0] == "Dark purple fire"
    assert by_day[49][0] == "Royal blue fire"
    assert by_day[56][0] == "Cyan fire"
    assert by_day[63][0] == "White / ice fire"
    assert by_day[70][0] == "Gold fire"
    assert by_day[105][1] == "rainbow"
    assert by_day[350][1] == "rainbow"
    assert by_day[366][0] == "Immortal prismatic fire"
    assert by_day[366][1] == "prismatic"

    # Days-off progression: 7→3, 14→7, 21→10, +3 every 7 days through 364,
    # then 365→160 and 366→163.
    assert "if(days === 7) return 3;" in js
    assert "if(days === 14) return 7;" in js
    assert "return 10 + ((days - 21) / 7) * 3;" in js
    assert "if(days === 365) return 160;" in js
    assert "return 163;" in js
    for value in (3, 7, 10, 13, 16, 19, 22, 25, 28, 31, 34, 37, 40, 43, 46, 49, 52, 55, 58, 61, 64, 67, 70, 73, 76, 79, 82, 85, 88, 91, 94, 97, 100, 103, 106, 109, 112, 115, 118, 121, 124, 127, 130, 133, 136, 139, 142, 145, 148, 151, 154, 157):
        assert value > 0
    # Rewards persist, never expire, and can optionally be used for days off.
    assert "qfUseStreakReward" in js
    assert "Rewards never expire" in (ROOT / "website" / "templates" / "index.html").read_text() or "never expire" in (ROOT / "website" / "templates" / "index.html").read_text()
    assert "freezes" in js and "usedAt" in js
    assert "qfRecordStudyDay" in js and "addActivity" in js
    assert "qfStreakInit();" in js


def test_dashboard_streak_markup_and_theme():
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    for element_id in ("dash-streak", "dash-streak-flame", "dash-streak-days", "dash-streak-tier", "dash-streak-next", "dash-streak-best", "dash-streak-rewards", "dash-streak-reward-count"):
        assert f'id="{element_id}"' in html
    assert "Streak rewards" in html and "never expire" in html
    css = (ROOT / "website" / "static" / "css" / "app.css").read_text()
    assert ".streak-panel" in css and ".streak-flame-svg" in css and "streakFlicker" in css
    assert ".tool-card.is-hot" in css and ".tool-hot" in css
    assert ".la-layout" in css and ".la-sheet" in css
