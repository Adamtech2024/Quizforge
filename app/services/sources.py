"""AuTron Real Sources.

Search keyless, reputable providers, read the pages we actually found, and only
ever cite those. Any citation or URL the model invents is stripped before it
reaches the client, so an answer can never point at a source that does not
exist. Everything degrades gracefully with no AI provider configured.
"""

from __future__ import annotations

import asyncio
import json
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote, urlparse, urlunparse

import httpx

from app.config import settings
from app.security import fetch_guarded, validate_external_url_async
from app.services.tools import clean_text

USER_AGENT = "Mozilla/5.0 (compatible; QuizForge/2.0; +https://quizforge.tunnelmy.app)"
DEPTH_LIMITS = {"quick": 4, "standard": 6, "deep": 9}
KINDS = ("web", "academic")
MAX_SOURCES = 12
MAX_SNIPPET = 1400
MAX_EXCERPT = 2600
MAX_PAGE_CHARS = 40_000
MAX_PAGE_BYTES = 2_000_000


class SourceUnavailable(RuntimeError):
    """Raised when no provider could be reached at all."""


# ─────────────────────────── URLs ───────────────────────────


def domain_of(url: str) -> str:
    try:
        host = (urlparse(str(url)).hostname or "").lower()
    except Exception:
        return ""
    return host[4:] if host.startswith("www.") else host


def normalize_url(url: str) -> str:
    try:
        parsed = urlparse(str(url).strip())
    except Exception:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    host = parsed.hostname.lower()
    path = re.sub(r"/+$", "", parsed.path or "/")
    return urlunparse((parsed.scheme, host, path, "", parsed.query, ""))


def _clean_inline(raw: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(raw or ""))).strip()


class _Readable(HTMLParser):
    """Pull readable text out of a page, skipping scripts, styles, and chrome."""

    _SKIP = {"script", "style", "noscript", "template", "svg", "head", "nav", "footer", "form", "figure", "figcaption", "aside", "table"}
    _BREAK = {"p", "br", "li", "h1", "h2", "h3", "h4", "div", "tr"}
    _VOID = {"br", "img", "hr", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
    _CHROME_TAGS = {"div", "section", "aside", "nav", "ul", "ol", "table", "span", "li"}
    _CHROME = re.compile(
        r"(interlanguage|mw-portlet|mw-jump|jump-to-nav|sitesub|catlinks|editsection|"
        r"printfooter|navigation|sidebar|breadcrumb|toc\b|reflist|navbox|infobox|hatnote|ambox|"
        r"metadata|mw-empty-elt|cookie|banner|vector-toc|vector-dropdown|vector-menu|"
        r"vector-page-titlebar|vector-appearance|vector-pinnable|vector-tabs|language-list|"
        r"other-languages|shortdescription)",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._stack: list[bool] = []
        self._skip = 0
        self.parts: list[str] = []

    def _is_chrome(self, tag: str, attrs) -> bool:  # noqa: ANN001
        if tag not in self._CHROME_TAGS:
            return False
        for key, value in attrs or []:
            if key in {"class", "id"} and value and self._CHROME.search(str(value)):
                return True
        return False

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in self._VOID:
            if not self._skip and tag in self._BREAK:
                self.parts.append("\n")
            return
        skip_here = tag in self._SKIP or self._is_chrome(tag, attrs)
        self._stack.append(skip_here)
        if skip_here:
            self._skip += 1
        elif tag in self._BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:  # noqa: ANN001
        if tag in self._VOID:
            return
        if self._stack:
            was_skipping = self._stack.pop()
            if was_skipping and self._skip:
                self._skip -= 1

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        value = data.strip()
        if value:
            self.parts.append(value + " ")

    def text(self) -> str:
        joined = "".join(self.parts)
        joined = re.sub(r"[ \t]+", " ", joined)
        joined = re.sub(r"\n\s*\n\s*\n+", "\n\n", joined)
        return joined.strip()


def _main_slice(raw: str) -> str:
    """Prefer the page's article/main region so chrome never becomes the lead."""
    text = str(raw or "")
    best = ""
    for tag in ("article", "main"):
        for match in re.finditer(rf"<{tag}\b[^>]*>(.*?)</{tag}>", text, re.IGNORECASE | re.DOTALL):
            if len(match.group(1)) > len(best):
                best = match.group(1)
    return best if len(best) > 400 else text


def readable_text(raw: str, limit: int = MAX_PAGE_CHARS) -> str:
    parser = _Readable()
    try:
        parser.feed(_main_slice(raw)[: limit * 4])
    except Exception:
        return ""
    return parser.text()[:limit]


def _abstract_from_index(index: Any) -> str:
    if not isinstance(index, dict):
        return ""
    slots: list[tuple[int, str]] = []
    for word, positions in index.items():
        if isinstance(positions, list):
            for position in positions:
                try:
                    slots.append((int(position), str(word)))
                except (TypeError, ValueError):
                    continue
    slots.sort()
    return " ".join(word for _, word in slots)


# ─────────────────────────── providers ───────────────────────────


def _candidate(title: str, url: str, snippet: str, kind: str, provider: str, **extra: Any) -> dict[str, Any]:
    return {
        "title": _clean_inline(title)[:220],
        "url": str(url or "").strip(),
        "snippet": _clean_inline(snippet)[:MAX_SNIPPET],
        "kind": kind,
        "provider": provider,
        **extra,
    }


async def search_wikipedia(client: httpx.AsyncClient, query: str, limit: int) -> list[dict[str, Any]]:
    response = await client.get(
        "https://en.wikipedia.org/w/api.php",
        params={
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": max(1, min(limit, 10)),
            "srprop": "snippet",
            "format": "json",
        },
    )
    response.raise_for_status()
    rows = ((response.json().get("query") or {}).get("search")) or []
    out: list[dict[str, Any]] = []
    for row in rows[:limit]:
        title = _clean_inline(row.get("title"))
        if not title:
            continue
        out.append(
            _candidate(
                title,
                "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_")),
                row.get("snippet") or "",
                "web",
                "wikipedia",
            )
        )
    return out


