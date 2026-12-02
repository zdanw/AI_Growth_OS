"""Scheduled jobs: daily incremental GSC/GA4 sync with retroactive re-fetch."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select

from app.db import get_session_factory
from app.models import Site
from app.services.site_time import sync_window
from app.workers.enqueue import enqueue_sync_job

log = logging.getLogger("app.workers.schedule")

# Re-fetch the last N days every run: GSC/GA4 data arrives late / gets revised.
INCREMENTAL_LOOKBACK_DAYS = 3
SYNC_SOURCES = ("gsc", "ga4")


async def daily_incremental_sync(ctx: dict[str, Any]) -> dict[str, Any]:
    """Enqueue a small site-local window for every site and source.

    Running through the queue (not inline) keeps each source under its own
    site+source lock; a busy site simply skips until the next run.
    """
    factory = get_session_factory()
    with factory() as db:
        sites = list(db.execute(select(Site.id, Site.timezone)).all())

    enqueued = 0
    failed = 0
    for site_id, tz_name in sites:
        start, end = sync_window(tz_name, INCREMENTAL_LOOKBACK_DAYS)
        for source in SYNC_SOURCES:
            try:
                await enqueue_sync_job(
                    source=source,
                    site_id=str(site_id),
                    start_date=start,
                    end_date=end,
                )
                enqueued += 1
            except Exception as exc:  # noqa: BLE001 — one site must not stop the run
                failed += 1
                log.warning(
                    "daily_sync_enqueue_failed site=%s source=%s error=%s",
                    site_id,
                    source,
                    exc,
                )

    log.info(
        "daily_incremental_sync sites=%d enqueued=%d failed=%d",
        len(sites),
        enqueued,
        failed,
    )
    return {
        "sites": len(sites),
        "enqueued": enqueued,
        "failed": failed,
        "lookback_days": INCREMENTAL_LOOKBACK_DAYS,
    }


__all__ = ["INCREMENTAL_LOOKBACK_DAYS", "daily_incremental_sync"]
