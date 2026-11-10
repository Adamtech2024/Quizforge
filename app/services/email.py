"""Provider-agnostic transactional email: console, SMTP, or Resend."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

import httpx
from starlette.concurrency import run_in_threadpool

from app.config import settings

log = logging.getLogger("quizforge.email")


def _sender() -> str:
    return settings.email_from or settings.smtp_user or "quizforge@localhost"


def _send_smtp(to: str, subject: str, text: str, html: str | None) -> None:
    msg = EmailMessage()
    msg["From"] = _sender()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")

    if settings.smtp_port == 465:
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=25) as smtp:
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        return

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=25) as smtp:
        smtp.ehlo()
        if settings.smtp_tls:
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(msg)


async def send_email(to: str, subject: str, text: str, html: str | None = None) -> bool:
    provider = settings.email_provider

    if provider == "console":
        log.warning("\n--- EMAIL (console mode) ---\nTo: %s\nSubject: %s\n\n%s\n---------------------------", to, subject, text)
        return True

    try:
        if provider == "resend":
            if not settings.resend_api_key:
                log.error("EMAIL_PROVIDER=resend but RESEND_API_KEY is empty")
                return False
            async with httpx.AsyncClient(timeout=25) as client:
                resp = await client.post(
                    "https://api.resend.com/emails",
                    headers={"Authorization": f"Bearer {settings.resend_api_key}"},
                    json={"from": _sender(), "to": [to], "subject": subject, "text": text, "html": html},
                )
            if resp.status_code >= 300:
                log.error("Resend error %s: %s", resp.status_code, resp.text[:300])
                return False
            return True

        if provider == "smtp":
            if not settings.smtp_host:
                log.error("EMAIL_PROVIDER=smtp but SMTP_HOST is empty")
                return False
            await run_in_threadpool(_send_smtp, to, subject, text, html)
            return True

        log.error("Unknown EMAIL_PROVIDER=%s; falling back to console", provider)
        log.warning("\n--- EMAIL (fallback) ---\nTo: %s\nSubject: %s\n\n%s\n------------------------", to, subject, text)
        return True
    except Exception as exc:
        log.exception("Email send failed: %s", exc)
        return False


async def send_password_reset(to: str, link: str) -> bool:
    return await send_email(
        to,
        "Reset your QuizForge password",
        "Someone requested a password reset for your QuizForge account.\n\n"
        f"Open this link within 30 minutes:\n{link}\n\n"
        "If this wasn't you, ignore this email — your password stays unchanged.",
        f'<p>Someone requested a password reset for your QuizForge account.</p>'
        f'<p><a href="{link}">Reset your password</a> — the link expires in 30 minutes.</p>'
        f"<p>If this wasn't you, ignore this email.</p>",
    )
