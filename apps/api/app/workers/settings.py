from arq.connections import RedisSettings

from app.config import get_settings
from app.workers.tasks_crawl import crawl_job
from app.workers.tasks_sync import sync_ga4_job, sync_gsc_job
from app.workers.tasks_value import process_value_recompute_job


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    functions: list = [
        sync_gsc_job,
        sync_ga4_job,
        crawl_job,
        process_value_recompute_job,
    ]