async def search_duckduckgo(client: httpx.AsyncClient, query: str, limit: int) -> list[dict[str, Any]]:
    response = await client.get(
        "https://api.duckduckgo.com/",
        params={"q": query, "format": "json", "no_html": "1", "skip_disambig": "1"},
    )
    response.raise_for_status()
    data = response.json()
    out: list[dict[str, Any]] = []
    if data.get("AbstractURL") and data.get("AbstractText"):
        out.append(
            _candidate(data.get("Heading") or data["AbstractURL"], data["AbstractURL"], data["AbstractText"], "web", "duckduckgo")
        )

    def walk(topics: Any) -> None:
        for topic in topics or []:
            if len(out) >= limit:
                return
            if not isinstance(topic, dict):
                continue
            if topic.get("FirstURL") and topic.get("Text"):
                heading = str(topic["Text"]).split(" - ")[0]
                out.append(_candidate(heading, topic["FirstURL"], topic.get("Text") or "", "web", "duckduckgo"))
            elif topic.get("Topics"):
                walk(topic.get("Topics"))

    walk(data.get("RelatedTopics"))
    return out[:limit]


async def search_openalex(client: httpx.AsyncClient, query: str, limit: int) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"search": query, "per-page": max(1, min(limit, 10))}
    if settings.sources_contact_email:
        params["mailto"] = settings.sources_contact_email
    response = await client.get("https://api.openalex.org/works", params=params)
    response.raise_for_status()
    out: list[dict[str, Any]] = []
    for work in (response.json().get("results") or [])[:limit]:
        title = _clean_inline(work.get("title") or work.get("display_name") or "")
        if not title:
            continue
        location = work.get("primary_location") or {}
        doi = str(work.get("doi") or "").replace("https://doi.org/", "")
        url = location.get("landing_page_url") or (f"https://doi.org/{doi}" if doi else work.get("id") or "")
        authors = [
            (auth.get("author") or {}).get("display_name")
            for auth in (work.get("authorships") or [])[:6]
        ]
        out.append(
            _candidate(
                title,
                url,
                _abstract_from_index(work.get("abstract_inverted_index")) or "Abstract not available.",
                "academic",
                "openalex",
                year=work.get("publication_year"),
                authors=[name for name in authors if name],
                doi=doi,
            )
        )
    return out


