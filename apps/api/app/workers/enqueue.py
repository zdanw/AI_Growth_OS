"""Enqueue ARQ jobs from the API process."""

from __future__ import annotations

from datetime import date

from arq import create_pool
from arq.connections import RedisSettings

from app.config import get_settings


async def _redis_pool():
    return await create_pool(RedisSettings.from_dsn(get_settings().redis_url))


async def enqueue_sync_job(
    *,
    source: str,
    site_id: str,
    start_date: date,
    end_date: date,
    sync_job_id: str | None = None,
) -> str:
    """Enqueue GSC/GA4 sync; returns ARQ job id.

    ``sync_job_id`` is optional: scheduled runs let the worker acquire the lock.
    """
    if source not in {"gsc", "ga4"}:
        raise ValueError(f"Unsupported sync source: {source!r}")
    function = "sync_gsc_job" if source == "gsc" else "sync_ga4_job"
    redis = await _redis_pool()
    try:
        job = await redis.enqueue_job(
            function,
            site_id,
            start_date.isoformat(),
            end_date.isoformat(),
            sync_job_id,
        )
        if job is None:
            raise RuntimeError("ARQ enqueue returned no job (duplicate job id?)")
        return job.job_id
    finally:
        await redis.aclose()


async def enqueue_crawl_job(*, job_id: str) -> str:
    """Enqueue a crawl job; returns ARQ job id."""
    redis = await _redis_pool()
    try:
        job = await redis.enqueue_job("crawl_job", job_id)
        if job is None:
            raise RuntimeError("ARQ enqueue returned no job (duplicate job id?)")
        return job.job_id
    finally:
        await redis.aclose()


async def enqueue_value_recompute_kick() -> str | None:
    """Ask the worker to lease one pending value_recompute_queue row."""
    redis = await _redis_pool()
    try:
        job = await redis.enqueue_job("process_value_recompute_job")
        return None if job is None else job.job_id
    finally:
        await redis.aclose()
