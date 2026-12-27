"""Conversational study endpoints: AI Tutor, Visual Tutor, Debate, Time Traveler."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.api import ai as ai_api
from app.schemas import DebateIn, InterviewIn, TutorChatIn, VisualIn, WhiteboardAIIn
from app.services import converse
from app.services import tools as tool_service
from app.services.ai import AIUnavailable, generate, stream_openrouter

log = logging.getLogger("quizforge.converse")
router = APIRouter(prefix="/api/v1", tags=["converse"])

MAX_TUTOR_TOKENS = 4096
MAX_TUTOR_DEEP_TOKENS = 8192


def _clean_messages(data: TutorChatIn) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    for message in data.messages:
        content = message.content.strip()
        if not content:
            continue
        role = "assistant" if message.role == "assistant" else "user"
        messages.append({"role": role, "content": content[:8000]})
    return messages


def _mode(value: str) -> str:
    return value if value in converse.TUTOR_MODES else "socratic"


# ─────────────────────────── AI TUTOR ───────────────────────────


@router.post("/tutor/chat")
async def tutor_chat(request: Request, data: TutorChatIn):
    """One tutoring turn. Returns the reply as JSON."""
    ai_api._check_rate(request, "tutor", limit=80)
    messages = _clean_messages(data)
    if not messages:
        raise HTTPException(status_code=400, detail="Ask a question first.")
    mode = _mode(data.mode)
    system = converse.tutor_system(mode, data.deep)
    max_tokens = MAX_TUTOR_DEEP_TOKENS if data.deep else MAX_TUTOR_TOKENS
    prompt = converse.tutor_prompt(messages, data.material)

    try:
        raw, provider = await generate(prompt, [], system=system, temperature=0.6, max_tokens=max_tokens)
        reply = converse.parse_tutor(raw)
        if reply:
            return {"reply": reply, "mode": mode, "provider": provider}
    except AIUnavailable as exc:
        log.info("Tutor falling back to local coach: %s", exc)
    except Exception:
        log.exception("Tutor generation failed; using local coach")

    return converse.local_tutor_reply(messages, mode, data.material)


@router.post("/tutor/chat/stream")
async def tutor_chat_stream(request: Request, data: TutorChatIn):
    """Streaming tutor turn as Server-Sent Events."""
    ai_api._check_rate(request, "tutor", limit=80)
    messages = _clean_messages(data)
    if not messages:
        raise HTTPException(status_code=400, detail="Ask a question first.")
    mode = _mode(data.mode)
    system = converse.tutor_system(mode, data.deep)
    max_tokens = MAX_TUTOR_DEEP_TOKENS if data.deep else MAX_TUTOR_TOKENS
    prompt = converse.tutor_prompt(messages, data.material)

    async def event_stream():
        produced = False
        try:
            async for delta in stream_openrouter(prompt, [], system=system, temperature=0.6, max_tokens=max_tokens):
                produced = True
                yield _sse({"delta": delta})
        except Exception as exc:  # noqa: BLE001 - any provider failure falls back
            log.info("Tutor stream unavailable: %s", exc)
        if produced:
            yield _sse({"done": True, "provider": "openrouter"})
            return
        try:
            raw, provider = await generate(prompt, [], system=system, temperature=0.6, max_tokens=max_tokens)
            reply = converse.parse_tutor(raw)
            if reply:
                yield _sse({"delta": reply, "fallback": True})
                yield _sse({"done": True, "provider": provider})
                return
        except Exception as exc:  # noqa: BLE001
            log.info("Tutor stream fallback failed: %s", exc)
        local = converse.local_tutor_reply(messages, mode, data.material)
        yield _sse({"delta": local["reply"], "fallback": True, "note": local.get("note")})
        yield _sse({"done": True, "provider": "local"})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse(payload: dict) -> str:
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


# ─────────────────────────── VISUAL TUTOR ───────────────────────────


@router.post("/tools/visual")
async def visual_tutor(request: Request, data: VisualIn):
    """Turn material into a step-by-step SVG-ready diagram spec."""
    ai_api._check_rate(request, "visual", limit=30)
    topic = data.topic.strip()
    text = tool_service.clean_text(data.text)
    if not topic and not text:
        raise HTTPException(status_code=400, detail="Add a topic or some notes first.")
    style = data.style if data.style in converse.VISUAL_STYLES else "flow"

    fallback = converse.local_visual(topic, text, style, data.steps)
    try:
        raw, provider = await generate(
            converse.visual_prompt(topic, text, style, data.steps),
            [],
            system="You build accurate, simple visual explanations. Return JSON only.",
            temperature=0.35,
            max_tokens=4096,
        )
        parsed = converse.parse_visual(raw, topic, text, style, data.steps)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Visual tutor falling back to local diagram: %s", exc)
    except Exception:
        log.exception("Visual tutor failed; using local diagram")

    fallback["note"] = "AI was unavailable, so this diagram was built from your notes. Edit any label."
    return fallback


# ─────────────────────────── DEBATE ───────────────────────────


@router.post("/tools/debate")
async def debate(request: Request, data: DebateIn):
    """Structured two-sided debate with an optional verdict."""
    ai_api._check_rate(request, "debate", limit=30)
    motion = data.motion.strip()
    text = tool_service.clean_text(data.text)
    if not motion and not text:
        raise HTTPException(status_code=400, detail="Add a motion or some notes first.")
    resolved = motion or text[:200]

    fallback = converse.local_debate(resolved, text, data.rounds)
    try:
        raw, provider = await generate(
            converse.debate_prompt(resolved, text, data.rounds),
            [],
            system="You run fair, accurate debates and judge them on the arguments. Return JSON only.",
            temperature=0.6,
            max_tokens=4096,
        )
        parsed = converse.parse_debate(raw, resolved, text, data.rounds)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Debate falling back to local arguments: %s", exc)
    except Exception:
        log.exception("Debate failed; using local arguments")

    fallback["note"] = "AI was unavailable, so these are template arguments. Add a provider for a real debate."
    return fallback


# ─────────────────────────── WHITEBOARD AI ───────────────────────────


@router.post("/tools/whiteboard-ai")
async def whiteboard_ai(request: Request, data: WhiteboardAIIn):
    """Chat with a teacher that draws and writes on the whiteboard."""
    ai_api._check_rate(request, "whiteboard", limit=40)
    prompt = data.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Ask the whiteboard AI a question first.")
    subject = data.subject.strip()
    context = data.context.strip()
    fallback = converse.local_whiteboard(prompt, subject, context)
    try:
        raw, provider = await generate(
            converse.whiteboard_prompt(prompt, subject, context),
            [],
            system="You are a precise teacher who draws clear, labelled steps on a digital whiteboard. Return JSON only.",
            temperature=0.3,
            max_tokens=3000,
        )
        parsed = converse.parse_whiteboard(raw)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Whiteboard AI falling back to local drawing: %s", exc)
    except Exception:
        log.exception("Whiteboard AI failed; using local drawing")

    fallback["note"] = "AI was unavailable, so this board was drawn from your request. Add a provider for a fully worked explanation."
    return fallback


# ─────────────────────────── TIME TRAVELER INTERVIEW ───────────────────────────


@router.post("/tools/interview")
async def interview(request: Request, data: InterviewIn):
    """Start a grounded historical interview, or answer one question."""
    ai_api._check_rate(request, "interview", limit=60)
    figure = data.figure.strip()
    if not figure:
        raise HTTPException(status_code=400, detail="Name a historical figure first.")
    history = [
        {"role": ("user" if message.role == "user" else "assistant"), "content": message.content.strip()[:4000]}
        for message in data.history
        if message.content.strip()
    ]
    question = data.question.strip()
    if not question and not history:
        return converse.interview_start(figure, data.era, data.topic)

    fallback = converse.local_interview(figure, data.era, data.topic, question)
    try:
        raw, provider = await generate(
            converse.interview_prompt(figure, data.era, data.topic, question, history),
            [],
            system="You are a carefully grounded historical figure. Never invent quotes or events. Return JSON only.",
            temperature=0.6,
            max_tokens=2048,
        )
        parsed = converse.parse_interview(raw, figure, data.era, data.topic, question)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Interview falling back to local scaffold: %s", exc)
    except Exception:
        log.exception("Interview failed; using local scaffold")

    fallback["note"] = "AI was unavailable, so this is a grounded interview scaffold. Add a provider for an in-character reply."
    return fallback