async def search_searxng(client: httpx.AsyncClient, query: str, limit: int) -> list[dict[str, Any]]:
    response = await client.get(
        f"{settings.searxng_url}/search",
        params={"q": query, "format": "json", "safesearch": 1},
    )
    response.raise_for_status()
    out: list[dict[str, Any]] = []
    for row in (response.json().get("results") or [])[:limit]:
        if row.get("url") and row.get("title"):
            out.append(_candidate(row["title"], row["url"], row.get("content") or "", "web", "searxng"))
    return out


async def search_tavily(client: httpx.AsyncClient, query: str, limit: int) -> list[dict[str, Any]]:
    response = await client.post(
        "https://api.tavily.com/search",
        json={"api_key": settings.tavily_api_key, "query": query, "max_results": max(1, min(limit, 10))},
    )
    response.raise_for_status()
    out: list[dict[str, Any]] = []
    for row in (response.json().get("results") or [])[:limit]:
        if row.get("url") and row.get("title"):
            out.append(_candidate(row["title"], row["url"], row.get("content") or "", "web", "tavily"))
    return out


def providers_for(kinds: tuple[str, ...]) -> list[tuple[str, Any]]:
    providers: list[tuple[str, Any]] = []
    if "web" in kinds:
        if settings.tavily_api_key:
            providers.append(("tavily", search_tavily))
        if settings.searxng_url:
            providers.append(("searxng", search_searxng))
        providers.append(("wikipedia", search_wikipedia))
        providers.append(("duckduckgo", search_duckduckgo))
    if "academic" in kinds:
        providers.append(("openalex", search_openalex))
    return providers


async def search_all(
    query: str,
    kinds: tuple[str, ...] = KINDS,
    limit: int = 6,
    timeout: float = 20.0,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Search every available provider in parallel and return raw candidates."""
    query = clean_text(query)[:300]
    providers = providers_for(kinds)
    if not providers or not query:
        return [], ["No search provider was available for that query."]
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
    ) as client:
        results = await asyncio.gather(
            *(fn(client, query, limit) for _, fn in providers),
            return_exceptions=True,
        )
    candidates: list[dict[str, Any]] = []
    warnings: list[str] = []
    for (name, _), result in zip(providers, results):
        if isinstance(result, BaseException):
            warnings.append(f"{name} search could not be reached.")
            continue
        candidates.extend(result or [])
    return candidates, warnings


def merge_candidates(candidates: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Deduplicate by DOI/URL and interleave web then academic results."""
    web: list[dict[str, Any]] = []
    academic: list[dict[str, Any]] = []
    seen: set[str] = set()
    for candidate in candidates or []:
        url = normalize_url(candidate.get("url") or "")
        if not url:
            continue
        key = str(candidate.get("doi") or "").lower() or url
        if key in seen:
            continue
        seen.add(key)
        candidate = {**candidate, "url": url}
        (academic if candidate.get("kind") == "academic" else web).append(candidate)

    merged: list[dict[str, Any]] = []
    while len(merged) < limit and (web or academic):
        for _ in range(2):
            if web and len(merged) < limit:
                merged.append(web.pop(0))
        if academic and len(merged) < limit:
            merged.append(academic.pop(0))
    return merged


async def fetch_many(
    candidates: list[dict[str, Any]],
    limit: int = MAX_SOURCES,
    timeout: float = 20.0,
    concurrency: int = 4,
) -> list[dict[str, Any]]:
    """Read each candidate page, staying inside the SSRF guard."""
    semaphore = asyncio.Semaphore(max(1, concurrency))
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
    ) as client:

        async def one(candidate: dict[str, Any]) -> dict[str, Any]:
            async with semaphore:
                result = await _fetch_page(client, candidate)
            return {**candidate, **result}

        return list(await asyncio.gather(*(one(c) for c in (candidates or [])[:limit])))


