"""Crawl worker entrypoints."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.db import get_session_factory
from app.models import CrawlJob, Site
from app.services.crawler import crawl_site
from app.workers.site_guard import deleted_site_noop, site_missing


def run_crawl_job(
    db: Session,
    *,
    job_id: uuid.UUID,
) -> dict[str, Any]:
    """Load crawl job + site; missing site → no-op (no recreate)."""
    job = db.get(CrawlJob, job_id)
    if job is None:
        return {"status": "missing", "job_id": str(job_id)}
    if site_missing(db, job.site_id):
        return deleted_site_noop(job.site_id)
    site = db.get(Site, job.site_id)
    if site is None:
        return deleted_site_noop(job.site_id)
    if job.status in {"complete", "partial", "failed", "cancelled"}:
        return {"status": "noop", "reason": "job_terminal", "job_id": str(job.id)}
    return crawl_site(db, job=job, site=site)


async def crawl_job(ctx: dict[str, Any], job_id: str) -> dict[str, Any]:
    """ARQ entry: crawl job with deleted-site no-op."""
    factory = get_session_factory()
    with factory() as db:
        return run_crawl_job(db, job_id=uuid.UUID(job_id))


__all__ = ["crawl_job", "run_crawl_job"]
