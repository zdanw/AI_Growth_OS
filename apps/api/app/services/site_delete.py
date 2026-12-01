"""Site deletion with durable audit and job serialization (Task 15)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import api_error
from app.models import CrawlJob, Site, SyncJob, ValueRecomputeQueue
from app.services.audit import record_audit_event

_ACTIVE_VALUE_QUEUE = frozenset({"pending", "leased", "processing"})


def delete_site(
    db: Session,
    *,
    site_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
) -> None:
    """Delete a site after audit; refuse while sync/crawl is running.

    OpenAPI: conflict with running job → 409 ``site_busy``.
    Pending sync/crawl jobs are cancelled; active value recompute rows superseded.
    Audit uses ``site_id_historical`` (no FK) so the row survives cascade delete.
    """
    site = db.scalar(select(Site).where(Site.id == site_id).with_for_update())
    if site is None:
        raise api_error("not_found", "Site not found", 404)

    now = datetime.now(timezone.utc)

    running_sync = db.scalar(
        select(SyncJob.id)
        .where(SyncJob.site_id == site_id, SyncJob.status == "running")
        .limit(1)
    )
    running_crawl = db.scalar(
        select(CrawlJob.id)
        .where(CrawlJob.site_id == site_id, CrawlJob.status == "running")
        .limit(1)
    )
    if running_sync is not None or running_crawl is not None:
        raise api_error(
            "site_busy",
            "Site has a running sync or crawl job",
            409,
        )

    cancelled_sync = 0
    for job in db.scalars(
        select(SyncJob)
        .where(SyncJob.site_id == site_id, SyncJob.status == "pending")
        .with_for_update()
    ).all():
        job.status = "cancelled"
        job.error = "site_deleted"
        job.updated_at = now
        job.completed_at = now
        cancelled_sync += 1

    cancelled_crawl = 0
    for job in db.scalars(
        select(CrawlJob)
        .where(CrawlJob.site_id == site_id, CrawlJob.status == "pending")
        .with_for_update()
    ).all():
        job.status = "cancelled"
        job.updated_at = now
        job.completed_at = now
        cancelled_crawl += 1

    superseded_value = 0
    for row in db.scalars(
        select(ValueRecomputeQueue)
        .where(
            ValueRecomputeQueue.site_id == site_id,
            ValueRecomputeQueue.status.in_(list(_ACTIVE_VALUE_QUEUE)),
        )
        .with_for_update()
    ).all():
        row.status = "superseded"
        row.last_error = "site_deleted"
        row.lease_token = None
        row.lease_owner = None
        row.lease_until = None
        row.updated_at = now
        row.completed_at = now
        superseded_value += 1

    db.flush()

    record_audit_event(
        db,
        action="site.delete",
        actor_user_id=actor_user_id,
        site_id_historical=site.id,
        payload={
            "site_id": str(site.id),
            "domain": site.domain,
            "name": site.name,
            "cancelled_sync_jobs": cancelled_sync,
            "cancelled_crawl_jobs": cancelled_crawl,
            "superseded_value_recompute": superseded_value,
        },
    )

    db.delete(site)
    db.flush()


__all__ = ["delete_site"]
