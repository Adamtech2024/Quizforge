"""AuTron Mailings endpoints: draft emails/digests, save and send campaigns."""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.api import ai as ai_api
from app.accounts.auth import require_user
from app.db import get_db
from app.schemas import MailCampaignIn, MailDigestIn, MailDraftIn
from app.security import iso
from app.services import email as email_service
from app.services import mailings as mail_service
from app.services.ai import AIUnavailable, generate

log = logging.getLogger("quizforge.mailings")
router = APIRouter(prefix="/api/v1", tags=["mailings"])

SYSTEM = (
    "You write clear, honest study and class emails. Never invent facts, dates, links, or names. "
    "Return JSON only."
)


def _parse_when(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _campaign_json(row: models.MailCampaign) -> dict:
    return {
        "id": row.id,
        "kind": row.kind,
        "subject": row.subject,
        "body": row.body,
        "recipients": row.recipients or [],
        "status": row.status,
        "scheduledAt": iso(row.scheduled_at),
        "sentAt": iso(row.sent_at),
        "sentCount": row.sent_count,
        "failedCount": row.failed_count,
        "createdAt": iso(row.created_at),
        "updatedAt": iso(row.updated_at),
    }


def _own(db: Session, user: models.User, campaign_id: str) -> models.MailCampaign:
    row = db.scalar(
        select(models.MailCampaign).where(
            models.MailCampaign.id == campaign_id,
            models.MailCampaign.owner_id == user.id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return row


# ─────────────────────────── drafting ───────────────────────────


@router.post("/tools/mailings/draft")
async def mailings_draft(request: Request, data: MailDraftIn):
    """Draft an email from a short brief, with a local fallback."""
    ai_api._check_rate(request, "mail-draft", limit=30)
    brief = mail_service.clean_text(data.brief)
    if len(brief) < 5:
        raise HTTPException(status_code=400, detail="Describe what the message should say first.")
    tone = data.tone if data.tone in mail_service.TONES else "warm"
    kind = data.kind if data.kind in mail_service.KINDS else "email"
    audience = mail_service.clean_text(data.audience)[:60] or "students"
    subject = mail_service.clean_text(data.subject)[:160]

    try:
        raw, provider = await generate(
            mail_service.draft_prompt(brief, tone, audience, kind, subject),
            [],
            system=SYSTEM,
            temperature=0.6,
            max_tokens=4096,
        )
        parsed = mail_service.parse_draft(raw)
        if parsed:
            parsed["provider"] = provider
            parsed["tone"] = tone
            parsed["kind"] = kind
            return parsed
    except AIUnavailable as exc:
        log.info("Mail draft falling back to local: %s", exc)
    except Exception:
        log.exception("Mail draft generation failed; using local draft")

    fallback = mail_service.local_draft(brief, tone, audience, kind, subject)
    fallback["tone"] = tone
    fallback["kind"] = kind
    return fallback


@router.post("/tools/mailings/digest")
async def mailings_digest(request: Request, data: MailDigestIn):
    """Turn a list of activity items into a weekly digest."""
    ai_api._check_rate(request, "mail-digest", limit=20)
    items = [item for item in data.items if isinstance(item, dict)][:200]
    period = mail_service.clean_text(data.period)[:40] or "this week"
    audience = mail_service.clean_text(data.audience)[:60] or "learners"
    note = mail_service.clean_text(data.note)[:1000]
    if not items and not note:
        raise HTTPException(status_code=400, detail="Add a few items or a note to build a digest.")

    try:
        raw, provider = await generate(
            mail_service.digest_prompt(period, audience, items, note),
            [],
            system=SYSTEM,
            temperature=0.5,
            max_tokens=4096,
        )
        parsed = mail_service.parse_digest(raw)
        if parsed:
            parsed["provider"] = provider
            parsed["period"] = period
            return parsed
    except AIUnavailable as exc:
        log.info("Mail digest falling back to local: %s", exc)
    except Exception:
        log.exception("Mail digest generation failed; using local digest")

    fallback = mail_service.local_digest(period, audience, items, note)
    fallback["period"] = period
    return fallback


# ─────────────────────────── campaigns ───────────────────────────


@router.get("/mailings/campaigns")
def list_campaigns(user: models.User = Depends(require_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(models.MailCampaign)
        .where(models.MailCampaign.owner_id == user.id)
        .order_by(models.MailCampaign.updated_at.desc())
        .limit(200)
    ).all()
    return {"campaigns": [_campaign_json(row) for row in rows]}


@router.post("/mailings/campaigns")
def create_campaign(
    data: MailCampaignIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    recipients = mail_service.parse_recipients(data.recipients)
    if not recipients:
        raise HTTPException(status_code=400, detail="Add at least one valid recipient address.")
    when = _parse_when(data.scheduledAt)
    row = models.MailCampaign(
        id="mail_" + secrets.token_urlsafe(12),
        owner_id=user.id,
        kind=data.kind if data.kind in mail_service.KINDS else "email",
        subject=data.subject.strip()[:200],
        body=data.body.strip()[: mail_service.MAX_BODY_CHARS],
        recipients=recipients,
        status="scheduled" if when else "draft",
        scheduled_at=when,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _campaign_json(row)


@router.patch("/mailings/campaigns/{campaign_id}")
def update_campaign(
    campaign_id: str,
    data: MailCampaignIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    row = _own(db, user, campaign_id)
    if row.status == "sent":
        raise HTTPException(status_code=400, detail="This campaign has already been sent.")
    recipients = mail_service.parse_recipients(data.recipients)
    if not recipients:
        raise HTTPException(status_code=400, detail="Add at least one valid recipient address.")
    when = _parse_when(data.scheduledAt)
    row.kind = data.kind if data.kind in mail_service.KINDS else row.kind
    row.subject = data.subject.strip()[:200]
    row.body = data.body.strip()[: mail_service.MAX_BODY_CHARS]
    row.recipients = recipients
    row.scheduled_at = when
    row.status = "scheduled" if when else "draft"
    db.commit()
    db.refresh(row)
    return _campaign_json(row)


@router.delete("/mailings/campaigns/{campaign_id}")
def delete_campaign(
    campaign_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = _own(db, user, campaign_id)
    db.delete(row)
    db.commit()
    return {"ok": True}


@router.post("/mailings/campaigns/{campaign_id}/send")
async def send_campaign(
    campaign_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = _own(db, user, campaign_id)
    if row.status == "sent":
        raise HTTPException(status_code=400, detail="This campaign has already been sent.")
    if not row.recipients:
        raise HTTPException(status_code=400, detail="Add at least one recipient before sending.")
    sent, failed = await _deliver(row)
    row.status = "sent" if sent else "failed"
    row.sent_at = datetime.now(timezone.utc)
    row.sent_count = sent
    row.failed_count = failed
    db.commit()
    db.refresh(row)
    return _campaign_json(row)


@router.post("/mailings/process")
async def process_due(user: models.User = Depends(require_user), db: Session = Depends(get_db)):
    """Send every scheduled campaign whose time has passed. No background worker needed."""
    now = datetime.now(timezone.utc)
    rows = db.scalars(
        select(models.MailCampaign)
        .where(models.MailCampaign.owner_id == user.id)
        .where(models.MailCampaign.status == "scheduled")
        .where(models.MailCampaign.scheduled_at <= now)
    ).all()
    results = []
    for row in rows:
        sent, failed = await _deliver(row)
        row.status = "sent" if sent else "failed"
        row.sent_at = datetime.now(timezone.utc)
        row.sent_count = sent
        row.failed_count = failed
        results.append(_campaign_json(row))
    db.commit()
    return {"processed": len(results), "campaigns": results}


async def _deliver(row: models.MailCampaign) -> tuple[int, int]:
    html = mail_service.plain_to_html(row.body)
    sent = 0
    failed = 0
    for recipient in row.recipients or []:
        try:
            ok = await email_service.send_email(recipient, row.subject, row.body, html)
        except Exception:
            log.exception("Mailings delivery failed for %s", recipient)
            ok = False
        if ok:
            sent += 1
        else:
            failed += 1
    return sent, failed
