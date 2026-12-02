"""Login attempt throttling backed by Redis (best-effort, fail-open)."""

from __future__ import annotations

import logging

from app.config import get_settings

log = logging.getLogger("app.auth.throttle")


def _key(email: str, ip: str) -> str:
    return f"auth:login:fail:{email.strip().lower()}:{ip}"


def _client():
    import redis

    settings = get_settings()
    return redis.Redis.from_url(
        settings.redis_url,
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
    )


def is_login_blocked(email: str, ip: str) -> bool:
    """True when this email+IP exceeded the failure budget."""
    settings = get_settings()
    try:
        client = _client()
        try:
            raw = client.get(_key(email, ip))
        finally:
            client.close()
    except Exception as exc:  # noqa: BLE001 — Redis down must not block login
        log.debug("login_throttle_unavailable: %s", exc)
        return False
    return int(raw or 0) >= settings.login_max_failures


def record_login_failure(email: str, ip: str) -> None:
    settings = get_settings()
    try:
        client = _client()
        try:
            key = _key(email, ip)
            pipe = client.pipeline()
            pipe.incr(key)
            pipe.expire(key, settings.login_failure_window_seconds)
            pipe.execute()
        finally:
            client.close()
    except Exception as exc:  # noqa: BLE001
        log.debug("login_throttle_record_failed: %s", exc)


def clear_login_failures(email: str, ip: str) -> None:
    try:
        client = _client()
        try:
            client.delete(_key(email, ip))
        finally:
            client.close()
    except Exception as exc:  # noqa: BLE001
        log.debug("login_throttle_clear_failed: %s", exc)


__all__ = ["clear_login_failures", "is_login_blocked", "record_login_failure"]
