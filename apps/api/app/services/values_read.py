"""Read helpers for Values API (Task 14)."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import PageValueRow, SiteValueHead

DEFAULT_CHANNEL = "organic"
DEFAULT_WINDOW_DAYS = 28
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200


def get_site_value_head(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str,
    window_days: int,
) -> SiteValueHead | None:
    return db.get(SiteValueHead, (site_id, channel, window_days))


def list_page_value_rows(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str,
    window_days: int,
    only_rankable: bool,
    limit: int,
    cursor: str | None,
) -> tuple[list[tuple[PageValueRow, bool]], str | None]:
    """Return (row, head_is_stale) pairs and next_cursor."""
    head = get_site_value_head(
        db, site_id=site_id, channel=channel, window_days=window_days
    )
    if head is None or head.current_snapshot_id is None:
        return [], None

    head_is_stale = bool(head.is_stale)
    stmt = (
        select(PageValueRow)
        .where(PageValueRow.snapshot_id == head.current_snapshot_id)
        .order_by(PageValueRow.id)
    )

    if only_rankable:
        if head_is_stale:
            return [], None
        stmt = stmt.where(
            PageValueRow.is_rankable.is_(True),
            PageValueRow.landing_page_realized_value_status == "known",
        )

    if cursor is not None:
        cursor_id = uuid.UUID(cursor)
        stmt = stmt.where(PageValueRow.id > cursor_id)

    rows = list(db.scalars(stmt.limit(limit + 1)).all())
    next_cursor: str | None = None
    if len(rows) > limit:
        next_cursor = str(rows[limit - 1].id)
        rows = rows[:limit]

    return [(row, head_is_stale) for row in rows], next_cursor


def dashboard_summary(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str,
    window_days: int,
) -> tuple[bool, int, Decimal | None, str | None]:
    """Return head_is_stale, rankable_count, total_value, currency.

    Raises nothing for missing head (treated as fresh empty board). Caller
    must enforce head_stale refusal for default dashboard when stale.
    """
    head = get_site_value_head(
        db, site_id=site_id, channel=channel, window_days=window_days
    )
    if head is None or head.current_snapshot_id is None:
        return False, 0, None, None

    head_is_stale = bool(head.is_stale)
    if head_is_stale:
        return True, 0, None, None

    row = db.execute(
        select(
            func.count(PageValueRow.id),
            func.coalesce(func.sum(PageValueRow.landing_page_realized_value), None),
            func.min(PageValueRow.value_currency),
        ).where(
            PageValueRow.snapshot_id == head.current_snapshot_id,
            PageValueRow.is_rankable.is_(True),
            PageValueRow.landing_page_realized_value_status == "known",
        )
    ).one()
    count = int(row[0] or 0)
    if count == 0:
        return False, 0, None, None

    total = row[1]
    if total is not None and not isinstance(total, Decimal):
        total = Decimal(str(total))
    currency = row[2]
    return False, count, total, currency