async def _fetch_page(client: httpx.AsyncClient, candidate: dict[str, Any]) -> dict[str, Any]:
    url = str(candidate.get("url") or "")
    if not await validate_external_url_async(url):
        return {"text": "", "retrieved": False, "status": 0, "reason": "Blocked for security."}
    try:
        final_url, status_code, body, headers = await fetch_guarded(
            client, url, max_bytes=MAX_PAGE_BYTES
        )
    except ValueError as exc:
        reason = "Blocked for security." if "prohibited" in str(exc).lower() or "redirect" in str(exc).lower() else str(exc)
        return {"text": "", "retrieved": False, "status": 0, "reason": reason}
    except Exception:
        return {"text": "", "retrieved": False, "status": 0, "reason": "Could not be reached."}
    if status_code != 200:
        return {"text": "", "retrieved": False, "status": status_code, "reason": f"Returned HTTP {status_code}."}
    content_type = headers.get("content-type", "").lower()
    if "pdf" in content_type or url.lower().endswith(".pdf"):
        return {"text": "", "retrieved": False, "status": 200, "reason": "PDF (metadata only)."}
    text = readable_text(body.decode("utf-8", errors="replace"))
    if len(text) < 120:
        return {"text": "", "retrieved": False, "status": 200, "reason": "No readable text on the page."}
    return {"text": text, "retrieved": True, "status": 200, "reason": "", "final_url": final_url}


# ─────────────────────────── sources list ───────────────────────────


def build_sources(fetched: list[dict[str, Any]], limit: int = MAX_SOURCES) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split fetched candidates into citable sources and dropped entries."""
    readable = [row for row in fetched if row.get("retrieved")]
    metadata = [row for row in fetched if not row.get("retrieved")]
    sources: list[dict[str, Any]] = []
    for row in (readable + metadata)[:limit]:
        excerpt = (row.get("text") or row.get("snippet") or "").strip()[:MAX_EXCERPT]
        sources.append(
            {
                "id": len(sources) + 1,
                "title": row.get("title") or domain_of(row.get("url") or "") or "Untitled source",
                "url": row.get("url") or "",
                "domain": domain_of(row.get("url") or ""),
                "kind": row.get("kind") or "web",
                "provider": row.get("provider") or "",
                "retrieved": bool(row.get("retrieved")),
                "note": row.get("reason") or "",
                "snippet": excerpt[:MAX_SNIPPET],
                "excerpt": excerpt,
                "year": row.get("year"),
                "authors": row.get("authors") or [],
                "doi": row.get("doi") or "",
            }
        )
    dropped = [
        {"title": row.get("title") or "", "url": row.get("url") or "", "reason": row.get("reason") or "Unavailable."}
        for row in metadata
    ]
    return sources, dropped


# ─────────────────────────── enrichment / synthesis ───────────────────────────


def sources_prompt(query: str, sources: list[dict[str, Any]]) -> str:
    blocks = []
    for source in sources:
        label = "FULL TEXT" if source.get("retrieved") else "METADATA ONLY"
        meta = " ".join(
            part
            for part in [
                str(source.get("kind") or ""),
                str(source.get("year") or ""),
                ", ".join(source.get("authors") or [])[:120],
                f"DOI {source['doi']}" if source.get("doi") else "",
            ]
            if part
        )
        body = source.get("excerpt") or source.get("snippet") or ""
        blocks.append(
            f"[{source['id']}] {source['title']} ({label})\nURL: {source['url']}\n{meta}\nEXCERPT: {body[:2000]}"
        )
    listing = "\n\n".join(blocks)
    return f"""Answer the QUESTION using ONLY the numbered sources below.

QUESTION: {query}

SOURCES:
{listing}

Return ONLY valid JSON:
{{"answer":"markdown answer that cites sources inline like [1] or [2, 3]",
  "key_points":["short factual point with a citation [1]","..."]}}

