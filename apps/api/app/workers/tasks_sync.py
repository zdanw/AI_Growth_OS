"""Sync worker entrypoints that acquire the DB sync lock (Task 9 foundation).

GSC/GA4 fetch implementations live in later tasks; this module only exposes the
lock acquire / release boundary used by sync workers.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import TypeVar

from sqlalchemy.orm import Session

from app.services.sync_lock import (
    SyncLockConflict,
    acquire_sync_lock,
    mark_sync_running,
    release_sync_lock,
)

T = TypeVar("T")


def run_with_sync_lock(
    db: Session,
    *,
    site_id: uuid.UUID,
    source: str,
    sync_batch_id: uuid.UUID,
    work: Callable[[Session, uuid.UUID], T],
) -> T:
    """Acquire site+source lock, run ``work``, release complete/failed."""
    job = acquire_sync_lock(
        db, site_id=site_id, source=source, sync_batch_id=sync_batch_id
    )
    mark_sync_running(db, job, sync_batch_id=sync_batch_id)
    try:
        result = work(db, sync_batch_id)
    except Exception as exc:
        release_sync_lock(db, job, status="failed", error=str(exc))
        raise
    release_sync_lock(db, job, status="complete")
    return result


__all__ = [
    "SyncLockConflict",
    "run_with_sync_lock",
]
