"""Redis-backed rate limiting with in-memory fallback."""

from __future__ import annotations

import logging
import time
import uuid
from collections import defaultdict
from typing import Any, Optional

import redis
from fastapi import HTTPException, Request

from app.config import settings

log = logging.getLogger("quizforge.rate_limit")

# In-memory fallback (used when Redis is unavailable)
_RATE_LIMIT_MEMORY: dict[str, list[float]] = defaultdict(list)
_RATE_WINDOW = 60 * 60  # 1 hour
_RATE_LIMIT_MAX_ENTRIES = 10000

# Redis client (lazy initialization)
_redis_client: Optional[redis.Redis] = None
_redis_failed_at: float = 0.0
_REDIS_RETRY_SECONDS = 30


def _get_redis() -> Optional[redis.Redis]:
    """Get Redis client, initializing if needed.

    Failures are cached for _REDIS_RETRY_SECONDS so a down Redis doesn't
    add a connect timeout to every request.
    """
    global _redis_client, _redis_failed_at
    if _redis_client is not None:
        return _redis_client

    # Try to connect to Redis if configured
    redis_url = getattr(settings, "redis_url", None)
    if not redis_url:
        return None

    now = time.time()
    if now - _redis_failed_at < _REDIS_RETRY_SECONDS:
        return None  # recently failed; don't retry yet

    try:
        client = redis.from_url(
            redis_url,
            socket_connect_timeout=2,
            socket_timeout=2,
            decode_responses=True,
        )
        # Test connection
        client.ping()
        _redis_client = client
        log.info("Redis rate limiter connected")
        return _redis_client
    except Exception as exc:
        log.warning("Redis unavailable, using in-memory fallback: %s", exc)
        _redis_client = None
        _redis_failed_at = now
        return None


def _client_ip(request: Request) -> str:
    """Get client IP with proper proxy header handling."""
    # Trust x-forwarded-for only from known proxies (localhost in dev)
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded and (request.client and request.client.host in {"127.0.0.1", "::1"} or settings.is_dev):
        return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


def _cleanup_memory_fallback(now: float) -> None:
    """Clean up old entries from in-memory store."""
    global _RATE_LIMIT_MEMORY
    
    # Remove expired entries
    cutoff = now - _RATE_WINDOW
    keys_to_remove = [
        k for k, v in _RATE_LIMIT_MEMORY.items()
        if not v or (v and v[-1] < cutoff)
    ]
    for k in keys_to_remove:
        _RATE_LIMIT_MEMORY.pop(k, None)
    
    # If still too many, remove oldest half
    if len(_RATE_LIMIT_MEMORY) > _RATE_LIMIT_MAX_ENTRIES:
        sorted_keys = sorted(
            _RATE_LIMIT_MEMORY.keys(), 
            key=lambda k: _RATE_LIMIT_MEMORY[k][-1] if _RATE_LIMIT_MEMORY[k] else 0
        )
        for k in sorted_keys[:len(sorted_keys)//2]:
            _RATE_LIMIT_MEMORY.pop(k, None)


def check_rate(
    request: Request, 
    bucket: str, 
    limit: int = 40,
    window: int = _RATE_WINDOW,
) -> None:
    """
    Check rate limit for a request.
    
    Args:
        request: FastAPI request object
        bucket: Rate limit bucket name (e.g., "generate", "upload")
        limit: Maximum requests per window
        window: Time window in seconds
    """
    client_ip = _client_ip(request)
    key = f"ratelimit:{bucket}:{client_ip}"
    now = time.time()
    
    redis_client = _get_redis()
    
    if redis_client:
        # Use Redis sorted set for sliding window (atomic via MULTI pipeline)
        try:
            # Unique member per request so same-microsecond calls don't collide
            member = f"{now:.6f}:{uuid.uuid4().hex}"
            pipe = redis_client.pipeline(transaction=True)
            pipe.zremrangebyscore(key, 0, now - window)
            pipe.zadd(key, {member: now})
            pipe.zcard(key)
            pipe.expire(key, window + 1)
            results = pipe.execute()
            current = int(results[2])

            if current > limit:
                ttl = redis_client.ttl(key)
                raise HTTPException(
                    status_code=429,
                    detail="Too many requests. Try again later.",
                    headers={"Retry-After": str(max(1, ttl))},
                )
            return
        except HTTPException:
            raise
        except Exception as exc:
            log.warning("Redis rate limit error, falling back to memory: %s", exc)
            # Fall through to in-memory
    
    # In-memory fallback
    _cleanup_memory_fallback(now)
    
    stamps = [stamp for stamp in _RATE_LIMIT_MEMORY[key] if now - stamp < window]
    
    if len(stamps) >= limit:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Try again later.",
            headers={"Retry-After": str(window)},
        )
    
    stamps.append(now)
    _RATE_LIMIT_MEMORY[key] = stamps


def get_rate_limit_info(
    request: Request,
    bucket: str,
    limit: int = 40,
    window: int = _RATE_WINDOW,
) -> dict[str, Any]:
    """Get current rate limit status for a client."""
    client_ip = _client_ip(request)
    key = f"ratelimit:{bucket}:{client_ip}"
    now = time.time()

    redis_client = _get_redis()

    if redis_client:
        try:
            redis_client.zremrangebyscore(key, 0, now - window)
            current = redis_client.zcard(key)
            ttl = redis_client.ttl(key)
            return {
                "limit": limit,
                "remaining": max(0, limit - current),
                "reset": int(now + ttl) if ttl > 0 else int(now + window),
            }
        except Exception:
            pass

    # In-memory fallback
    stamps = [stamp for stamp in _RATE_LIMIT_MEMORY.get(key, []) if now - stamp < window]
    return {
        "limit": limit,
        "remaining": max(0, limit - len(stamps)),
        "reset": int(now + window),
    }