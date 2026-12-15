"""Read helpers for the dashboard search overview (GSC aggregates)."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import GscPageDaily, GscQueryDaily

MAX_WINDOW_DAYS = 365
TOP_LIMIT = 10


def _window_start(window_days: int, today: date) -> date:
    return today - timedelta(days=window_days - 1)


def _fill_series(
    counts: dict[date, dict[str, int]],
    start: date,
    end: date,
) -> list[dict[str, Any]]:
    series: list[dict[str, Any]] = []
    day = start
    while day <= end:
        row = counts.get(day, {})
        series.append(
            {
                "date": day.isoformat(),
                "clicks": int(row.get("clicks", 0)),
                "impressions": int(row.get("impressions", 0)),
            }
        )
        day += timedelta(days=1)
    return series


def search_overview(
    db: Session,
    *,
    site_id: uuid.UUID,
    window_days: int,
    top_limit: int = TOP_LIMIT,
) -> dict[str, Any]:
    today = date.today()
    start = _window_start(window_days, today)

    page_stmt = (
        select(
            GscPageDaily.date,
            func.sum(GscPageDaily.clicks).label("clicks"),
            func.sum(GscPageDaily.impressions).label("impressions"),
        )
        .where(GscPageDaily.site_id == site_id, GscPageDaily.date >= start)
        .group_by(GscPageDaily.date)
    )
    daily = {
        row.date: {"clicks": int(row.clicks or 0), "impressions": int(row.impressions or 0)}
        for row in db.execute(page_stmt).all()
    }

    total_clicks = sum(v["clicks"] for v in daily.values())
    total_impressions = sum(v["impressions"] for v in daily.values())
    ctr = (Decimal(total_clicks) / Decimal(total_impressions)) if total_impressions else None

    pos_stmt = (
        select(
            func.sum(GscPageDaily.impressions).label("imp"),
            func.sum(GscPageDaily.position * GscPageDaily.impressions).label("wpos"),
        ).where(
            GscPageDaily.site_id == site_id,
            GscPageDaily.date >= start,
            GscPageDaily.position.isnot(None),
        )
    )
    pos_row = db.execute(pos_stmt).one()
    avg_position = None
    if pos_row.imp and pos_row.wpos is not None:
        avg_position = Decimal(pos_row.wpos) / Decimal(pos_row.imp)

    top_pages_stmt = (
        select(
            GscPageDaily.raw_url,
            func.sum(GscPageDaily.clicks).label("clicks"),
            func.sum(GscPageDaily.impressions).label("impressions"),
            func.avg(GscPageDaily.position).label("position"),
        )
        .where(GscPageDaily.site_id == site_id, GscPageDaily.date >= start)
        .group_by(GscPageDaily.raw_url)
        .order_by(func.sum(GscPageDaily.clicks).desc(), func.sum(GscPageDaily.impressions).desc())
        .limit(top_limit)
    )
    top_pages = [
        {
            "url": row.raw_url,
            "clicks": int(row.clicks or 0),
            "impressions": int(row.impressions or 0),
            "position": float(row.position) if row.position is not None else None,
        }
        for row in db.execute(top_pages_stmt).all()
    ]

    top_queries_stmt = (
        select(
            GscQueryDaily.query,
            func.sum(GscQueryDaily.clicks).label("clicks"),
            func.sum(GscQueryDaily.impressions).label("impressions"),
            func.avg(GscQueryDaily.position).label("position"),
        )
        .where(GscQueryDaily.site_id == site_id, GscQueryDaily.date >= start)
        .group_by(GscQueryDaily.query)
        .order_by(func.sum(GscQueryDaily.clicks).desc(), func.sum(GscQueryDaily.impressions).desc())
        .limit(top_limit)
    )
    top_queries = [
        {
            "query": row.query,
            "clicks": int(row.clicks or 0),
            "impressions": int(row.impressions or 0),
            "position": float(row.position) if row.position is not None else None,
        }
        for row in db.execute(top_queries_stmt).all()
    ]

    return {
        "window_days": window_days,
        "date_start": start.isoformat(),
        "date_end": today.isoformat(),
        "series": _fill_series(daily, start, today),
        "totals": {
            "clicks": total_clicks,
            "impressions": total_impressions,
            "ctr": float(ctr) if ctr is not None else None,
            "avg_position": float(avg_position) if avg_position is not None else None,
        },
        "top_pages": top_pages,
        "top_queries": top_queries,
    }
