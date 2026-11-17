"""Research & organisation tools: AuTron Real Sources, AuTron Filing Sorter."""

from __future__ import annotations

from app.api import research as research_api
from app.services import filing as filing_service
from app.services import sources as source_service

NOTES = """# Photosynthesis
- Light reactions split water and release oxygen
- The Calvin cycle fixes carbon dioxide into glucose
"""

CANDIDATES = [
    {
        "title": "Photosynthesis - Wikipedia",
        "url": "https://en.wikipedia.org/wiki/Photosynthesis",
        "snippet": "Photosynthesis converts light energy into chemical energy.",
        "kind": "web",
        "provider": "wikipedia",
    },
    {
        "title": "Photosynthesis - Wikipedia (duplicate)",
        "url": "https://en.wikipedia.org/wiki/Photosynthesis/",
        "snippet": "duplicate",
        "kind": "web",
        "provider": "wikipedia",
    },
    {
        "title": "Light reactions in plants",
        "url": "https://doi.org/10.1234/abcd",
        "snippet": "A study of the light reactions.",
        "kind": "academic",
        "provider": "openalex",
        "doi": "10.1234/abcd",
        "year": 2019,
        "authors": ["A Researcher"],
    },
]


async def _fake_search(query, kinds=source_service.KINDS, limit=6):
    return [dict(candidate) for candidate in CANDIDATES], []


async def _fake_fetch(candidates, limit=12, timeout=20, concurrency=4):
    out = []
    for candidate in candidates:
        retrieved = candidate.get("kind") == "web"
        out.append(
            {
                **candidate,
                "text": "Photosynthesis converts light energy into chemical energy stored in glucose." if retrieved else "",
                "retrieved": retrieved,
                "status": 200 if retrieved else 0,
                "reason": "" if retrieved else "PDF (metadata only).",
            }
        )
    return out


# ─────────────────────────── helpers ───────────────────────────


def test_normalize_url_and_domain():
    assert source_service.normalize_url("https://www.Example.com/Path/") == "https://www.example.com/Path"
    assert source_service.normalize_url("javascript:alert(1)") == ""
    assert source_service.domain_of("https://www.example.com/x") == "example.com"


def test_merge_candidates_dedupes_and_interleaves():
    merged = source_service.merge_candidates(CANDIDATES, 6)
    urls = [row["url"] for row in merged]
    assert len(urls) == 2
    assert len(set(urls)) == 2
    assert any(row["kind"] == "academic" for row in merged)


def test_readable_text_drops_scripts_and_styles():
    html = "<html><head><style>p{color:red}</style></head><body><script>alert(1)</script><p>Real content here</p></body></html>"
    text = source_service.readable_text(html)
    assert "Real content here" in text
    assert "alert" not in text
    assert "color:red" not in text


def test_readable_text_prefers_main_and_skips_chrome():
    paragraph = "Osmosis is the spontaneous net movement of solvent molecules through a selectively permeable membrane. "
    html = (
        "<html><body>"
        "<nav class='vector-menu'><ul><li class='interlanguage-link'>ChiShona</li></ul></nav>"
        "<p>DECOY lead paragraph that must never become the answer sentence here.</p>"
        "<main><h1 class='firstHeading'>Osmosis</h1>"
        "<div class='shortdescription'>Movement of molecules</div>"
        f"<p>{paragraph * 4}</p></main>"
        "<footer>FOOTER DECOY text</footer></body></html>"
    )
    text = source_service.readable_text(html)
    assert "ChiShona" not in text
    assert "DECOY lead paragraph" not in text
    assert "Movement of molecules" not in text
    assert "FOOTER DECOY" not in text
    assert "spontaneous net movement" in source_service._first_sentence(text)


def test_first_sentence_skips_short_chunks():
    text = "Osmosis. Osmosis is the spontaneous net movement of solvent molecules across a membrane."
    sentence = source_service._first_sentence(text)
    assert sentence.startswith("Osmosis is the spontaneous")


def test_build_sources_splits_retrieved_and_metadata():
    fetched = [
        {"title": "Docs", "url": "https://example.com/a", "kind": "web", "provider": "wikipedia", "text": "Body text", "retrieved": True},
        {"title": "Paper", "url": "https://doi.org/10.1/x", "kind": "academic", "provider": "openalex", "text": "", "retrieved": False, "reason": "PDF (metadata only).", "year": 2020},
    ]
    sources, dropped = source_service.build_sources(fetched, 12)
    assert [source["id"] for source in sources] == [1, 2]
    assert sources[0]["retrieved"] is True and sources[0]["domain"] == "example.com"
    assert sources[1]["retrieved"] is False and sources[1]["year"] == 2020
    assert len(dropped) == 1 and dropped[0]["reason"] == "PDF (metadata only)."


def test_local_answer_is_grounded():
    sources, _ = source_service.build_sources(
        [{"title": "Photosynthesis", "url": "https://en.wikipedia.org/wiki/Photosynthesis", "kind": "web", "text": "Plants convert light energy into chemical energy.", "retrieved": True}],
        12,
    )
    result = source_service.local_answer("How does photosynthesis work?", sources)
    assert "[1]" in result["answer"]
    assert result["citations"] == [1]
    assert result["provider"] == "local"
    assert "en.wikipedia.org" in result["answer"]


