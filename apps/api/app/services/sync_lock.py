"""DB-backed sync job lock via sync_jobs partial unique index (Task 9)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import SyncJob

_ACTIVE = frozenset({"pending", "running"})
_TERMINAL = frozenset({"complete", "failed", "cancelled"})


class SyncLockError(ValueError):
    """Invalid sync lock transition."""


class SyncLockConflict(SyncLockError):
    """Another pending/running sync_job already exists for site+source."""


def acquire_sync_lock(
    db: Session,
    *,
    site_id: uuid.UUID,
    source: str,
    sync_batch_id: uuid.UUID | None = None,
) -> SyncJob:
    """Insert a pending sync_jobs row; partial unique rejects concurrent active jobs."""
    if source not in {"gsc", "ga4"}:
        raise SyncLockError(f"Unsupported sync source: {source!r}")

    job = SyncJob(
        id=uuid.uuid4(),
        site_id=site_id,
        source=source,
        status="pending",
        sync_batch_id=sync_batch_id,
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
