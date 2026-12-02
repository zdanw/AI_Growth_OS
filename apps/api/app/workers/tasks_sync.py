"""Sync worker entrypoints: lock boundary + GSC/GA4 sync (Tasks 9–11)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date
from typing import Any, TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session_factory
from app.models import SyncJob
from app.services.google_ga4 import sync_ga4_site
from app.services.google_gsc import sync_gsc_site
from app.services.sync_lock import (
    SyncLockConflict,
    acquire_sync_lock,
    mark_sync_running,
    release_sync_lock,
)
from app.workers.site_guard import deleted_site_noop, lock_site_or_none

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


def _claim_or_acquire_job(
    lock_db: Session,
    *,
    site_id: uuid.UUID,
    source: str,
    batch_id: uuid.UUID,
    sync_job_id: uuid.UUID | None,
) -> SyncJob:
    """Use API-created pending job when present; otherwise acquire a new lock."""
    if sync_job_id is not None:
        job = lock_db.get(SyncJob, sync_job_id)
        if (
            job is not None
            and job.site_id == site_id
            and job.source == source
            and job.status in {"pending", "running"}
        ):
            mark_sync_running(lock_db, job, sync_batch_id=batch_id)
            return job
    job = acquire_sync_lock(
        lock_db, site_id=site_id, source=source, sync_batch_id=batch_id
    )
    mark_sync_running(lock_db, job, sync_batch_id=batch_id)
    return job


def sync_gsc_for_site(
    db: Session | None = None,
    *,
    site_id: uuid.UUID,
    start_date: date,
    end_date: date,
    session_factory: Any | None = None,
    sync_job_id: uuid.UUID | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Run GSC sync under site+gsc lock without holding the lock txn across HTTP.

    When ``session_factory`` is provided (worker path): commit lock acquire, run
    ``sync_gsc_site(session_factory=...)`` (HTTP outside write txn), then release.
    When only ``db`` is provided (tests): lock + sync share the caller session.
    """
    batch_id = kwargs.pop("sync_batch_id", None) or uuid.uuid4()
    factory = session_factory

    if factory is not None:
        with factory() as lock_db:
            with lock_db.begin():
                # Hold site row lock across lock acquire so delete_site cannot
                # race between site_missing and sync_jobs insert.
                if lock_site_or_none(lock_db, site_id) is None:
                    return {
                        **deleted_site_noop(site_id),
                        "sync_batch_id": str(batch_id),
                    }
                try:
                    job = _claim_or_acquire_job(
                        lock_db,
                        site_id=site_id,
                        source="gsc",
                        batch_id=batch_id,
                        sync_job_id=sync_job_id,
                    )
                except SyncLockConflict as exc:
                    # Scheduled runs skip while a user-triggered sync holds the lock.
                    return {
                        "status": "skipped",
                        "reason": "sync_locked",
                        "sync_batch_id": str(batch_id),
                        "detail": str(exc),
                    }
                job_id = job.id
                batch_id = job.sync_batch_id or batch_id
        try:
            result = sync_gsc_site(
                session_factory=factory,
                site_id=site_id,
                start_date=start_date,
                end_date=end_date,
                sync_batch_id=batch_id,
                **kwargs,
            )
        except Exception as exc:
            with factory() as fail_db:
                with fail_db.begin():
                    job = fail_db.get(SyncJob, job_id)
                    if job is not None and job.status in {"pending", "running"}:
                        release_sync_lock(
                            fail_db, job, status="failed", error=str(exc)
                        )
            raise
        with factory() as done_db:
            with done_db.begin():
                job = done_db.get(SyncJob, job_id)
                if job is None:
                    job = done_db.scalar(
                        select(SyncJob).where(SyncJob.id == job_id)
                    )
                if job is not None and job.status in {"pending", "running"}:
                    release_sync_lock(done_db, job, status="complete")
        return result

    if db is None:
        raise ValueError("db or session_factory is required")

    if lock_site_or_none(db, site_id) is None:
        return {**deleted_site_noop(site_id), "sync_batch_id": str(batch_id)}

    def _work(session: Session, sync_batch_id: uuid.UUID) -> dict[str, Any]:
        return sync_gsc_site(
            session,
            site_id=site_id,
            start_date=start_date,
            end_date=end_date,
            sync_batch_id=sync_batch_id,
            **kwargs,
        )

    return run_with_sync_lock(
        db,
        site_id=site_id,
        source="gsc",
        sync_batch_id=batch_id,
        work=_work,
    )