def test_local_answer_without_sources_invents_nothing():
    result = source_service.local_answer("Quantum gravity", [])
    assert "No sources could be read" in result["answer"]
    assert result["citations"] == []


def test_parse_answer_strips_fake_citations_and_urls():
    sources, _ = source_service.build_sources(
        [{"title": "Docs", "url": "https://en.wikipedia.org/wiki/A", "kind": "web", "text": "Body", "retrieved": True}],
        12,
    )
    raw = '{"answer":"Water moves across membranes [1], which is passive [7]. See https://evil.example.com now.","key_points":["Passive [1]"]}'
    parsed = source_service.parse_answer(raw, "q", sources)
    assert parsed is not None
    assert "[7]" not in parsed["answer"]
    assert "evil.example.com" not in parsed["answer"]
    assert parsed["citations"] == [1]
    assert parsed["stray_urls"] == ["https://evil.example.com"]


def test_parse_answer_keeps_real_urls():
    sources, _ = source_service.build_sources(
        [{"title": "Docs", "url": "https://en.wikipedia.org/wiki/A", "kind": "web", "text": "Body", "retrieved": True}],
        12,
    )
    parsed = source_service.parse_answer("Plain text answer that is long enough to be accepted. https://en.wikipedia.org/wiki/A", "q", sources)
    assert parsed is not None
    assert "https://en.wikipedia.org/wiki/A" in parsed["answer"]


def test_parse_answer_rejects_short_answers():
    sources, _ = source_service.build_sources(
        [{"title": "Docs", "url": "https://example.com", "kind": "web", "text": "Body", "retrieved": True}],
        12,
    )
    assert source_service.parse_answer("nope", "q", sources) is None


def test_sources_prompt_numbers_sources():
    sources, _ = source_service.build_sources(
        [{"title": "Docs", "url": "https://example.com/a", "kind": "web", "text": "Only cite me", "retrieved": True}],
        12,
    )
    prompt = source_service.sources_prompt("What?", sources)
    assert "[1] Docs" in prompt
    assert "Only cite me" in prompt
    assert "Never invent facts" in prompt


def test_depth_and_kind_constants():
    assert source_service.DEPTH_LIMITS["quick"] < source_service.DEPTH_LIMITS["deep"]
    assert set(source_service.KINDS) == {"web", "academic"}


# ─────────────────────────── sources endpoint ───────────────────────────


def test_sources_endpoint_local_fallback(client, monkeypatch):
    monkeypatch.setattr(research_api, "search_all", _fake_search)
    monkeypatch.setattr(research_api, "fetch_many", _fake_fetch)
    response = client.post("/api/v1/tools/sources", json={"query": "How does photosynthesis work?"})
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert len(data["sources"]) == 2
    assert data["sources"][0]["retrieved"] is True
    assert data["dropped"]
    assert data["citations"]
    assert "note" in data


def test_sources_endpoint_uses_ai_when_available(client, monkeypatch):
    monkeypatch.setattr(research_api, "search_all", _fake_search)
    monkeypatch.setattr(research_api, "fetch_many", _fake_fetch)

    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        return ('{"answer":"Light energy becomes chemical energy [1].","key_points":["Plants store energy [1]"]}', "openrouter")

    monkeypatch.setattr(research_api, "generate", fake_generate)
    response = client.post("/api/v1/tools/sources", json={"query": "photosynthesis", "depth": "quick"})
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "openrouter"
    assert data["answer"] == "Light energy becomes chemical energy [1]."
    assert data["citations"] == [1]
    assert data["depth"] == "quick"


def test_sources_endpoint_reports_no_results(client, monkeypatch):
    async def empty_search(query, kinds=source_service.KINDS, limit=6):
        return [], ["duckduckgo search could not be reached."]

    monkeypatch.setattr(research_api, "search_all", empty_search)
    monkeypatch.setattr(research_api, "fetch_many", _fake_fetch)
    response = client.post("/api/v1/tools/sources", json={"query": "averyobscurething"})
    assert response.status_code == 200
    data = response.json()
    assert data["sources"] == []
    assert any("No matching sources" in warning for warning in data["warnings"])
    assert "No sources could be read" in data["answer"]


def test_sources_endpoint_survives_search_failure(client, monkeypatch):
    async def broken_search(query, kinds=source_service.KINDS, limit=6):
        raise RuntimeError("boom")

    monkeypatch.setattr(research_api, "search_all", broken_search)
    monkeypatch.setattr(research_api, "fetch_many", _fake_fetch)
    response = client.post("/api/v1/tools/sources", json={"query": "anything"})
    assert response.status_code == 200
    assert any("could not be reached" in warning for warning in response.json()["warnings"])


def test_sources_endpoint_rejects_empty(client):
    assert client.post("/api/v1/tools/sources", json={"query": "", "text": ""}).status_code == 400


