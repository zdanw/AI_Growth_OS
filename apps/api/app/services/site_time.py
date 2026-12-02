"""Site-calendar date helpers (IANA timezone aware).

All user-facing date windows use the site's calendar day, not the
process/server UTC day. Data for "today" is incomplete, so windows end at
yesterday in the site timezone.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _zone(tz_name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        # Legacy/invalid rows must not break workers; fall back to UTC.
        return ZoneInfo("UTC")


def site_today(tz_name: str | None, *, now: datetime | None = None) -> date:
    current = now or datetime.now(timezone.utc)
    return current.astimezone(_zone(tz_name)).date()


def site_yesterday(tz_name: str | None, *, now: datetime | None = None) -> date:
    return site_today(tz_name, now=now) - timedelta(days=1)


def sync_window(
    tz_name: str | None,
    window_days: int,
    *,
    now: datetime | None = None,
) -> tuple[date, date]:
    """Inclusive window of ``window_days`` ending yesterday in the site timezone."""
    if window_days < 1:
        raise ValueError("window_days must be >= 1")
    end = site_yesterday(tz_name, now=now)
    start = end - timedelta(days=window_days - 1)
    return start, end


__all__ = ["site_today", "site_yesterday", "sync_window"]
