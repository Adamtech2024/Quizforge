"""Research and organisation endpoints: AuTron Real Sources, AuTron Filing Sorter."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from app.api import ai as ai_api
from app.schemas import FilingIn, SourcesIn
from app.services import filing as filing_service
from app.services import sources as source_service
from app.services import tools as tool_service
from app.services.ai import AIUnavailable, generate
from app.services.sources import fetch_many, search_all

log = logging.getLogger("quizforge.research")
router = APIRouter(prefix="/api/v1", tags=["research"])

MAX_SOURCE_TOKENS = 2048


# ─────────────────────────── AuTron Real Sources ───────────────────────────


@router.post("/tools/sources")
async def real_sources(request: Request, data: SourcesIn):
    """Answer a question from real, fetched pages. Citations are verified."""
    ai_api._check_rate(request, "sources", limit=20)
    query = source_service.clean_text(data.query)[:300]
    text = tool_service.clean_text(data.text)
    if not query and len(text) < 30:
        raise HTTPException(status_code=400, detail="Ask a question or paste some material first.")
    resolved = query or text[:200]

    kinds = tuple(kind for kind in data.kinds if kind in source_service.KINDS) or source_service.KINDS
    depth = data.depth if data.depth in source_service.DEPTH_LIMITS else "standard"
    limit = source_service.DEPTH_LIMITS[depth]

    warnings: list[str] = []
    try:
        candidates, search_warnings = await search_all(resolved, kinds=kinds, limit=max(limit, 6))
        warnings.extend(search_warnings)
    except Exception:
        log.exception("Real Sources search failed")
        candidates = []
        warnings.append("The search providers could not be reached.")

    merged = source_service.merge_candidates(candidates, limit * 2)
    if not merged:
        warnings.append("No matching sources were found. Try a more specific query.")
    try:
        fetched = await fetch_many(merged, limit=source_service.MAX_SOURCES)
    except Exception:
        log.exception("Real Sources fetch failed")
        fetched = [{**candidate, "text": "", "retrieved": False, "reason": "Could not be read."} for candidate in merged]

    source_list, dropped = source_service.build_sources(fetched, limit=source_service.MAX_SOURCES)

    answer = None
    if source_list:
        try:
            raw, provider = await generate(
                source_service.sources_prompt(resolved, source_list),
                [],
                system=(
                    "You are a careful research assistant. Ground every claim in the numbered "
                    "sources and cite them inline. Never invent facts or sources. Return JSON only."
                ),
                temperature=0.3,
                max_tokens=MAX_SOURCE_TOKENS,
            )
            parsed = source_service.parse_answer(raw, resolved, source_list)
            if parsed:
                parsed["provider"] = provider
                answer = parsed
        except AIUnavailable as exc:
            log.info("Real Sources falling back to local digest: %s", exc)
        except Exception:
            log.exception("Real Sources generation failed; using local digest")

    if answer is None:
        answer = source_service.local_answer(resolved, source_list)
        if source_list:
            answer["note"] = "AI was unavailable, so this is a grounded digest of the sources above."

    answer.update(
        {
            "query": resolved,
            "depth": depth,
            "kinds": list(kinds),
            "sources": source_list,
            "dropped": dropped,
            "warnings": warnings,
        }
    )
    return answer


# ─────────────────────────── AuTron Filing Sorter ───────────────────────────


@router.post("/tools/filing")
async def filing_sorter(request: Request, data: FilingIn):
    """Suggest folders and tags for a batch of notes and quizzes."""
    ai_api._check_rate(request, "filing", limit=40)
    items = [
        {
            "id": item.id,
            "kind": item.kind,
            "title": item.title,
            "text": item.text,
            "tags": list(item.tags),
            "folder": item.folder,
        }
        for item in data.items
    ]
    if not items:
        raise HTTPException(status_code=400, detail="Add some notes or quizzes to sort first.")
    mode = data.mode if data.mode in {"folders", "tags", "both"} else "both"

    fallback = filing_service.local_filing(items, mode, data.folders)
    try:
        raw, provider = await generate(
            filing_service.filing_prompt(items, mode, data.folders),
            [],
            system="You are a meticulous librarian who sorts study material into tidy folders. Return JSON only.",
            temperature=0.3,
            max_tokens=4096,
        )
        parsed = filing_service.parse_filing(raw, items, mode)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Filing Sorter falling back to local classifier: %s", exc)
    except Exception:
        log.exception("Filing Sorter failed; using local classifier")

    fallback["note"] = "AI was unavailable, so folders came from the built-in subject classifier."
    return fallback