def test_sources_endpoint_accepts_pasted_text(client, monkeypatch):
    monkeypatch.setattr(research_api, "search_all", _fake_search)
    monkeypatch.setattr(research_api, "fetch_many", _fake_fetch)
    response = client.post("/api/v1/tools/sources", json={"query": "", "text": NOTES})
    assert response.status_code == 200
    assert response.json()["query"]


# ─────────────────────────── filing service ───────────────────────────


def test_classify_matches_subjects():
    assert filing_service.classify({"id": "1", "title": "Photosynthesis", "text": "Light reactions split water."})["folder"] == "Biology"
    assert filing_service.classify({"id": "2", "title": "Titration", "text": "Burette, indicator, concentration."})["folder"] == "Chemistry"
    assert filing_service.classify({"id": "3", "title": "World War One", "text": "Alliances and the assassination of Franz Ferdinand."})["folder"] == "History"


def test_classify_short_keyword_does_not_false_match():
    result = filing_service.classify({"id": "1", "title": "Photosynthesis", "text": "Plants make glucose."})
    assert result["folder"] != "Chemistry"


def test_classify_falls_back_to_general():
    result = filing_service.classify({"id": "1", "title": "My list", "text": "Milk, eggs, bread."})
    assert result["folder"] == "General"
    assert result["confidence"] == "low"


def test_local_filing_merges_and_bounds_tags():
    result = filing_service.local_filing(
        [{"id": "a", "title": "Cell biology", "text": "Cells contain mitochondria and nuclei.", "tags": ["Bio", "bio", "Cells"]}],
        "both",
    )
    row = result["assignments"][0]
    assert row["folder"] == "Biology"
    assert len(row["tags"]) <= 8
    assert len({tag.lower() for tag in row["tags"]}) == len(row["tags"])


def test_local_filing_respects_custom_folders():
    result = filing_service.local_filing(
        [{"id": "a", "title": "Reading log", "text": "Books I read.", "folder": "Reading"}],
        "folders",
        ["Reading"],
    )
    assert result["assignments"][0]["folder"] == "Reading"
    assert "Reading" in result["folders"]


def test_local_filing_sorts_by_folder_order():
    result = filing_service.local_filing(
        [
            {"id": "b", "title": "Titration", "text": "acid base burette"},
            {"id": "a", "title": "Photosynthesis", "text": "plant cell light"},
        ],
        "both",
    )
    folders = [row["folder"] for row in result["assignments"]]
    assert folders == sorted(folders, key=lambda name: list(filing_service.FOLDER_KEYWORDS).index(name))


def test_parse_filing_validates_and_backfills():
    items = [
        {"id": "n1", "kind": "note", "title": "Photosynthesis", "tags": ["plants"], "folder": ""},
        {"id": "n2", "kind": "note", "title": "Titration", "tags": [], "folder": "Old"},
    ]
    raw = '{"folders":["Biology"],"assignments":[{"id":"n1","folder":"Biology","tags":["light"],"reason":"plants","confidence":"high"},{"id":"ghost","folder":"X"}]}'
    parsed = filing_service.parse_filing(raw, items, "both")
    assert parsed is not None
    by_id = {row["id"]: row for row in parsed["assignments"]}
    assert by_id["n1"]["folder"] == "Biology"
    assert by_id["n1"]["tags"] == ["plants", "light"]
    assert by_id["n2"]["folder"] == "Old"
    assert "ghost" not in by_id
    assert set(by_id) == {"n1", "n2"}


def test_parse_filing_rejects_garbage():
    items = [{"id": "n1", "title": "x"}]
    assert filing_service.parse_filing("nope", items, "both") is None
    assert filing_service.parse_filing('{"folders":[]}', items, "both") is None


def test_filing_prompt_lists_items():
    prompt = filing_service.filing_prompt([{"id": "n1", "kind": "note", "title": "Cells", "text": "Mitochondria", "tags": ["bio"]}], "both", ["Reading"])
    assert 'id="n1"' in prompt
    assert "Mitochondria" in prompt
    assert "Reading" in prompt


# ─────────────────────────── filing endpoint ───────────────────────────


def test_filing_endpoint_local_fallback(client):
    response = client.post(
        "/api/v1/tools/filing",
        json={"items": [{"id": "n1", "kind": "note", "title": "Photosynthesis", "text": "Plant cells and light."}]},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert data["assignments"][0]["folder"] == "Biology"
    assert "note" in data


def test_filing_endpoint_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        assert 'id="n1"' in prompt
        return ('{"folders":["Biology"],"assignments":[{"id":"n1","folder":"Biology","tags":["cell"],"reason":"cells","confidence":"high"}]}', "openrouter")

    monkeypatch.setattr(research_api, "generate", fake_generate)
    response = client.post("/api/v1/tools/filing", json={"items": [{"id": "n1", "title": "Cells", "text": "Mitochondria"}]})
    assert response.status_code == 200
    assert response.json()["provider"] == "openrouter"
    assert response.json()["assignments"][0]["folder"] == "Biology"


def test_filing_endpoint_rejects_empty(client):
    assert client.post("/api/v1/tools/filing", json={"items": []}).status_code == 400
