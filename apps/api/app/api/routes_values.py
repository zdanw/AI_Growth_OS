from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.db import get_db
from app.models import Site, User
from app.schemas.values import (
    VALUES_SCHEMA_VERSION,
    DashboardResponse,
    DataHealthResponse,
    PageValueRowOut,
    PageValuesResponse,
    SearchOverviewResponse,
)
from app.services import data_health, search_overview, values_read
from app.services.page_value import normalize_reason_codes

router = APIRouter(prefix="/sites/{site_id}", tags=["values"])


def _get_site_or_404(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)
    return site


@router.get("/page-values", response_model=PageValuesResponse)
def get_page_values(
    site_id: uuid.UUID,
    channel: str = Query(default=values_read.DEFAULT_CHANNEL),
    window_days: int = Query(default=values_read.DEFAULT_WINDOW_DAYS, ge=1),
    only_rankable: bool = Query(default=True),
    limit: int = Query(default=values_read.DEFAULT_LIST_LIMIT),
    cursor: str | None = Query(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PageValuesResponse:
    _get_site_or_404(db, site_id)
    if limit < 1 or limit > values_read.MAX_LIST_LIMIT:
        raise api_error(
            "validation_error",
            f"limit must be between 1 and {values_read.MAX_LIST_LIMIT}",
            422,
        )
    if cursor is not None:
        try:
            uuid.UUID(cursor)
        except ValueError as exc:
            raise api_error("validation_error", "Invalid cursor", 422) from exc

    pairs, next_cursor = values_read.list_page_value_rows(
        db,
        site_id=site_id,
        channel=channel,
        window_days=window_days,
        only_rankable=only_rankable,
        limit=limit,
        cursor=cursor,
    )
    rows = [
        PageValueRowOut(
            url_identity_id=row.url_identity_id,
            canonical_url=row.canonical_url,
            landing_page_realized_value=row.landing_page_realized_value,
            landing_page_realized_value_status=row.landing_page_realized_value_status,
            data_completeness=row.data_completeness,
            is_rankable=row.is_rankable,
            value_currency=row.value_currency,
            head_is_stale=head_is_stale,
            reasons=normalize_reason_codes(row.reasons),
        )
        for row, head_is_stale in pairs
    ]
    return PageValuesResponse(
        schema_version=VALUES_SCHEMA_VERSION,
        rows=rows,
        next_cursor=next_cursor,
    )


@router.get("/dashboard", response_model=DashboardResponse)
def get_dashboard(
    site_id: uuid.UUID,
    channel: str = Query(default=values_read.DEFAULT_CHANNEL),
    window_days: int = Query(default=values_read.DEFAULT_WINDOW_DAYS, ge=1),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DashboardResponse:
    _get_site_or_404(db, site_id)
    head_is_stale, count, total, currency = values_read.dashboard_summary(
        db, site_id=site_id, channel=channel, window_days=window_days
    )
    if head_is_stale:
        raise api_error(
            "head_stale",
            "Site value head is stale; refuse default main-rank dashboard",
            409,
        )
    return DashboardResponse(
        schema_version=VALUES_SCHEMA_VERSION,
        head_is_stale=False,
        rankable_page_count=count,
        total_landing_page_realized_value=total,
        value_currency=currency,
    )


@router.get("/search-overview", response_model=SearchOverviewResponse)
def get_search_overview(
    site_id: uuid.UUID,
    window_days: int = Query(default=28, ge=1, le=search_overview.MAX_WINDOW_DAYS),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SearchOverviewResponse:
    _get_site_or_404(db, site_id)
    data = search_overview.search_overview(db, site_id=site_id, window_days=window_days)
    return SearchOverviewResponse(
        schema_version=VALUES_SCHEMA_VERSION,
        **data,
    )


@router.get("/data-health", response_model=DataHealthResponse)
def get_data_health(
    site_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DataHealthResponse:
    _get_site_or_404(db, site_id)
    coverage, partial, failed = data_health.coverage_status_summary(
        db, site_id=site_id
    )
    return DataHealthResponse(
        schema_version=VALUES_SCHEMA_VERSION,
        coverage=coverage,
        partial=partial,
        failed=failed,
    )
