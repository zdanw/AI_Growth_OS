"""DB-backed sync job lock via sync_jobs partial unique index (Task 9).

Lease / TTL
-----------
``sync_jobs`` has no ``lease_until`` column (frozen data dictionary). Active
locks (``pending`` / ``running``) are heartbeated via ``updated_at``. If a
worker crashes without releasing, ``acquire_sync_lock`` reaps jobs whose
``updated_at`` is older than the lease TTL and then inserts a new lock.

Default lease TTL: **30 minutes** (allowed range guidance: 15–60 minutes).
Callers may pass a shorter ``lease`` for tests.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import SyncJob

_ACTIVE = frozenset({"pending", "running"})
_TERMINAL = frozenset({"complete", "failed", "cancelled"})

# Default sync-lock lease / heartbeat TTL (15–60 min guidance; 30 min default).
DEFAULT_SYNC_LOCK_LEASE = timedelta(minutes=30)


class SyncLockError(ValueError):
    """Invalid sync lock transition."""


class SyncLockConflict(SyncLockError):
    """Another pending/running sync_job already exists for site+source."""


def _reap_expired_locks(
    db: Session,
    *,
    site_id: uuid.UUID,
    source: str,
    now: datetime,
    lease: timedelta,
) -> list[SyncJob]:
    """Fail active locks whose updated_at heartbeat is older than ``lease``."""
    cutoff = now - lease
    expired = list(
        db.scalars(
            select(SyncJob)
            .where(
                SyncJob.site_id == site_id,
                SyncJob.source == source,
                SyncJob.status.in_(list(_ACTIVE)),
                SyncJob.updated_at < cutoff,
            )
            .with_for_update()
        ).all()
    )
    for job in expired:
        job.status = "failed"
        job.error = (
            f"sync lock lease expired (no heartbeat for >{int(lease.total_seconds())}s)"
        )
        job.updated_at = now
        job.completed_at = now
    if expired:
        db.flush()
    return expired


def acquire_sync_lock(
    db: Session,
    *,
    site_id: uuid.UUID,
    source: str,
    sync_batch_id: uuid.UUID | None = None,
    lease: timedelta | None = None,
) -> SyncJob:
    """Insert a pending sync_jobs row; partial unique rejects concurrent active jobs.

    Expired active locks (``updated_at`` older than ``lease``, default
    :data:`DEFAULT_SYNC_LOCK_LEASE`) are reaped as ``failed`` before insert so a
    crashed worker does not block the site forever.
    """
    if source not in {"gsc", "ga4"}:
        raise SyncLockError(f"Unsupported sync source: {source!r}")

    now = datetime.now(timezone.utc)
    lease_ttl = DEFAULT_SYNC_LOCK_LEASE if lease is None else lease
    _reap_expired_locks(
        db, site_id=site_id, source=source, now=now, lease=lease_ttl
    )

    job = SyncJob(
        id=uuid.uuid4(),
        site_id=site_id,
        source=source,
        status="pending",
        sync_batch_id=sync_batch_id,
        updated_at=now,
    )
    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
    except IntegrityError as exc:
        raise SyncLockConflict(
            f"Active sync job already exists for site={site_id} source={source}"
        ) from exc
    return job


def mark_sync_running(
    db: Session,
    job: SyncJob,
    *,
    sync_batch_id: uuid.UUID,
) -> SyncJob:
    if job.status not in _ACTIVE:
        raise SyncLockError(f"Cannot mark running from status={job.status!r}")
    job.status = "running"
    job.sync_batch_id = sync_batch_id
    job.updated_at = datetime.now(timezone.utc)
    db.flush()
    return job


def touch_sync_lock(db: Session, job: SyncJob) -> SyncJob:
    """Heartbeat ``updated_at`` so long-running syncs do not expire mid-flight."""
    if job.status not in _ACTIVE:
        raise SyncLockError(f"Cannot touch lock in status={job.status!r}")
    job.updated_at = datetime.now(timezone.utc)
    db.flush()
    return job


def release_sync_lock(
    db: Session,
    job: SyncJob,
    *,
    status: str,
    error: str | None = None,
) -> SyncJob:
    if status not in _TERMINAL:
        raise SyncLockError(f"Invalid release status: {status!r}")
    if job.status not in _ACTIVE:
        raise SyncLockError(f"Cannot release job in status={job.status!r}")
    now = datetime.now(timezone.utc)
    job.status = status
    job.error = error
    job.updated_at = now
    job.completed_at = now
    db.flush()
    return job


__all__ = [
    "DEFAULT_SYNC_LOCK_LEASE",
    "SyncLockConflict",
    "SyncLockError",
    "acquire_sync_lock",
    "mark_sync_running",
    "release_sync_lock",
    "touch_sync_lock",
]
