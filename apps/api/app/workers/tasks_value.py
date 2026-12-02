"""Value Recompute worker: lease / blockers / LPV snapshot / manifest CAS (Task 13)."""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session_factory
from app.models import Ga4RecomputeOutbox, ValueRecomputeQueue
from app.services.page_value import (
    build_input_manifest,
    cas_clear_site_value_head,
    claim_manifest_on_head,
    recompute_page_values,
)
from app.services.site_time import site_yesterday
from app.workers.site_guard import lock_site_or_none

LEASE_SECONDS = 60
BLOCKER_RETRY_SECONDS = 5
# Drain up to N queued tasks per kick before yielding to the next cron tick.
DRAIN_MAX = 25
OUTBOX_TERMINAL = frozenset({"done", "superseded"})
OUTBOX_FATAL = frozenset({"dead", "failed"})
_LEASEABLE = frozenset({"pending", "leased", "processing"})

log = logging.getLogger("app.workers.value")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lock_value_queue(
    db: Session, queue_id: uuid.UUID
) -> ValueRecomputeQueue | None:
    """``SELECT … FOR UPDATE`` a value_recompute_queue row."""
    return db.scalar(
        select(ValueRecomputeQueue)
        .where(ValueRecomputeQueue.id == queue_id)
        .with_for_update()
    )


def _backoff_seconds(attempt_count: int) -> int:
    return min(300, 2 ** max(attempt_count, 0))


def queue_depth(db: Session, *, now: datetime | None = None) -> int:
    """Count rows currently eligible for leasing (pending or expired lease)."""
    ts = now or _now()
    expired = (
        ValueRecomputeQueue.status.in_(["leased", "processing"])
        & ValueRecomputeQueue.lease_until.is_not(None)
        & (ValueRecomputeQueue.lease_until < ts)
    )
    return int(
        db.scalar(
            select(func.count())
            .select_from(ValueRecomputeQueue)
            .where(
                or_(ValueRecomputeQueue.status == "pending", expired),
                or_(
                    ValueRecomputeQueue.next_attempt_at.is_(None),
                    ValueRecomputeQueue.next_attempt_at <= ts,
                ),
            )
        )
        or 0
    )


def blockers_state(
    db: Session, queue_row: ValueRecomputeQueue
) -> tuple[str, list[uuid.UUID]]:
    """Return ('ready'|'wait'|'fatal', blocking ids still relevant)."""
    ids = list(queue_row.blocking_ga4_outbox_ids or [])
    if not ids:
        return "ready", []
    rows = db.scalars(
        select(Ga4RecomputeOutbox).where(Ga4RecomputeOutbox.id.in_(ids))
    ).all()
    by_id = {r.id: r for r in rows}
    waiting: list[uuid.UUID] = []
    for oid in ids:
        row = by_id.get(oid)
        if row is None:
            # Missing outbox cannot be assumed done.
            waiting.append(oid)
            continue
        if row.status in OUTBOX_FATAL:
            return "fatal", [oid]
        if row.status not in OUTBOX_TERMINAL:
            waiting.append(oid)
    if waiting:
        return "wait", waiting
    return "ready", []


