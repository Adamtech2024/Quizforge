"""Regression tests for v3.1.3: working exam entry points and full cloud sync."""

from __future__ import annotations

from pathlib import Path

from app.services import exam_catalog

ROOT = Path(__file__).resolve().parent.parent


def test_exam_deep_link_shows_picker_instead_of_redirecting_to_explore():
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    assert 'id="exam-empty-screen"' in html
    assert "Open a quiz to sit an exam" in html
    assert "function examShowPicker()" in js
    assert "function examPickQuiz(id)" in js
    # No silent bounce from the exam view to Explore when no draft exists.
    assert 'toast("Open a quiz to sit an exam", "warn"); nav("explore")' not in js
    assert "if(!last){ examShowPicker(); return; }" in js


def test_exam_gallery_uses_in_app_past_papers_and_pending_board_filter():
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    assert "function egOpenPastPapers(boardId)" in js
    assert "egOpenPastPapers(" in js
    assert "ppbState.pendingBoard" in js
    assert 'href="\' + esc(b.pastPapersUrl)' not in js


def test_exam_board_urls_repaired_to_official_pages():
    by_id = {board["id"]: board for board in exam_catalog.EXAM_BOARDS}
    assert by_id["ege"]["pastPapersUrl"].startswith("https://fipi.ru/")
    assert by_id["utbk"]["pastPapersUrl"] == "https://snpmb.id/utbk-snbt"
    assert by_id["qudrat"]["pastPapersUrl"] == "https://qiyas.sa/"
    assert by_id["exames-nacionais"]["pastPapersUrl"].startswith("https://iave.pt/provas-e-exames/")
    assert by_id["spm"]["pastPapersUrl"] == "https://www.moe.gov.my/"
    assert by_id["gsat"]["pastPapersUrl"].startswith("https://www.ceec.edu.tw/")
    assert by_id["igcse"]["pastPapersUrl"].endswith("/cambridge-igcse/")
    for board in exam_catalog.EXAM_BOARDS:
        assert board["pastPapersUrl"].startswith("https://")
        assert "ege.edu.ru" not in board["pastPapersUrl"]
        assert "snpmb.bppp.kemdikbud.go.id" not in board["pastPapersUrl"]


def test_cloud_sync_covers_streak_and_all_local_state():
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    assert "qfIsSyncKey" in js and "qf3_streak" in js
    assert "qfInitKvMeta" in js and "qfNoteKeyChange" in js
    assert "Storage.prototype" in js and "proto.setItem" in js
    assert "'qf3_token'" in js and "'qf_offline_queue'" in js
    assert "qfMergeStreakRaw" in js
    # Boot/session restore must send auth so private storage (kv) is returned.
    assert "fetch('/api/v1/users/'+encodeURIComponent(currentUser.username),{headers:authHeaders()})" in js
    # Sync sends progress, likes and the generic kv map.
    assert "activity,progress,likes,kv" in js
    template = (ROOT / "website" / "templates" / "index.html").read_text()
    assert '/static/js/app.js?v=35' in template
    assert '/static/css/app.css?v=30' in template
