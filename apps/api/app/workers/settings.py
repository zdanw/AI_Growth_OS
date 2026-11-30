from arq.connections import RedisSettings

from app.config import get_settings


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    functions: list = []