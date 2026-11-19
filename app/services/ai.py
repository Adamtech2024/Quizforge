"""AI provider chain: Gemini, then OpenRouter, then local Ollama."""

from __future__ import annotations

import json
import re
from contextvars import ContextVar
from typing import Any

import httpx

from app.config import settings

# Provider chosen by the current visitor (set from the qf_ai_provider cookie
# by middleware in app.main). Empty means "use AI_PROVIDER_ORDER".
provider_preference: ContextVar[str] = ContextVar("provider_preference", default="")


class AIUnavailable(RuntimeError):
    pass


def build_prompt(sources: list[dict], options: dict) -> str:
    source_text = ""
    for source in sources:
        kind = source.get("type", "text")
        if kind == "text":
            source_text += f"\n[TEXT]\n{source.get('content', '')}\n"
        elif kind == "url":
            source_text += f"\n[URL] {source.get('content', '')}\n"
        elif kind == "file" and not source.get("is_image"):
            source_text += f"\n[FILE: {source.get('filename', 'file')}]\n{source.get('content', '')}\n"

    return f"""Generate an educational quiz as a JSON array.

MATERIAL:
{source_text or '(No source provided - generate general knowledge questions)'}

SETTINGS:
- Questions: {options.get('count', 10)}
- Difficulty: {options.get('difficulty', 'Medium')}
- Type: {options.get('type', 'Mixed')}  (Mixed=MCQ+TF+Fill, MCQ=4 options, TF=True/False only)
- Focus: {options.get('focus', 'Balanced')}
- Tone: {options.get('tone', 'Neutral')}
- Personality: {options.get('personality', 'Standard')}

OUTPUT RULES:
1. Return ONLY a valid JSON array - no markdown, no explanation.
2. Each item: {{"q":"question text","options":["A","B","C","D"],"correct":0,"explanation":"why","type":"mcq"}}
3. True/False: options = ["True","False"], correct = 0 or 1, type = "tf".
4. "correct" is the 0-based index for mcq/tf. For "multiselect" it is a comma-separated string like "0,2". For "fill" it is always 0, and options are accepted answers.
5. Explanations: 1-2 sentences.
6. Vary the position of the correct option.

JSON array:"""


def normalize_question(raw: dict) -> dict:
    qtype = str(raw.get("type") or "mcq").lower()
    options = raw.get("options") if isinstance(raw.get("options"), list) else []
    if qtype == "tf" or (
        len(options) == 2 and str(options[0]).lower() == "true" and str(options[1]).lower() == "false"
    ):
        qtype = "tf"
    if qtype not in {"mcq", "tf", "fill", "multiselect"}:
        qtype = "mcq"
    correct: Any = raw.get("correct", raw.get("answer", 0))
    if qtype == "multiselect":
        correct = str(correct or "0")
    else:
        if isinstance(correct, str):
            letter = correct.strip().upper()
            if len(letter) == 1 and letter in "ABCD":
                correct = ord(letter) - 65
        try:
            correct = int(correct or 0)
        except (TypeError, ValueError):
            correct = 0
        if options:
            correct = max(0, min(correct, len(options) - 1))
    return {
        "q": str(raw.get("q") or raw.get("question") or raw.get("text") or "").strip(),
        "options": [str(option) for option in options],
        "correct": correct,
        "explanation": str(raw.get("explanation") or ""),
        "type": qtype,
        "image": str(raw.get("image") or ""),
    }


def parse_questions(raw: str) -> list[dict]:
    text = (raw or "").strip()
    if not text:
        return []
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.MULTILINE).strip()
    candidates: list[Any] = []
    try:
        candidates.append(json.loads(text))
    except Exception:
        pass
    match = re.search(r"\[[\s\S]*\]", text)
    if match:
        try:
            candidates.append(json.loads(match.group()))
        except Exception:
            pass
    for candidate in candidates:
        if isinstance(candidate, dict):
            for key in ("questions", "quiz", "items", "data"):
                if isinstance(candidate.get(key), list):
                    candidate = candidate[key]
                    break
        if isinstance(candidate, list):
            questions = [normalize_question(item) for item in candidate if isinstance(item, dict)]
            questions = [q for q in questions if q["q"] and q["options"]]
            if questions:
                return questions
    return []


