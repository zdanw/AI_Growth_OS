"""Chat sessions + SSE message endpoints (OPENAPI_PHASE2 §3/§4, frozen)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from zoneinfo import ZoneInfo

from app.api.deps import get_current_user, get_llm_provider
from app.api.errors import api_error
from app.api.rate_limit import CHAT_MESSAGES_PER_USER_PER_MINUTE, check_rate_limit
from app.db import get_db
from app.llm import (
    DeepSeekLLMProvider,
    LLMConcurrencyExceeded,
    LLMEgressBlocked,
    LLMQuotaExceeded,
    LLMRequestConflict,
    LLMRequestInProgress,
    LLMResultExpired,
    LLMUnavailable,
)
from app.models import BusinessProfile, ChatMessage, ChatSession, Site, User
from app.services.chat_context import (
    assemble_chat_context,
    estimate_tokens,
    is_lpv_dependent_question,
    load_site_context_parts,
)
from app.services.chat_verify import parse_model_output, verify_claims

router = APIRouter(prefix="/sites/{site_id}", tags=["chat"])

SHANGHAI = ZoneInfo("Asia/Shanghai")
DELTA_CHUNK_CHARS = 120
HEARTBEAT_SECONDS = 15.0
MAX_CURRENT_MESSAGE_TOKENS = 4000


class ChatSessionCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ChatMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=16000)
    client_request_id: uuid.UUID


class ChatSessionOut(BaseModel):
    session_id: uuid.UUID
    site_id: uuid.UUID
    title: str | None
    created_at: datetime
    last_message_at: datetime | None


class ChatSessionListOut(BaseModel):
    site_id: uuid.UUID
    items: list[ChatSessionOut]
    next_cursor: str | None


class MessageOut(BaseModel):
    seq: int
    role: str
    content: str | None
    claims: list[dict[str, Any]] | None = None
    citations: list[dict[str, Any]] | None = None
    verify_status: str | None = None
    created_at: datetime
    site_id: uuid.UUID


class MessageListOut(BaseModel):
    site_id: uuid.UUID
    session_id: uuid.UUID
    items: list[MessageOut]


class ChatSessionCreatedOut(BaseModel):
    session_id: uuid.UUID
    site_id: uuid.UUID


def _get_site_or_404(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)
    return site


def _get_session_or_404(db: Session, site_id: uuid.UUID, session_id: uuid.UUID) -> ChatSession:
    session = db.get(ChatSession, session_id)
    if session is None or session.site_id != site_id:
        raise api_error("not_found", "Chat session not found", 404)
    return session


def _quota_reset_at() -> str:
    now_sh = datetime.now(tz=SHANGHAI)
    next_midnight = (now_sh + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return next_midnight.isoformat()


def _raise_llm_http_error(exc: Exception) -> None:
    if isinstance(exc, LLMQuotaExceeded):
        raise HTTPException(
            status_code=429,
            detail={
                "error": {
                    "code": "llm_quota_exceeded",
                    "message": "LLM daily quota exceeded",
                    "reset_at": _quota_reset_at(),
                }
            },
        ) from exc
    if isinstance(exc, LLMConcurrencyExceeded):
        raise api_error("llm_concurrency_exceeded", "LLM concurrency limit reached", 429)
    if isinstance(exc, LLMRequestInProgress):
        raise api_error("llm_request_in_progress", "An identical request is in progress", 409)
    if isinstance(exc, LLMRequestConflict):
        raise api_error(
            "llm_request_conflict",
            "Same logical_request_id with different fingerprint; use a new client_request_id",
            409,
        )
    if isinstance(exc, LLMResultExpired):
        raise api_error(
            "llm_result_expired", "Original result no longer available", 409
        )
    if isinstance(exc, LLMEgressBlocked):
        # Fail-closed egress still surfaces as chat degradation (not a raw 500).
        raise api_error("llm_unavailable", "LLM provider unavailable", 503)
    raise api_error("llm_unavailable", "LLM provider unavailable", 503)


def _next_seq(db: Session, session_id: uuid.UUID) -> int:
    current_max = db.scalar(
        select(func.max(ChatMessage.seq)).where(ChatMessage.session_id == session_id)
    )
    return (current_max or 0) + 1


def _insert_user_message(
    db: Session,
    *,
    session: ChatSession,
    content: str,
    client_request_id: uuid.UUID,
) -> ChatMessage:
    """Insert user placeholder with fresh logical_request_id (frozen §4 mapping).

    UK conflict → returns the existing row (idempotent reuse).
    """
    for _attempt in range(3):
        try:
            existing = db.scalar(
                select(ChatMessage).where(
                    ChatMessage.site_id == session.site_id,
                    ChatMessage.session_id == session.id,
                    ChatMessage.client_request_id == client_request_id,
                )
            )
            if existing is not None:
                return existing
            message = ChatMessage(
                session_id=session.id,
                site_id=session.site_id,
                seq=_next_seq(db, session.id),
                role="user",
                content=content,
                client_request_id=client_request_id,
                logical_request_id=uuid.uuid4(),
            )
            db.add(message)
            db.commit()
            db.refresh(message)
            return message
        except IntegrityError:
            db.rollback()
    # Final deterministic read after retries.
    existing = db.scalar(
        select(ChatMessage).where(
            ChatMessage.site_id == session.site_id,
            ChatMessage.session_id == session.id,
            ChatMessage.client_request_id == client_request_id,
        )
    )
    if existing is None:
        raise api_error("internal_error", "Failed to persist message", 500)
    return existing


def _persist_assistant_message(
    db: Session,
    *,
    session: ChatSession,
    user_message: ChatMessage,
    answer: str,
    claims: list[dict[str, Any]],
    verify_status: str | None,
    context_fingerprint: str,
) -> ChatMessage:
    for _attempt in range(3):
        try:
            citations = [
                ref
                for claim in claims
                for ref in (claim.get("evidence_refs") or [])
                if isinstance(ref, dict)
            ]
            message = ChatMessage(
                session_id=session.id,
                site_id=session.site_id,
                seq=_next_seq(db, session.id),
                role="assistant",
                content=answer,
                claims_json={"claims": claims} if claims else None,
                citations=citations or None,
                verify_status=verify_status,
                context_fingerprint=context_fingerprint,
                logical_request_id=user_message.logical_request_id,
            )
            db.add(message)
            session.last_message_at = message.created_at
            db.commit()
            db.refresh(message)
            return message
        except IntegrityError:
            db.rollback()
    raise api_error("internal_error", "Failed to persist assistant message", 500)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _chunk_text(text: str, size: int = DELTA_CHUNK_CHARS) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


def _event_stream(
    events: list[tuple[str, dict[str, Any]]],
    *,
    clock: Any = None,
) -> Iterator[str]:
    import time as _time

    now = clock or _time.monotonic
    last = now()
    for event, data in events:
        current = now()
        if current - last >= HEARTBEAT_SECONDS:
            yield _sse("heartbeat", {})
            last = now()
        yield _sse(event, data)
        last = now()


def _replay_events(
    *,
    session: ChatSession,
    assistant: ChatMessage,
) -> list[tuple[str, dict[str, Any]]]:
    claims_payload: list[dict[str, Any]] = []
    if assistant.claims_json:
        claims_payload = list((assistant.claims_json or {}).get("claims") or [])
    events: list[tuple[str, dict[str, Any]]] = [
        (
            "message_start",
            {
                "message_id": str(assistant.id),
                "session_id": str(session.id),
                "site_id": str(session.site_id),
            },
        )
    ]
    for chunk in _chunk_text(assistant.content or ""):
        events.append(("delta", {"text": chunk}))
    events.append(
        (
            "claims",
            {"claims": claims_payload, "verify_status": assistant.verify_status},
        )
    )
    events.append(
        (
            "done",
            {"seq": assistant.seq, "verify_status": assistant.verify_status},
        )
    )
    return events


@router.post("/chat/sessions", response_model=ChatSessionCreatedOut, status_code=201)
def create_chat_session(
    site_id: uuid.UUID,
    body: ChatSessionCreate | None = None,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionCreatedOut:
    _get_site_or_404(db, site_id)
    session = ChatSession(
        site_id=site_id,
        user_id=_current_user.id,
        title=body.title if body else None,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return ChatSessionCreatedOut(session_id=session.id, site_id=site_id)


@router.get("/chat/sessions", response_model=ChatSessionListOut)
def list_chat_sessions(
    site_id: uuid.UUID,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionListOut:
    _get_site_or_404(db, site_id)
    stmt = (
        select(ChatSession)
        .where(ChatSession.site_id == site_id)
        .order_by(ChatSession.created_at.desc(), ChatSession.id.desc())
        .limit(limit + 1)
    )
    if cursor is not None:
        try:
            cursor_uuid = uuid.UUID(cursor)
        except ValueError as exc:
            raise api_error("validation_error", "Invalid cursor", 422) from exc
        cursor_session = db.get(ChatSession, cursor_uuid)
        if cursor_session is None or cursor_session.site_id != site_id:
            raise api_error("validation_error", "Invalid cursor", 422)
        stmt = stmt.where(
            tuple_(ChatSession.created_at, ChatSession.id)
            < tuple_(cursor_session.created_at, cursor_session.id)
        )
    rows = list(db.scalars(stmt).all())
    next_cursor: str | None = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = str(rows[-1].id)
    return ChatSessionListOut(
        site_id=site_id,
        items=[
            ChatSessionOut(
                session_id=s.id,
                site_id=s.site_id,
                title=s.title,
                created_at=s.created_at,
                last_message_at=s.last_message_at,
            )
            for s in rows
        ],
        next_cursor=next_cursor,
    )


@router.get("/chat/sessions/{session_id}/messages", response_model=MessageListOut)
def list_chat_messages(
    site_id: uuid.UUID,
    session_id: uuid.UUID,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageListOut:
    _get_site_or_404(db, site_id)
    _get_session_or_404(db, site_id, session_id)
    rows = list(
        db.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.session_id == session_id,
                ChatMessage.seq > after_seq,
            )
            .order_by(ChatMessage.seq.asc())
            .limit(limit)
        ).all()
    )
    return MessageListOut(
        site_id=site_id,
        session_id=session_id,
        items=[
            MessageOut(
                seq=m.seq,
                role=m.role,
                content=m.content,
                claims=((m.claims_json or {}).get("claims") if m.claims_json else None),
                citations=m.citations,
                verify_status=m.verify_status,
                created_at=m.created_at,
                site_id=site_id,
            )
            for m in rows
        ],
    )


@router.post("/chat/sessions/{session_id}/messages")
def post_chat_message(
    site_id: uuid.UUID,
    session_id: uuid.UUID,
    body: ChatMessageCreate,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: DeepSeekLLMProvider = Depends(get_llm_provider),
) -> StreamingResponse:
    _get_site_or_404(db, site_id)
    session = _get_session_or_404(db, site_id, session_id)

    check_rate_limit(
        "chat_messages",
        str(_current_user.id),
        limit=CHAT_MESSAGES_PER_USER_PER_MINUTE,
        window_seconds=60,
    )

    if estimate_tokens(body.content) > MAX_CURRENT_MESSAGE_TOKENS:
        raise api_error("context_too_large", "Message exceeds context budget", 422)

    # LPV fresh gate: 409 only for LPV-dependent rounds (frozen §5).
    parts = load_site_context_parts(db, site_id=site_id)
    if parts["lpv_stale"] and is_lpv_dependent_question(body.content):
        raise api_error("head_stale", "LPV head is stale; recompute required", 409)

    # Idempotency: assistant already persisted → replay without LLM call.
    # (assistant rows carry logical_request_id, not client_request_id — the
    # partial UK on (site, session, client_request_id) covers the user row.)
    user_existing = db.scalar(
        select(ChatMessage).where(
            ChatMessage.site_id == site_id,
            ChatMessage.session_id == session_id,
            ChatMessage.role == "user",
            ChatMessage.client_request_id == body.client_request_id,
        )
    )
    assistant_existing = None
    if user_existing is not None:
        assistant_existing = db.scalar(
            select(ChatMessage).where(
                ChatMessage.site_id == site_id,
                ChatMessage.session_id == session_id,
                ChatMessage.role == "assistant",
                ChatMessage.logical_request_id == user_existing.logical_request_id,
            )
        )
    if assistant_existing is not None:
        events = _replay_events(session=session, assistant=assistant_existing)
        return StreamingResponse(
            _event_stream(events), media_type="text/event-stream"
        )

    user_message = _insert_user_message(
        db,
        session=session,
        content=body.content,
        client_request_id=body.client_request_id,
    )

    # History excludes the placeholder rows of THIS client_request_id.
    placeholder_rows = list(
        db.scalars(
            select(ChatMessage).where(
                ChatMessage.session_id == session_id,
                ChatMessage.client_request_id == body.client_request_id,
            )
        ).all()
    )
    placeholder_ids = {row.id for row in placeholder_rows}
    all_rows = list(
        db.scalars(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.seq.asc())
        ).all()
    )
    history = [
        {"role": row.role, "content": row.content or ""}
        for row in all_rows
        if row.id not in placeholder_ids
    ][-12:]

    profile = db.scalar(
        select(BusinessProfile).where(BusinessProfile.site_id == site_id)
    )
    context = assemble_chat_context(
        db,
        site=session_site(db, site_id),
        profile=profile,
        user_message=body.content,
        history=history,
    )

    result = None
    try:
        result = provider.complete(
            site_id,
            "chat",
            user_message.logical_request_id,
            context.provider_messages(),
        )
    except (
        LLMQuotaExceeded,
        LLMConcurrencyExceeded,
        LLMRequestInProgress,
        LLMRequestConflict,
        LLMResultExpired,
        LLMUnavailable,
        LLMEgressBlocked,
    ) as exc:
        _raise_llm_http_error(exc)

    assert result is not None
    if result.status != "ok" or result.content is None:
        # Terminal failed/unknown duplicate (crash-recovery path).
        raise api_error("llm_unavailable", "LLM provider unavailable", 503)

    claims, answer, structured = parse_model_output(result.content)
    if structured and not claims:
        # Supported「数据不足」format: no claims → no verify badge (§3.2).
        verify_status = None
        annotated_claims: list[dict[str, Any]] = []
    else:
        verify_status, annotated_claims = verify_claims(
            db,
            claims,
            site_id=site_id,
            context_fingerprint=context.fingerprint,
            lpv_snapshot_id=context.lpv_snapshot_id,
        )

    assistant = _persist_assistant_message(
        db,
        session=session,
        user_message=user_message,
        answer=answer,
        claims=annotated_claims,
        verify_status=verify_status,
        context_fingerprint=context.fingerprint,
    )

    events = _replay_events(session=session, assistant=assistant)
    return StreamingResponse(_event_stream(events), media_type="text/event-stream")


def session_site(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    assert site is not None
    return site