async def sync_gsc_job(
    ctx: dict[str, Any],
    site_id: str,
    start_date: str,
    end_date: str,
    sync_job_id: str | None = None,
) -> dict[str, Any]:
    """ARQ entry: lock, HTTP fetch outside txn, short apply txn."""
    from app.workers.enqueue import enqueue_value_recompute_kick

    factory = get_session_factory()
    sid = uuid.UUID(site_id)
    existing = uuid.UUID(sync_job_id) if sync_job_id else None
    result = sync_gsc_for_site(
        session_factory=factory,
        site_id=sid,
        start_date=date.fromisoformat(start_date),
        end_date=date.fromisoformat(end_date),
        sync_job_id=existing,
    )
    if result.get("reason") == "site_deleted":
        return result
    if result.get("reason") == "sync_locked":
        return result
    try:
        await enqueue_value_recompute_kick()
    except Exception:
        # Sync data is already committed; value kick is best-effort.
        pass
    return {
        "sync_batch_id": str(result["sync_batch_id"]),
        "site_id": site_id,
        "coverage": result.get("coverage", []),
    }


def sync_ga4_for_site(
    db: Session | None = None,
    *,
    site_id: uuid.UUID,
    start_date: date,
    end_date: date,
    session_factory: Any | None = None,
    sync_job_id: uuid.UUID | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Run GA4 sync under site+ga4 lock without holding the lock txn across HTTP."""
    batch_id = kwargs.pop("sync_batch_id", None) or uuid.uuid4()
    factory = session_factory

    if factory is not None:
        with factory() as lock_db:
            with lock_db.begin():
                if lock_site_or_none(lock_db, site_id) is None:
                    return {
                        **deleted_site_noop(site_id),
                        "sync_batch_id": str(batch_id),
                    }
                try:
                    job = _claim_or_acquire_job(
                        lock_db,
                        site_id=site_id,
                        source="ga4",
                        batch_id=batch_id,
                        sync_job_id=sync_job_id,
                    )
                except SyncLockConflict as exc:
                    return {
                        "status": "skipped",
                        "reason": "sync_locked",
                        "sync_batch_id": str(batch_id),
                        "detail": str(exc),
                    }
                job_id = job.id
                batch_id = job.sync_batch_id or batch_id
        try:
            result = sync_ga4_site(
                session_factory=factory,
                site_id=site_id,
                start_date=start_date,
                end_date=end_date,
                sync_batch_id=batch_id,
                **kwargs,
            )
        except Exception as exc:
            with factory() as fail_db:
                with fail_db.begin():
                    job = fail_db.get(SyncJob, job_id)
                    if job is not None and job.status in {"pending", "running"}:
                        release_sync_lock(
                            fail_db, job, status="failed", error=str(exc)
                        )
            raise
        with factory() as done_db:
            with done_db.begin():
                job = done_db.get(SyncJob, job_id)
                if job is None:
                    job = done_db.scalar(
                        select(SyncJob).where(SyncJob.id == job_id)
                    )
                if job is not None and job.status in {"pending", "running"}:
                    release_sync_lock(done_db, job, status="complete")
        return result

    if db is None:
        raise ValueError("db or session_factory is required")

    if lock_site_or_none(db, site_id) is None:
        return {**deleted_site_noop(site_id), "sync_batch_id": str(batch_id)}

    def _work(session: Session, sync_batch_id: uuid.UUID) -> dict[str, Any]:
        return sync_ga4_site(
            session,
            site_id=site_id,
            start_date=start_date,
            end_date=end_date,
            sync_batch_id=sync_batch_id,
            **kwargs,
        )

    return run_with_sync_lock(
        db,
        site_id=site_id,
        source="ga4",
        sync_batch_id=batch_id,
        work=_work,
    )


async def sync_ga4_job(
    ctx: dict[str, Any],
    site_id: str,
    start_date: str,
    end_date: str,
    sync_job_id: str | None = None,
) -> dict[str, Any]:
    """ARQ entry: GA4 lock, HTTP fetch outside txn, short apply txn."""
    from app.workers.enqueue import enqueue_value_recompute_kick

    factory = get_session_factory()
    sid = uuid.UUID(site_id)
    existing = uuid.UUID(sync_job_id) if sync_job_id else None
    result = sync_ga4_for_site(
        session_factory=factory,
        site_id=sid,
        start_date=date.fromisoformat(start_date),
        end_date=date.fromisoformat(end_date),
        sync_job_id=existing,
    )
    if result.get("reason") == "site_deleted":
        return result
    if result.get("reason") == "sync_locked":
        return result
    try:
        await enqueue_value_recompute_kick()
    except Exception:
        pass
    return {
        "sync_batch_id": str(result["sync_batch_id"]),
        "site_id": site_id,
        "coverage": result.get("coverage", []),
        "binding_id": str(result.get("binding_id")),
    }


__all__ = [
    "SyncLockConflict",
    "run_with_sync_lock",
    "sync_gsc_for_site",
    "sync_gsc_job",
    "sync_ga4_for_site",
    "sync_ga4_job",
]
