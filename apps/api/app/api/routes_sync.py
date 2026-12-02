from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.db import get_db
from app.models import Site, SyncJob, User
from app.schemas.sync import SyncJobCreate, SyncJobListResponse, SyncJobOut
from app.services.site_time import sync_window
from app.services.sync_lock import (
    SyncLockConflict,
    SyncLockError,
    acquire_sync_lock,
    release_sync_lock,
)
from app.workers.enqueue import enqueue_sync_job

router = APIRouter(prefix="/sites/{site_id}/sync/jobs", tags=["sync"])

DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200
DEFAULT_SYNC_WINDOW_DAYS = 28


def _get_site_or_404(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)
    return site


def _default_sync_range(site: Site) -> tuple[date, date]:
    """Last 28 complete site-calendar days (yesterday inclusive)."""
    return sync_window(site.timezone, DEFAULT_SYNC_WINDOW_DAYS)


@router.post("", response_model=SyncJobOut, status_code=201)
async def create_sync_job(
    site_id: uuid.UUID,
    body: SyncJobCreate,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SyncJobOut:
    site = _get_site_or_404(db, site_id)
    try:
        job = acquire_sync_lock(db, site_id=site_id, source=body.source)
        db.commit()
        db.refresh(job)
    except SyncLockConflict as exc:
        db.rollback()
        raise api_error("conflict", str(exc), 409) from exc
    except SyncLockError as exc:
        db.rollback()
        raise api_error("validation_error", str(exc), 422) from exc

    start, end = _default_sync_range(site)
    try:
        await enqueue_sync_job(
            source=body.source,
            site_id=str(site_id),
            start_date=start,
            end_date=end,
            sync_job_id=str(job.id),
        )
    except Exception as exc:
        # Keep lock honest: if Redis/worker enqueue fails, fail the pending job.
        release_sync_lock(db, job, status="failed", error=f"enqueue failed: {exc}")
        db.commit()
        db.refresh(job)
        raise api_error(
            "validation_error",
            f"Sync job created but enqueue failed (is Redis/worker up?): {exc}",
            503,
        ) from exc
    return SyncJobOut.model_validate(job)


@router.get("", response_model=SyncJobListResponse)
def list_sync_jobs(
    site_id: uuid.UUID,
    limit: int = Query(default=DEFAULT_LIST_LIMIT),
    cursor: str | None = Query(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SyncJobListResponse:
    _get_site_or_404(db, site_id)
    if limit < 1 or limit > MAX_LIST_LIMIT:
        raise api_error(
            "validation_error",
            f"limit must be between 1 and {MAX_LIST_LIMIT}",
            422,
        )

    stmt = (
        select(SyncJob)
        .where(SyncJob.site_id == site_id)
        .order_by(SyncJob.created_at.desc(), SyncJob.id.desc())
    )
    if cursor is not None:
        try:
            cursor_id = uuid.UUID(cursor)
        except ValueError as exc:
            raise api_error("validation_error", "Invalid cursor", 422) from exc
        cursor_job = db.get(SyncJob, cursor_id)
        if cursor_job is None or cursor_job.site_id != site_id:
            raise api_error("validation_error", "Invalid cursor", 422)
        stmt = stmt.where(
            (SyncJob.created_at < cursor_job.created_at)
            | (
                (SyncJob.created_at == cursor_job.created_at)
                & (SyncJob.id < cursor_job.id)
            )
        )

    rows = list(db.scalars(stmt.limit(limit + 1)).all())
    next_cursor: str | None = None
    if len(rows) > limit:
        next_cursor = str(rows[limit - 1].id)
        rows = rows[:limit]
    return SyncJobListResponse(
        items=[SyncJobOut.model_validate(r) for r in rows],
        next_cursor=next_cursor,
    )


@router.get("/{job_id}", response_model=SyncJobOut)
def get_sync_job(
    site_id: uuid.UUID,
    job_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SyncJobOut:
    _get_site_or_404(db, site_id)
    job = db.get(SyncJob, job_id)
    if job is None or job.site_id != site_id:
        raise api_error("not_found", "Sync job not found", 404)
    return SyncJobOut.model_validate(job)
