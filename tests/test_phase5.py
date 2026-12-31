"""Phase 5: onboarding, footer/legal pages, exam catalogue, past papers,
whiteboard AI, and UI localisation."""

from __future__ import annotations

from pathlib import Path

from app.services import converse, exam_catalog
from app.services.ai import AIUnavailable

ROOT = Path(__file__).resolve().parent.parent


def test_exam_catalogue_is_broad_and_filterable():
    boards = exam_catalog.EXAM_BOARDS
    assert len(boards) >= 60
    regions = exam_catalog.regions()
    for region in ("Ireland", "UK", "US", "Canada", "Australia", "India", "Europe", "Asia", "Africa", "Middle East", "International"):
        assert region in regions
    ids = [board["id"] for board in boards]
    assert len(ids) == len(set(ids))
    for board_id in ("leaving-cert", "junior-cert", "gcse", "a-level", "ib", "sat", "jee", "hsc", "gaokao", "waec", "abitur", "bac"):
        assert board_id in ids
    assert len(exam_catalog.all_past_papers()) >= 2000
    assert exam_catalog.list_boards(q="sat")
    assert all(b["region"] == "Asia" for b in exam_catalog.list_boards(region="Asia"))


def test_public_exam_and_past_paper_endpoints(client):
    res = client.get("/api/v1/public/exams")
    assert res.status_code == 200
    data = res.json()
    assert data["count"] == len(data["boards"]) >= 60
    assert "Ireland" in data["regions"]

    res = client.get("/api/v1/public/past-papers", params={"board": "leaving-cert", "subject": "Mathematics", "year": "2023"})
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1
    paper = body["papers"][0]
    assert paper["boardId"] == "leaving-cert"
    assert paper["subject"] == "Mathematics"
    assert paper["year"] == 2023
    assert paper["url"].startswith("https://www.examinations.ie/")
    assert {"boards", "subjects", "years", "regions"} <= set(body["facets"])

    res = client.get("/api/v1/public/past-papers", params={"region": "Asia", "limit": 5})
    assert res.status_code == 200
    page = res.json()
    assert len(page["papers"]) == 5 and page["hasMore"] is True
    assert page["total"] > 5
    assert all(p["region"] == "Asia" for p in page["papers"])


def test_whiteboard_sanitizer_and_local_maths():
    actions = converse.sanitize_whiteboard_actions(
        [
            {"type": "text", "x": 100, "y": 100, "text": "Hello", "color": "gold", "size": 9},
            {"type": "line", "x1": -5, "y1": 0, "x2": 99999, "y2": 400, "color": "red"},
            {"type": "pen", "points": [{"x": 10, "y": 10}, {"x": 20, "y": 20}], "color": "#123456"},
            {"type": "pen", "points": [{"x": 10, "y": 10}]},
            {"type": "text", "text": ""},
            {"type": "unknown"},
            "garbage",
        ]
    )
    assert [a["type"] for a in actions] == ["text", "line", "pen"]
    assert actions[1]["x1"] == 0 and actions[1]["x2"] == 2000
    assert actions[2]["points"] == [{"x": 10.0, "y": 10.0}, {"x": 20.0, "y": 20.0}]

    result = converse.local_whiteboard("Solve 3x + 5 = 20")
    assert result["provider"] == "local"
    assert "x = 5" in result["reply"]
    types = [a["type"] for a in result["actions"]]
    assert "arrow" in types and "rect" in types
    texts = " ".join(a.get("text", "") for a in result["actions"])
    assert "x = 5" in texts
    assert "Check:" in texts

    geometry = converse.local_whiteboard("Draw a right triangle and explain Pythagoras")
    assert "a² + b² = c²" in geometry["reply"]
    texts = " ".join(a.get("text", "") for a in geometry["actions"])
    assert "hypotenuse" in texts.lower()

    parsed = converse.parse_whiteboard('{"reply":"Done","actions":[{"type":"text","x":10,"y":20,"text":"Hi"}]}')
    assert parsed == {"reply": "Done", "actions": [{"type": "text", "x": 10.0, "y": 30.0, "text": "Hi", "color": "#f0ecde", "size": 7.0}]}
    assert converse.parse_whiteboard("not json") is None


