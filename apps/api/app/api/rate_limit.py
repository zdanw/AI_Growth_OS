"""API-layer protective rate limiting (OPENAPI_PHASE2 §6; Redis fail-open)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import HTTPException

from app.config import get_settings

log = logging.getLogger("app.rate_limit")

CHAT_MESSAGES_PER_USER_PER_MINUTE = 30
APPROVAL_PER_USER_PER_MINUTE = 60
DIAGNOSIS_RUNS_PER_SITE_PER_HOUR = 10
RULE_CONFIGS_PER_SITE_PER_HOUR = 20


def _client():
    import redis

    settings = get_settings()
    return redis.Redis.from_url(
        settings.redis_url,
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
    )


def _window_key(scope: str, subject: str, window_seconds: int, now: datetime) -> str:
    bucket = int(now.timestamp()) // window_seconds
    return f"rate:{scope}:{subject}:{bucket}"


def check_rate_limit(
    scope: str,
    subject: str,
    *,
    limit: int,
    window_seconds: int,
    redis_client=None,
    now: datetime | None = None,
) -> None:
    """Count this request against the window bucket; raise 429 when over limit.

    Redis unavailable → fail-open (OPENAPI §6: 不得误拒 LLM/业务调用).
    """
    current = now or datetime.now(tz=timezone.utc)
    key = _window_key(scope, subject, window_seconds, current)
    client = redis_client
    owns_client = False
    if client is None:
        try:
            client = _client()
            owns_client = True
        except Exception as exc:  # noqa: BLE001
            log.debug("rate_limit_redis_unavailable: %s", exc)
            return
    try:
        count = int(client.get(key) or 0)
        if count >= limit:
            retry_after = window_seconds - (int(current.timestamp()) % window_seconds)
            raise HTTPException(
                status_code=429,
                detail={
                    "error": {
                        "code": "rate_limited",
                        "message": "Too many requests",
                        "retry_after_seconds": max(retry_after, 1),
                    }
                },
            )
        pipe = client.pipeline()
        pipe.incr(key)
        pipe.expire(key, window_seconds)
        pipe.execute()
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 — fail-open
        log.debug("rate_limit_check_failed: %s", exc)
    finally:
        if owns_client:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass


__all__ = [
    "APPROVAL_PER_USER_PER_MINUTE",
    "CHAT_MESSAGES_PER_USER_PER_MINUTE",
    "DIAGNOSIS_RUNS_PER_SITE_PER_HOUR",
    "RULE_CONFIGS_PER_SITE_PER_HOUR",
    "check_rate_limit",
]
