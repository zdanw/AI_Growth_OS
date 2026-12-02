from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.db import get_db
from app.models import CrawlJob, Site, User
from app.schemas.sync import CrawlJobCreate, CrawlJobListResponse, CrawlJobOut
from app.workers.enqueue import enqueue_crawl_job

router = APIRouter(prefix="/sites/{site_id}/crawl/jobs", tags=["crawl"])

DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200


def _get_site_or_404(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)
    return site


@router.post("", response_model=CrawlJobOut, status_code=201)
async def create_crawl_job(
    site_id: uuid.UUID,
    body: CrawlJobCreate,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CrawlJobOut:
    """Create a pending crawl job and enqueue it on the worker."""
    _get_site_or_404(db, site_id)
    job = CrawlJob(
        id=uuid.uuid4(),
        site_id=site_id,
        status="pending",
        url_limit=body.url_limit,
        robots_mode=body.robots_mode,
        max_redirects=body.max_redirects,
        stats_json={"queued_at": datetime.now(timezone.utc).isoformat()},
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    try:
        await enqueue_crawl_job(job_id=str(job.id))
    except Exception as exc:
        job.status = "failed"
        job.stats_json = {
            **dict(job.stats_json or {}),
            "enqueue_error": str(exc),
        }
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise api_error(
            "validation_error",
            f"Crawl job created but enqueue failed (is Redis/worker up?): {exc}",
            503,
        ) from exc
    return CrawlJobOut.model_validate(job)


@router.get("", response_model=CrawlJobListResponse)
def list_crawl_jobs(
    site_id: uuid.UUID,
    limit: int = Query(default=DEFAULT_LIST_LIMIT),
    cursor: str | None = Query(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CrawlJobListResponse:
    _get_site_or_404(db, site_id)
    if limit < 1 or limit > MAX_LIST_LIMIT:
        raise api_error(
            "validation_error",
            f"limit must be between 1 and {MAX_LIST_LIMIT}",
            422,
        )

    stmt = (
        select(CrawlJob)
        .where(CrawlJob.site_id == site_id)
        .order_by(CrawlJob.created_at.desc(), CrawlJob.id.desc())
    )
    if cursor is not None:
        try:
            cursor_id = uuid.UUID(cursor)
        except ValueError as exc:
            raise api_error("validation_error", "Invalid cursor", 422) from exc
        cursor_job = db.get(CrawlJob, cursor_id)
        if cursor_job is None or cursor_job.site_id != site_id:
            raise api_error("validation_error", "Invalid cursor", 422)
        stmt = stmt.where(
            (CrawlJob.created_at < cursor_job.created_at)
            | (
                (CrawlJob.created_at == cursor_job.created_at)
                & (CrawlJob.id < cursor_job.id)
            )
        )

    rows = list(db.scalars(stmt.limit(limit + 1)).all())
    next_cursor: str | None = None
    if len(rows) > limit:
        next_cursor = str(rows[limit - 1].id)
        rows = rows[:limit]
    return CrawlJobListResponse(
        items=[CrawlJobOut.model_validate(r) for r in rows],
        next_cursor=next_cursor,
    )