def test_whiteboard_endpoint_falls_back_when_ai_unavailable(client, monkeypatch):
    async def boom(*args, **kwargs):
        raise AIUnavailable("no provider")

    monkeypatch.setattr("app.api.converse.generate", boom)
    res = client.post("/api/v1/tools/whiteboard-ai", json={"prompt": "Solve 2x - 4 = 10", "subject": "Algebra"})
    assert res.status_code == 200
    body = res.json()
    assert body["provider"] == "local"
    assert "x = 7" in body["reply"]
    assert len(body["actions"]) >= 5
    assert body.get("note")

    res = client.post("/api/v1/tools/whiteboard-ai", json={"prompt": "   "})
    assert res.status_code == 400

    res = client.post("/api/v1/tools/whiteboard-ai", json={})
    assert res.status_code == 422


def test_footer_information_pages_and_tutorial_markup():
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    for heading in ("Resources", "Legal", "Company"):
        assert f"<h4>{heading}</h4>" in html
    for label, view in (
        ("Help Center", "help"),
        ("Blogs", "blogs"),
        ("Tutorials", "tutorials"),
        ("Terms of Service", "terms"),
        ("Privacy Policy", "privacy"),
        ("Cookies Policy", "cookies"),
        ("About", "about"),
        ("Contact", "contact"),
    ):
        assert f"nav('{view}')\">{label}</button>" in html
        assert f'id="view-{view}"' in html
    assert 'id="modal-tutorial"' in html
    assert 'id="tut-body"' in html
    # Tutorial replay is the first Settings option.
    start = html.index('id="view-settings"')
    settings = html[start:start + 2600]
    assert settings.index("Getting started") < settings.index("Onboarding tutorial") < settings.index("> Profile<")
    # Language selection lives in Appearance.
    assert 'id="settings-lang-select"' in html
    assert '/static/js/i18n.js' in html
    # No provider disclosure on the Study launcher.
    assert "ai-engine-bar" not in html
    assert "From server config" not in html
    # Past papers browser + whiteboard AI panel.
    assert 'id="view-past-papers"' in html
    assert 'id="ppb-grid"' in html
    assert 'id="wb-ai-input"' in html
    assert 'id="wb-ai-log"' in html


def test_i18n_catalogue_covers_requested_languages():
    js = (ROOT / "website" / "static" / "js" / "i18n.js").read_text()
    for code in ('"es"', '"fr"', '"it"', '"de"', '"ga"', '"ps"', '"hi"', '"ur"', '"zh"', '"ar"', '"pt"', '"ja"', '"ru"', '"id"', '"ms"'):
        assert code in js
    assert "qfSetLanguage" in js and "qfCurrentLanguage" in js
    assert "prefers-reduced-motion" not in js  # motion handled in CSS


def test_phase5_frontend_cache_bump_and_scripts():
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    assert '/static/css/app.css?v=31' in html
    assert '/static/js/app.js?v=35' in html
    assert '/static/js/i18n.js?v=3' in html


def test_custom_dropdowns_are_portalled_and_viewport_safe():
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    css = (ROOT / "website" / "static" / "css" / "app.css").read_text()
    assert "document.body||document.documentElement).appendChild(menu)" in js
    assert "positionMenu(wrap)" in js and "qf-dd-menu:not([hidden])" in js
    assert ".qf-dd-menu{position:fixed" in css
    assert ".qf-dd-menu[hidden]{display:none !important}" in css
    assert "html[dir=rtl] .qf-dd-menu{left:auto" not in css
    assert "window.qfCloseDropdowns" in js
    assert "openMenu(wrap)" in js and "closeMenu(wrap,true)" in js


