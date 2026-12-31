"""Password hashing, tokens, validation, and SSRF protection."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

try:  # optional: Argon2id is preferred when the wheel is available
    from argon2 import PasswordHasher
    from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

    _argon2: PasswordHasher | None = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)
except Exception:  # pragma: no cover - Termux without argon2-cffi
    _argon2 = None
    InvalidHashError = VerificationError = VerifyMismatchError = Exception  # type: ignore[assignment,misc]

PBKDF2_ITERATIONS = 600_000
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_]{2,30}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


# ---------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------

def hash_password(password: str) -> str:
    if _argon2 is not None:
        return _argon2.hash(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(stored: str | None, password: str) -> bool:
    if not stored or not password:
        return False

    if stored.startswith("$argon2"):
        if _argon2 is None:
            return False
        try:
            return _argon2.verify(stored, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    if stored.startswith("pbkdf2_sha256$"):
        try:
            _, iterations, salt_hex, digest_hex = stored.split("$", 3)
            candidate = hashlib.pbkdf2_hmac(
                "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
            ).hex()
            return hmac.compare_digest(candidate, digest_hex)
        except (ValueError, TypeError):
            return False

    if stored.startswith("legacy_pbkdf2$"):
        # Old QuizForge PBKDF2 format: legacy_pbkdf2$<iterations>$<salt>$<hex>
        try:
            _, iterations, salt, digest_hex = stored.split("$", 3)
            try:
                salt_bytes = bytes.fromhex(salt)
            except ValueError:
                salt_bytes = salt.encode("utf-8")
            candidate = hashlib.pbkdf2_hmac(
                "sha256", password.encode("utf-8"), salt_bytes, int(iterations)
            ).hex()
            return hmac.compare_digest(candidate, digest_hex)
        except (ValueError, TypeError):
            return False

    if stored.startswith("legacy_sha256$"):
        try:
            _, salt, digest_hex = stored.split("$", 2)
            candidates = {
                hashlib.sha256((password + salt).encode("utf-8")).hexdigest(),
                hashlib.sha256((salt + password).encode("utf-8")).hexdigest(),
                hashlib.sha256(password.encode("utf-8")).hexdigest(),
            }
            return any(hmac.compare_digest(c, digest_hex) for c in candidates)
        except ValueError:
            return False

    # Raw unsalted SHA-256 from the oldest accounts.
    if len(stored) == 64:
        try:
            int(stored, 16)
        except ValueError:
            return False
        return hmac.compare_digest(hashlib.sha256(password.encode("utf-8")).hexdigest(), stored)

    return False


def needs_rehash(stored: str | None) -> bool:
    if not stored:
        return False
    if _argon2 is not None:
        return not stored.startswith("$argon2")
    if not stored.startswith("pbkdf2_sha256$"):
        return True
    try:
        _, iterations, _, _ = stored.split("$", 3)
        return int(iterations) < PBKDF2_ITERATIONS
    except (ValueError, TypeError):
        return True


def validate_password(password: str) -> None:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    if len(password) > 200:
        raise ValueError("Password is too long")


# ---------------------------------------------------------------------------
# Session / signed values
# ---------------------------------------------------------------------------

def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(raw: str) -> bytes:
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def sign_payload(payload: dict[str, Any], secret: str) -> str:
    body_payload = {"iat": int(time.time()), **payload}
    body = _b64e(json.dumps(body_payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify_payload(value: str, secret: str, max_age: int = 600) -> dict[str, Any] | None:
    try:
        body, sig = value.split(".", 1)
        expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64d(body))
        if not isinstance(payload, dict):
            return None
        issued = float(payload.get("iat", 0))
        now = time.time()
        if issued > now:
            return None
        if max_age and now - issued > max_age:
            return None
        return payload
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_username(username: str) -> str:
    value = (username or "").strip().lower()
    if not USERNAME_RE.match(value):
        raise ValueError("Username must be 2-30 characters: letters, numbers, underscore")
    return value


def normalize_email(email: str) -> str:
    value = (email or "").strip().lower()
    if value and not EMAIL_RE.match(value):
        raise ValueError("Invalid email address")
    return value


def sanitize_filename(name: str) -> str:
    base = Path((name or "").replace("\x00", "")).name
    base = SAFE_FILENAME_RE.sub("_", base).strip("._")
    if not base:
        base = "file"
    return base[:180]


def validate_external_url(url: str) -> bool:
    """Allow only public HTTP(S) URLs on ports 80/443, resolving DNS to block SSRF."""
    try:
        parsed = urlparse((url or "").strip())
        if parsed.scheme not in {"http", "https"}:
            return False
        if parsed.username or parsed.password:
            return False
        if parsed.port not in (None, 80, 443):
            return False
        host = (parsed.hostname or "").lower().rstrip(".")
        if not host or host in {"localhost", "localhost.localdomain"}:
            return False
        if host.endswith((".local", ".internal", ".localhost", ".home.arpa")):
            return False
        if host in {"metadata.google.internal", "metadata.goog"}:
            return False
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not infos:
            return False
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if not ip.is_global:
                return False
        return True
    except Exception:
        return False


async def validate_external_url_async(url: str) -> bool:
    """validate_external_url without blocking the event loop on DNS."""
    return await asyncio.to_thread(validate_external_url, url)


async def fetch_guarded(
    client: httpx.AsyncClient,
    url: str,
    *,
    max_bytes: int,
    max_redirects: int = 5,
    headers: dict[str, str] | None = None,
    validator=None,
) -> tuple[str, int, bytes, httpx.Headers]:
    """Fetch a public URL safely: manual redirects, pre-hop validation, byte cap.

    The client must be created with ``follow_redirects=False``. Every hop is
    validated before it is requested, and the body is streamed so oversized
    responses are aborted instead of downloaded in full.
    """
    check = validator or validate_external_url_async
    current = url
    for hop in range(max_redirects + 1):
        if not await check(current):
            raise ValueError("Invalid or prohibited URL for security reasons.")
        async with client.stream("GET", current, headers=headers) as response:
            if response.status_code in {301, 302, 303, 307, 308}:
                if hop >= max_redirects:
                    raise ValueError("Too many redirects")
                location = response.headers.get("location")
                if not location:
                    raise ValueError("Redirect without a target")
                current = urljoin(str(response.url or current), location)
                continue
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("Response is too large")
                chunks.append(chunk)
            return current, response.status_code, b"".join(chunks), response.headers
    raise ValueError("Too many redirects")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def future(minutes: int = 0, days: int = 0) -> datetime:
    return utcnow() + timedelta(minutes=minutes, days=days)


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()
