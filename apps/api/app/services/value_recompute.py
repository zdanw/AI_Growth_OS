"""Mark site_value_head stale and enqueue/merge value_recompute_queue (Task 9)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SiteValueHead, ValueRecomputeQueue

_ACTIVE_LEASE = frozenset({"leased", "processing"})


def merge_key_for(site_id: uuid.UUID, channel: str, window_days: int) -> str:
    return f"{site_id}:{channel}:{window_days}"


def _as_trigger_list(trigger_refs: list[Any] | dict[str, Any]) -> list[Any]:
    if isinstance(trigger_refs, dict):
        return [trigger_refs]
    return list(trigger_refs)


def _union_triggers(existing: list[Any] | dict[str, Any], incoming: list[Any]) -> list[Any]:
    base = _as_trigger_list(existing)
    seen = {json_key(t) for t in base}
    out = list(base)
    for item in incoming:
        key = json_key(item)
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def json_key(value: Any) -> str:
    import json

    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def mark_stale_and_enqueue(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str,
    window_days: int,
    reason_codes: list[str],
    trigger_refs: list[Any] | dict[str, Any],
    blocking_ga4_outbox_ids: list[uuid.UUID] | None = None,
    stale_reason: str | None = None,
) -> ValueRecomputeQueue:
    """Same-transaction: head.is_stale=true + insert/merge value_recompute_queue.

    Merge key: (site_id, channel, window_days).
    - pending: union reason_codes / trigger_refs / blockers; payload_version++
    - leased/processing: do not mutate leased payload; enqueue successor pending
    """
    now = datetime.now(timezone.utc)
    blockers = list(blocking_ga4_outbox_ids or [])
    incoming_triggers = _as_trigger_list(trigger_refs)
    key = merge_key_for(site_id, channel, window_days)

    head = db.scalar(
        select(SiteValueHead)
        .where(
            SiteValueHead.site_id == site_id,
            SiteValueHead.channel == channel,
            SiteValueHead.window_days == window_days,
        )
        .with_for_update()
    )
    if head is not None:
        head.is_stale = True
        if stale_reason is not None:
            head.stale_reason = stale_reason
        head.updated_at = now

    pending = db.scalar(
        select(ValueRecomputeQueue)
        .where(
            ValueRecomputeQueue.site_id == site_id,
            ValueRecomputeQueue.channel == channel,
            ValueRecomputeQueue.window_days == window_days,
            ValueRecomputeQueue.status == "pending",
        )
        .with_for_update()
        .order_by(ValueRecomputeQueue.created_at.asc())
    )
    if pending is not None:
        pending.reason_codes = sorted(set(pending.reason_codes) | set(reason_codes))
        pending.trigger_refs = _union_triggers(pending.trigger_refs, incoming_triggers)
        pending.blocking_ga4_outbox_ids = sorted(
            set(pending.blocking_ga4_outbox_ids or []) | set(blockers),
            key=str,
        )
        pending.payload_version = int(pending.payload_version) + 1
        pending.updated_at = now
        db.flush()
        return pending

    active = db.scalar(
        select(ValueRecomputeQueue)
        .where(
            ValueRecomputeQueue.site_id == site_id,
            ValueRecomputeQueue.channel == channel,
            ValueRecomputeQueue.window_days == window_days,
            ValueRecomputeQueue.status.in_(list(_ACTIVE_LEASE)),
        )
        .with_for_update()
        .order_by(ValueRecomputeQueue.created_at.desc())
    )

    successor = ValueRecomputeQueue(
        id=uuid.uuid4(),
        site_id=site_id,
        channel=channel,
        window_days=window_days,
        reason_codes=sorted(set(reason_codes)),
        trigger_refs=incoming_triggers,
        blocking_ga4_outbox_ids=blockers,
        merge_key=key,
        payload_version=1,
        status="pending",
        attempt_count=0,
        max_attempts=8,
        updated_at=now,
    )
    db.add(successor)
    db.flush()

    if active is not None:
        # Supersede only after successor is enqueued (same transaction).
        active.status = "superseded"
        active.successor_queue_id = successor.id
        active.updated_at = now
        db.flush()

    return successor
