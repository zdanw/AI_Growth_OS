"""Data-health summary for Values API (Task 14)."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import SourceDateCoverage


def coverage_status_summary(
    db: Session, *, site_id: uuid.UUID
) -> tuple[int, int, int]:
    """Return (coverage/complete, partial, failed) counts for the site."""
    rows = db.execute(
        select(SourceDateCoverage.status, func.count())
        .where(SourceDateCoverage.site_id == site_id)
        .group_by(SourceDateCoverage.status)
    ).all()
    counts = {status: int(n) for status, n in rows}
    return (
        counts.get("complete", 0),
        counts.get("partial", 0),
        counts.get("failed", 0),
    )