def test_pocket_tts_only_voice_and_ui_icon_fixes():
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    css = (ROOT / "website" / "static" / "css" / "app.css").read_text()
    tts = (ROOT / "app" / "api" / "tts.py").read_text()

    # No browser speech synthesis path remains in the frontend.
    assert "SpeechSynthesisUtterance" not in js
    assert "speechSynthesis.speak" not in js
    assert ".cancel()" not in js or "speechSynthesis.cancel" not in js
    assert "Browser default" not in js and "Browser default" not in html
    assert "browser voices only" not in (ROOT / "run.sh").read_text()
    assert "no browser" in (ROOT / "VOICE.md").read_text().lower()
    assert "Pocket TTS is the only voice engine" in html
    assert "Pocket TTS is the only voice engine" in tts
    assert "qfSpeakText" in js and "/api/v1/tts/speak" in js

    # Tutorial / modal close button now draws a visible X, plus back icons.
    assert ".modal-close::before" in css and ".modal-close::after" in css
    assert ".btn-back::before" in css

    # Flashcard faces share one grid cell so tall backs no longer overlap ratings.
    assert ".fc-front,.fc-back{position:relative" in css
    assert "grid-area:1/1" in css
    assert ".fc-front,.fc-back{position:absolute" not in css
    assert 'onclick="exitFlashcards()" aria-label="Back"' in html
    assert 'id="count-custom-btn" onclick="setCustomCount()">Custom</button>' in html


def test_no_browser_tts_and_network_first_sw():
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    sw = (ROOT / "website" / "static" / "sw.js").read_text()
    assert "new SpeechSynthesisUtterance" not in js
    assert "speechSynthesis.speak" not in js
    assert "qfSpeakDescription" not in js
    # The only Audio construction is Pocket TTS playback.
    assert js.count("new Audio(") == 1
    assert "quizforge-pwa-v3.2.0" in sw
    assert "Network-first" in sw


def test_i18n_dictionary_covers_all_languages_and_ui_strings():
    import json as _json
    from pathlib import Path as _Path

    root = _Path(__file__).resolve().parent.parent
    data_js = (root / "website" / "static" / "js" / "i18n-data.js").read_text(encoding="utf-8")
    payload = _json.loads(data_js[len("window.QF_I18N = "):].rstrip(";\n"))
    keys = payload["keys"]
    data = payload["data"]
    assert len(keys) > 2000
    expected_langs = {"es", "fr", "it", "de", "ga", "pt", "nl", "pl", "ru", "uk", "ar", "ur", "ps", "fa", "hi", "bn", "zh", "ja", "ko", "id", "ms", "tr", "vi"}
    assert expected_langs <= set(data)
    for lang in expected_langs:
        assert len(data[lang]) == len(keys), lang
    idx = {k: i for i, k in enumerate(keys)}
    for key in ("Settings", "Dark Mode", "Learn Anything", "Whiteboard", "Resources", "Privacy Policy", "Help Center"):
        assert key in idx, key
        for lang in ("es", "fr", "de", "ar", "zh", "ja"):
            assert data[lang][idx[key]], (lang, key)
    html = (root / "website" / "templates" / "index.html").read_text(encoding="utf-8")
    assert '/static/js/i18n-data.js?v=1' in html
    assert '/static/js/i18n.js?v=3' in html
    engine = (root / "website" / "static" / "js" / "i18n.js").read_text(encoding="utf-8")
    assert "'alt'" in engine and "option" not in engine.split("SKIP_TAGS = new Set(")[1].split(")")[0]
    assert ".modal-ov" in engine and "#toasts" in engine and ".qf-dd-menu" in engine
    assert "translateDocumentMeta" in engine
    # Technical/maths tokens are not machine-translated.
    assert "sin" not in idx and "cos" not in idx and "PNG" not in idx
