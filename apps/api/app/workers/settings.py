from arq.connections import RedisSettings
from arq.cron import cron

from app.config import get_settings
from app.workers.tasks_crawl import crawl_job
from app.workers.tasks_diagnosis import diagnosis_job, diagnosis_lease_sweeper_job
from app.workers.tasks_retention import retention_cleanup_job
from app.workers.tasks_schedule import daily_incremental_sync
from app.workers.tasks_suggestion import manager_orchestration_job, suggestion_job
from app.workers.tasks_sync import sync_ga4_job, sync_gsc_job
from app.workers.tasks_value import process_value_recompute_job


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    functions: list = [
        sync_gsc_job,
        sync_ga4_job,
        crawl_job,
        process_value_recompute_job,
        daily_incremental_sync,
        retention_cleanup_job,
        diagnosis_job,
        diagnosis_lease_sweeper_job,
        suggestion_job,
        manager_orchestration_job,
    ]
    # Drain DB value_recompute_queue even if a sync kick was missed.
    cron_jobs = [
        cron(process_value_recompute_job, second={0, 20, 40}),
        # Daily incremental sync in each site's calendar timezone.
        cron(daily_incremental_sync, hour=5, minute=0),
        # Operational metadata retention (90d; audit 180d).
        cron(retention_cleanup_job, hour=4, minute=15),
        # Phase-2 diagnosis lease recovery / max_attempts dead-letter (60s).
        cron(diagnosis_lease_sweeper_job, second={0}),
    ]
