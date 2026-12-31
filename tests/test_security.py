"""Security primitive tests."""

from __future__ import annotations

import hashlib
import time

from app.security import (
    hash_password,
    hash_token,
    needs_rehash,
    sanitize_filename,
    sign_payload,
    validate_external_url,
    validate_username,
    verify_payload,
    verify_password,
)


def test_password_roundtrip_and_rehash_flag():
    stored = hash_password("correct-horse-battery")
    assert stored != "correct-horse-battery"
    assert verify_password(stored, "correct-horse-battery") is True
    assert verify_password(stored, "wrong") is False
    assert needs_rehash(stored) is False


def test_legacy_salted_sha256_verification():
    salt = "8ff5f39725f8f2fe"
    digest = hashlib.sha256(("secret-password" + salt).encode()).hexdigest()
    stored = f"legacy_sha256${salt}${digest}"
    assert verify_password(stored, "secret-password") is True
    assert verify_password(stored, "nope") is False
    assert needs_rehash(stored) is True


def test_legacy_unsalted_sha256_verification():
    digest = hashlib.sha256(b"old-password").hexdigest()
    assert verify_password(digest, "old-password") is True
    assert verify_password(digest, "new-password") is False


def test_legacy_pbkdf2_verification():
    salt = "aabbccddeeff00112233445566778899"
    digest = hashlib.pbkdf2_hmac("sha256", b"old-pbkdf2", bytes.fromhex(salt), 100_000).hex()
    stored = f"legacy_pbkdf2$100000${salt}${digest}"
    assert verify_password(stored, "old-pbkdf2") is True
    assert verify_password(stored, "bad") is False


def test_tokens_are_hashed_and_signed():
    raw = "a-very-secret-token"
    assert hash_token(raw) != raw
    assert len(hash_token(raw)) == 64

    signed = sign_payload({"username": "alice"}, "secret")
    payload = verify_payload(signed, "secret", max_age=60)
    assert payload["username"] == "alice"
    assert payload["iat"] > 0
    assert verify_payload(signed, "wrong-secret", max_age=60) is None
    assert verify_payload(signed, "secret", max_age=0) is not None

    stale = sign_payload({"username": "alice", "iat": int(time.time()) - 120}, "secret")
    assert verify_payload(stale, "secret", max_age=60) is None

    future_payload = sign_payload({"username": "alice", "iat": int(time.time()) + 120}, "secret")
    assert verify_payload(future_payload, "secret", max_age=600) is None


def test_username_validation():
    assert validate_username(" Alice_1 ") == "alice_1"
    for bad in ["", "a", "bad name", "x" * 31, "emoji😀"]:
        try:
            validate_username(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} should be rejected")


def test_ssrf_guard_rejects_private_targets():
    for url in [
        "http://localhost/",
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "ftp://example.com/",
        "http://user:pass@example.com/",
        "http://example.com:8080/",
    ]:
        assert validate_external_url(url) is False, url


def test_sanitize_filename():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("my notes!.pdf") == "my_notes_.pdf"
    assert sanitize_filename("") == "file"
