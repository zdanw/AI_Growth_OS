"""Durable audit_events helpers (no site FK cascade)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditEvent


def record_audit_event(
    db: Session,
    *,
    action: str,
    actor_user_id: uuid.UUID | None = None,
    site_id_historical: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> AuditEvent:
    """Insert an audit row that survives site cascade deletes."""
    event = AuditEvent(
        id=uuid.uuid4(),
        action=action,
        actor_user_id=actor_user_id,
        site_id_historical=site_id_historical,
        payload=payload or {},
    )
    db.add(event)
    db.flush()
    return event


__all__ = ["record_audit_event"]
