"""Authentication dependency.

Single-admin model: every authenticated user is the instance administrator.
There is no per-user ACL; site isolation is enforced by explicit site_id in
each route path + FK cascades, not by ownership rows. Do not add multi-tenant
permission checks here without a schema change (see README「单管理员模型」).
"""

from __future__ import annotations

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import api_error
from app.config import get_settings
from app.db import get_db, get_engine
from app.models import User
from app.security.jwt import decode_user_id

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise api_error("unauthorized", "Authentication required", 401)
    secret = get_settings().jwt_secret_key
    try:
        user_id = decode_user_id(credentials.credentials, secret)
    except jwt.PyJWTError:
        raise api_error("unauthorized", "Invalid or expired token", 401) from None

    user = db.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active:
        raise api_error("unauthorized", "Invalid or expired token", 401)
    return user


def get_llm_provider():
    """Build the DeepSeek provider from settings (PG-authoritative ledger).

    Tests override via app.dependency_overrides[get_llm_provider].
    """
    import redis as redis_lib

    from app.db import get_session_factory
    from app.llm import DeepSeekLLMProvider
    from app.llm.usage_limits import PostgresReservationLedger, PostgresUsageSink
    from app.services.audit import record_audit_event

    settings = get_settings()

    engine = get_engine()

    class _DbAuditSink:
        """Provider audit events → durable audit_events (own short transaction)."""

        def record(self, action, *, site_id=None, payload=None):  # noqa: ANN001
            try:
                with get_session_factory()() as db:
                    record_audit_event(
                        db,
                        action=action,
                        site_id_historical=site_id,
                        payload=payload or {},
                    )
                    db.commit()
            except Exception:  # noqa: BLE001 — audit must not break LLM flow
                pass

    redis_client = None
    try:
        redis_client = redis_lib.Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
        )
    except Exception:  # noqa: BLE001
        redis_client = None

    return DeepSeekLLMProvider(
        api_key=settings.deepseek_api_key,
        base_url=settings.deepseek_base_url,
        chat_daily_limit=settings.llm_quota_chat_daily,
        suggestion_daily_limit=settings.llm_quota_suggestion_daily,
        pricing_version=settings.llm_pricing_version,
        redis_client=redis_client,
        ledger=PostgresReservationLedger(engine),
        usage_sink=PostgresUsageSink(engine),
        audit=_DbAuditSink(),
        # Reuse crawl fake-IP allowlist so local proxy DNS (e.g. 198.18/16) can reach DeepSeek.
        egress_ip_allowlist=frozenset(settings.crawl_ip_allowlist_entries),
        concurrency_per_site=settings.llm_concurrency_per_site,
        concurrency_global=settings.llm_concurrency_global,
    )