def lease_value_recompute(
    db: Session,
    *,
    owner: str,
    now: datetime | None = None,
    lease_seconds: int = LEASE_SECONDS,
) -> ValueRecomputeQueue | None:
    """Claim the next eligible value_recompute_queue row."""
    ts = now or _now()
    expired_lease = (
        ValueRecomputeQueue.status.in_(["leased", "processing"])
        & ValueRecomputeQueue.lease_until.is_not(None)
        & (ValueRecomputeQueue.lease_until < ts)
    )
    row = db.scalar(
        select(ValueRecomputeQueue)
        .where(
            or_(ValueRecomputeQueue.status == "pending", expired_lease),
            or_(
                ValueRecomputeQueue.next_attempt_at.is_(None),
                ValueRecomputeQueue.next_attempt_at <= ts,
            ),
        )
        .order_by(ValueRecomputeQueue.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if row is None:
        return None
    if row.status == "done":
        return None

    token = str(uuid.uuid4())
    if row.status in {"leased", "processing"}:
        row.attempt_count = int(row.attempt_count) + 1
    row.status = "leased"
    row.lease_token = token
    row.lease_owner = owner
    row.lease_until = ts + timedelta(seconds=lease_seconds)
    row.updated_at = ts
    db.flush()
    return row


def _release_wait(
    db: Session,
    row: ValueRecomputeQueue,
    *,
    reason: str,
    delay_seconds: int,
    now: datetime,
) -> None:
    row.status = "pending"
    row.lease_token = None
    row.lease_owner = None
    row.lease_until = None
    row.last_error = reason
    row.next_attempt_at = now + timedelta(seconds=delay_seconds)
    row.updated_at = now
    db.flush()


def _mark_failed(
    db: Session,
    row: ValueRecomputeQueue,
    *,
    error: str,
    now: datetime,
) -> None:
    row.attempt_count = int(row.attempt_count) + 1
    row.lease_token = None
    row.lease_owner = None
    row.lease_until = None
    row.last_error = error
    row.updated_at = now
    if row.attempt_count >= int(row.max_attempts):
        row.status = "dead"
        row.completed_at = now
    else:
        row.status = "pending"
        row.next_attempt_at = now + timedelta(
            seconds=_backoff_seconds(row.attempt_count)
        )
    db.flush()


def process_value_recompute(
    db: Session,
    *,
    queue_id: uuid.UUID,
    lease_token: str,
    owner: str,
    end_date: date | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Process a leased value recompute task through snapshot + head CAS."""
    ts = now or _now()
    # Peek site_id without holding the queue lock so we can take locks in
    # site → queue order (matches delete_site / sync workers; avoids deadlock).
    peek = db.get(ValueRecomputeQueue, queue_id)
    if peek is None:
        return {"status": "missing"}

    site = lock_site_or_none(db, peek.site_id)
    row = _lock_value_queue(db, queue_id)
    if row is None:
        return {"status": "missing"}
    if row.status == "done":
        return {"status": "done", "noop": True}
    if row.status == "superseded":
        return {"status": "superseded", "noop": True}
    if row.lease_token != lease_token or row.lease_owner != owner:
        return {"status": "lease_mismatch"}
    if row.status not in _LEASEABLE:
        return {"status": row.status, "noop": True}

    # Site deleted → no-op (do not recreate site / head).
    if site is None:
        row.status = "done"
        row.completed_at = ts
        row.updated_at = ts
        row.lease_token = None
        row.lease_owner = None
        row.lease_until = None
        row.last_error = "site_deleted"
        db.flush()
        return {"status": "done", "reason": "site_deleted"}

    payload_version = int(row.payload_version)
    row.status = "processing"
    row.updated_at = ts
    row.lease_until = ts + timedelta(seconds=LEASE_SECONDS)
    db.flush()

    state, waiting = blockers_state(db, row)
    if state == "wait":
        _release_wait(
            db,
            row,
            reason=f"waiting_ga4_outbox:{','.join(str(i) for i in waiting)}",
            delay_seconds=BLOCKER_RETRY_SECONDS,
            now=ts,
        )
        return {"status": "wait_blockers", "blocking": [str(i) for i in waiting]}
    if state == "fatal":
        _mark_failed(
            db,
            row,
            error=f"blocking_ga4_outbox_fatal:{','.join(str(i) for i in waiting)}",
            now=ts,
        )
        return {"status": "failed", "reason": "blocking_outbox_fatal"}

    from app.models import SiteValueHead

    head = db.scalar(
        select(SiteValueHead)
        .where(
            SiteValueHead.site_id == row.site_id,
            SiteValueHead.channel == row.channel,
            SiteValueHead.window_days == row.window_days,
        )
        .with_for_update()
    )
    if head is None:
        _mark_failed(db, row, error="missing_site_value_head", now=ts)
        return {"status": "failed", "reason": "missing_head"}

    observed_fp = head.expected_input_fingerprint
    end = end_date or site_yesterday(site.timezone)

    try:
        manifest = build_input_manifest(
            db,
            site_id=row.site_id,
            channel=row.channel,
            window_days=row.window_days,
            end_date=end,
        )
        claimed_fp = claim_manifest_on_head(
            db,
            site_id=row.site_id,
            channel=row.channel,
            window_days=row.window_days,
            observed_fingerprint=observed_fp,
            manifest=manifest,
        )
        if claimed_fp is None:
            _mark_failed(db, row, error="head_restaled_before_claim", now=ts)
            return {"status": "failed", "reason": "cas_claim_failed"}

        snapshot = recompute_page_values(
            db,
            site_id=row.site_id,
            channel=row.channel,
            window_days=row.window_days,
            end_date=end,
            manifest=manifest,
        )

        # Re-check lease + payload before CAS clear.
        db.refresh(row)
        if row.lease_token != lease_token or int(row.payload_version) != payload_version:
            _mark_failed(db, row, error="payload_or_lease_changed", now=ts)
            return {"status": "failed", "reason": "lease_or_payload_changed"}

        cleared = cas_clear_site_value_head(
            db,
            site_id=row.site_id,
            channel=row.channel,
            window_days=row.window_days,
            expected_input_fingerprint=claimed_fp,
            snapshot=snapshot,
            manifest=manifest,
        )
        if not cleared:
            _mark_failed(db, row, error="head_cas_clear_failed", now=ts)
            return {"status": "failed", "reason": "cas_clear_failed"}

        row.status = "done"
        row.completed_at = ts
        row.updated_at = ts
        row.lease_token = None
        row.lease_owner = None
        row.lease_until = None
        row.last_error = None
        row.next_attempt_at = None
        db.flush()
        return {
            "status": "done",
            "snapshot_id": str(snapshot.id),
            "input_fingerprint": snapshot.input_fingerprint,
        }
    except Exception as exc:  # noqa: BLE001 — worker boundary
        _mark_failed(db, row, error=str(exc), now=ts)
        return {"status": "failed", "error": str(exc)}


async def process_value_recompute_job(ctx: dict[str, Any]) -> dict[str, Any]:
    """ARQ entry: drain up to ``DRAIN_MAX`` leased tasks, then report depth."""
    owner = str(ctx.get("job_id") or f"worker:{uuid.uuid4()}")
    factory = get_session_factory()
    processed = 0

    for _ in range(DRAIN_MAX):
        with factory() as db:
            with db.begin():
                leased = lease_value_recompute(db, owner=owner)
                if leased is None:
                    depth = queue_depth(db)
                    log.info(
                        "value_recompute_idle processed=%d queue_depth=%d",
                        processed,
                        depth,
                    )
                    return {
                        "status": "idle",
                        "processed": processed,
                        "queue_depth": depth,
                    }
                queue_id = leased.id
                token = str(leased.lease_token)

        with factory() as db:
            with db.begin():
                result = process_value_recompute(
                    db, queue_id=queue_id, lease_token=token, owner=owner
                )
        processed += 1
        if result.get("status") == "failed":
            log.warning(
                "value_recompute_failed queue_id=%s reason=%s",
                queue_id,
                result.get("reason") or result.get("error"),
            )

    with factory() as db:
        depth = queue_depth(db)
    log.info("value_recompute_drained processed=%d queue_depth=%d", processed, depth)
    return {"status": "drained", "processed": processed, "queue_depth": depth}


__all__ = [
    "BLOCKER_RETRY_SECONDS",
    "DRAIN_MAX",
    "LEASE_SECONDS",
    "blockers_state",
    "lease_value_recompute",
    "process_value_recompute",
    "process_value_recompute_job",
    "queue_depth",
]
