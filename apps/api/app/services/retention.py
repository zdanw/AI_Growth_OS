"""Retention cleanup for operational tables (see docs/ops/backup-retention.md).

Task metadata keeps 90 days; security/failure audit keeps 180 days.
Application data (GSC/GA4 facts, snapshots, versions) is never deleted here.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    AuditEvent,
    CrawlJob,
    Ga4RecomputeOutbox,
    OAuthState,
    SyncJob,
    ValueRecomputeQueue,
)

AUDIT_RETENTION_DAYS = 180
CRAWL_TERMINAL = frozenset({"complete", "partial", "failed", "cancelled"})
SYNC_TERMINAL = frozenset({"complete", "failed"})
QUEUE_TERMINAL = frozenset({"done", "superseded", "dead"})
OUTBOX_TERMINAL = frozenset({"done", "superseded", "dead", "failed"})


def run_retention_cleanup(
    db: Session,
    *,
    now: datetime | None = None,
    retention_days: int | None = None,
) -> dict[str, Any]:
    """Delete terminal operational rows older than the retention window."""
    ts = now or datetime.now(timezone.utc)
    days = retention_days if retention_days is not None else get_settings().data_retention_days
    cutoff = ts - timedelta(days=days)
    audit_cutoff = ts - timedelta(days=max(days, AUDIT_RETENTION_DAYS))

    deleted: dict[str, int] = {}

    deleted["crawl_jobs"] = (
        db.execute(
            delete(CrawlJob).where(
                CrawlJob.status.in_(CRAWL_TERMINAL),
                CrawlJob.completed_at.is_not(None),
                CrawlJob.completed_at < cutoff,
            )
        ).rowcount
        or 0
    )
    deleted["sync_jobs"] = (
        db.execute(
            delete(SyncJob).where(
                SyncJob.status.in_(SYNC_TERMINAL),
                SyncJob.completed_at.is_not(None),
                SyncJob.completed_at < cutoff,
            )
        ).rowcount
        or 0
    )
    deleted["oauth_states"] = (
        db.execute(delete(OAuthState).where(OAuthState.expires_at < ts)).rowcount or 0
    )

    # Never delete a queue row another row still points at (successor FK RESTRICT).
    referenced_successors = select(ValueRecomputeQueue.successor_queue_id).where(
        ValueRecomputeQueue.successor_queue_id.is_not(None)
    )
    deleted["value_recompute_queue"] = (
        db.execute(
            delete(ValueRecomputeQueue).where(
                ValueRecomputeQueue.status.in_(QUEUE_TERMINAL),
                ValueRecomputeQueue.completed_at.is_not(None),
                ValueRecomputeQueue.completed_at < cutoff,
                ValueRecomputeQueue.id.not_in(referenced_successors),
            )
        ).rowcount
        or 0
    )

    # Skip outbox rows still referenced as blockers by any queue row.
    referenced_outbox = select(func.unnest(ValueRecomputeQueue.blocking_ga4_outbox_ids))
    deleted["ga4_recompute_outbox"] = (
        db.execute(
            delete(Ga4RecomputeOutbox).where(
                Ga4RecomputeOutbox.status.in_(OUTBOX_TERMINAL),
                Ga4RecomputeOutbox.completed_at.is_not(None),
                Ga4RecomputeOutbox.completed_at < cutoff,
                Ga4RecomputeOutbox.id.not_in(referenced_outbox),
            )
        ).rowcount
        or 0
    )

    deleted["audit_events"] = (
        db.execute(delete(AuditEvent).where(AuditEvent.created_at < audit_cutoff)).rowcount
        or 0
    )

    return {
        "deleted": deleted,
        "retention_days": days,
        "audit_retention_days": max(days, AUDIT_RETENTION_DAYS),
        "cutoff": cutoff.isoformat(),
    }


__all__ = ["AUDIT_RETENTION_DAYS", "run_retention_cleanup"]
