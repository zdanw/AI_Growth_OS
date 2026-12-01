from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.db import get_db
from app.models import CrawlJob, Site, User
from app.schemas.sync import CrawlJobCreate, CrawlJobListResponse, CrawlJobOut

router = APIRouter(prefix="/sites/{site_id}/crawl/jobs", tags=["crawl"])

DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200


def _get_site_or_404(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)
    return site


@router.post("", response_model=CrawlJobOut, status_code=201)
def create_crawl_job(
    site_id: uuid.UUID,
    body: CrawlJobCreate,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CrawlJobOut:
    """Crawl trigger worker is incomplete — refuse fake success (OpenAPI gap)."""
    _get_site_or_404(db, site_id)
    _ = body
    raise api_error(
        "not_implemented",
        "Crawl job trigger is not available yet (worker incomplete)",
        501,
    )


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