Rules:
- Every factual sentence must end with a citation marker that matches a real source number above.
- Never invent facts, numbers, dates, quotes, people, or sources. If the sources do not answer the question, say so plainly.
- Do not invent URLs. Do not cite anything outside the numbered list.
- If sources disagree, say so and cite both.
- Prefer FULL TEXT sources; treat METADATA ONLY sources as weaker evidence.
- Write 120-260 words, then 3-5 key points.
- No markdown fences.
"""


def parse_answer(raw: str, query: str, sources: list[dict[str, Any]]) -> dict[str, Any] | None:
    data = _load_object(raw)
    if not data:
        text = clean_text(raw)
        if not text:
            return None
        data = {"answer": text, "key_points": []}
    answer = str(data.get("answer") or "").strip()
    if len(answer) < 40:
        return None
    points = [
        str(point).strip()
        for point in (data.get("key_points") if isinstance(data.get("key_points"), list) else [])
        if str(point).strip()
    ]
    return _finalize(answer, points[:6], sources)


def local_answer(query: str, sources: list[dict[str, Any]]) -> dict[str, Any]:
    """A grounded digest of what the sources actually say. Never invents."""
    query = (query or "this topic").strip()
    if not sources:
        return {
            "answer": (
                f"No sources could be read for **{query}**. Nothing was invented to fill the gap — "
                "try a different wording, broaden the topic, or paste the material you already have."
            ),
            "key_points": [],
            "citations": [],
            "provider": "local",
        }
    lines = [f"Here is what the sources below say about **{query}**.", ""]
    points: list[str] = []
    for source in sources:
        body = source.get("excerpt") or source.get("snippet") or ""
        sentence = _first_sentence(body)
        if not sentence:
            continue
        qualifier = "" if source.get("retrieved") else " (metadata only)"
        lines.append(f"- {sentence} [{source['id']}]{qualifier}")
        points.append(f"{sentence} [{source['id']}]")
    lines.append("")
    lines.append("**Sources**")
    for source in sources:
        year = f" ({source['year']})" if source.get("year") else ""
        lines.append(f"- [{source['id']}] {source['title']}{year} — {source['url']}")
    return _finalize("\n".join(lines), points[:5], sources, provider="local")


def _first_sentence(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    if not cleaned:
        return ""
    for chunk in re.split(r"(?<=[.!?])\s+", cleaned):
        chunk = chunk.strip()
        if len(chunk) >= 40:
            return chunk[:320]
    return cleaned[:280]


# ─────────────────────────── citation guard ───────────────────────────


_CITATION_RE = re.compile(r"\[(\d{1,2})\]")
_URL_RE = re.compile(r"https?://[^\s)\]}>\"']+")


def _finalize(
    answer: str,
    points: list[str],
    sources: list[dict[str, Any]],
    provider: str | None = None,
) -> dict[str, Any]:
    valid = {source["id"] for source in sources}
    allowed_urls = {normalize_url(source.get("url") or "") for source in sources}
    stray: list[str] = []

    def keep_marker(match: re.Match[str]) -> str:
        return match.group(0) if int(match.group(1)) in valid else ""

    def keep_url(match: re.Match[str]) -> str:
        url = match.group(0).rstrip(".,;:")
        if normalize_url(url) in allowed_urls:
            return match.group(0)
        stray.append(url)
        return ""

    cleaned = _CITATION_RE.sub(keep_marker, answer)
    cleaned = _URL_RE.sub(keep_url, cleaned)
    cleaned = re.sub(r"[ \t]+([.,;:])", r"\1", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)

    kept_points: list[str] = []
    for point in points:
        fixed = _URL_RE.sub(keep_url, _CITATION_RE.sub(keep_marker, point))
        if fixed.strip():
            kept_points.append(fixed.strip())

    citations = sorted({int(match) for match in _CITATION_RE.findall(cleaned)})
    result: dict[str, Any] = {
        "answer": cleaned.strip(),
        "key_points": kept_points,
        "citations": citations,
    }
    if stray:
        result["stray_urls"] = sorted(set(stray))[:10]
    if provider is not None:
        result["provider"] = provider
    return result


# ─────────────────────────── shared ───────────────────────────


def _load_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return None
    try:
        data = json.loads(match.group())
    except Exception:
        return None
    return data if isinstance(data, dict) else None