async def _openrouter(
    prompt: str,
    images: list[dict],
    model: str,
    system: str = "",
    temperature: float = 0.7,
    max_tokens: int = 8192,
) -> str:
    if not settings.openrouter_api_key or not model:
        raise AIUnavailable("OpenRouter is not configured")
    content: list[dict] = [{"type": "text", "text": prompt}]
    for image in images:
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{image.get('mime', 'image/jpeg')};base64,{image.get('content', '')}"},
            }
        )
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": content if images else prompt})
    async with httpx.AsyncClient(timeout=90) as client:
        response = await client.post(
            f"{settings.openrouter_base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.openrouter_api_key}",
                "HTTP-Referer": settings.openrouter_site_url or settings.app_base_url,
                "X-Title": settings.openrouter_app_name,
            },
            json={
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
        )
    if response.status_code >= 300:
        raise AIUnavailable(f"OpenRouter error {response.status_code}: {response.text[:200]}")
    data = response.json()
    choices = data.get("choices") or [{}]
    message = choices[0].get("message") or {}
    return message.get("content") or ""


async def _gemini(
    prompt: str,
    images: list[dict],
    system: str = "",
    temperature: float = 0.7,
    max_tokens: int = 8192,
) -> str:
    if not settings.gemini_api_key:
        raise AIUnavailable("Gemini is not configured")
    parts: list[dict] = [{"text": prompt}]
    for image in images:
        parts.append({"inline_data": {"mime_type": image.get("mime", "image/jpeg"), "data": image.get("content", "")}})
    model = settings.gemini_model
    payload: dict[str, Any] = {
        "contents": [{"parts": parts}],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
    }
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    async with httpx.AsyncClient(timeout=90) as client:
        response = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": settings.gemini_api_key},
            json=payload,
        )
    if response.status_code != 200:
        raise AIUnavailable(f"Gemini error {response.status_code}: {response.text[:200]}")
    data = response.json()
    return data.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")


async def _ollama(prompt: str, system: str = "", temperature: float = 0.7) -> str:
    full_prompt = f"{system}\n\n{prompt}" if system else prompt
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            f"{settings.ollama_base_url}/api/generate",
            json={
                "model": settings.ollama_model,
                "prompt": full_prompt,
                "stream": False,
                "options": {"temperature": temperature},
            },
        )
    if response.status_code != 200:
        raise AIUnavailable(f"Ollama error {response.status_code}")
    return response.json().get("response", "")


async def stream_openrouter(
    prompt: str,
    images: list[dict],
    system: str = "",
    temperature: float = 0.7,
    max_tokens: int = 4096,
):
    """Yield text deltas from OpenRouter's streaming endpoint.

    Raises ``AIUnavailable`` before the first token if the provider cannot be
    reached, so callers can fall back to the non-streaming chain.
    """
    preferred = (provider_preference.get() or "").strip().lower()
    if preferred and preferred != "openrouter":
        raise AIUnavailable(f"Streaming is only available on OpenRouter, not {preferred}")
    if not settings.openrouter_api_key or not settings.openrouter_model:
        raise AIUnavailable("OpenRouter is not configured")
    content: list[dict] = [{"type": "text", "text": prompt}]
    for image in images:
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{image.get('mime', 'image/jpeg')};base64,{image.get('content', '')}"},
            }
        )
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": content if images else prompt})

    async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=20)) as client:
        async with client.stream(
            "POST",
            f"{settings.openrouter_base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.openrouter_api_key}",
                "HTTP-Referer": settings.openrouter_site_url or settings.app_base_url,
                "X-Title": settings.openrouter_app_name,
            },
            json={
                "model": settings.openrouter_model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": True,
            },
        ) as response:
            if response.status_code >= 300:
                body = await response.aread()
                raise AIUnavailable(f"OpenRouter error {response.status_code}: {body[:200]!r}")
            async for line in response.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                except Exception:
                    continue
                choices = chunk.get("choices") or [{}]
                delta = (choices[0].get("delta") or {}).get("content")
                if delta:
                    yield delta


async def generate(
    prompt: str,
    images: list[dict],
    requested: str = "",
    system: str = "",
    temperature: float = 0.7,
    max_tokens: int = 8192,
) -> tuple[str, str]:
    requested = (requested or provider_preference.get() or "").lower()
    order = list(settings.ai_provider_order)
    if requested in {"openrouter", "gemini", "ollama"}:
        order = [requested] + [provider for provider in order if provider != requested]

    errors: list[str] = []
    for provider in order:
        try:
            if provider == "openrouter":
                try:
                    raw = await _openrouter(
                        prompt, images, settings.openrouter_model, system, temperature, max_tokens
                    )
                except Exception:
                    fallback = settings.openrouter_fallback_model
                    if not fallback or fallback == settings.openrouter_model:
                        raise
                    raw = await _openrouter(
                        prompt, images, fallback, system, temperature, max_tokens
                    )
            elif provider == "gemini":
                raw = await _gemini(prompt, images, system, temperature, max_tokens)
            elif provider == "ollama":
                raw = await _ollama(prompt, system, temperature)
            else:
                continue
            if raw.strip():
                return raw, provider
        except Exception as exc:
            errors.append(f"{provider}: {exc}")

    raise AIUnavailable("; ".join(errors) or "No AI provider is configured")
