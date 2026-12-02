"""Scheduled retention cleanup."""

from __future__ import annotations

import logging
from typing import Any

from app.db import get_session_factory
from app.services.retention import run_retention_cleanup

log = logging.getLogger("app.workers.retention")


async def retention_cleanup_job(ctx: dict[str, Any]) -> dict[str, Any]:
    factory = get_session_factory()
    with factory() as db:
        with db.begin():
            result = run_retention_cleanup(db)
    log.info("retention_cleanup %s", result)
    return result


__all__ = ["retention_cleanup_job"]
