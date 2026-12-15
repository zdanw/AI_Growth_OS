from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer


VALUES_SCHEMA_VERSION = "1"


def _decimal_as_json_number(value: Decimal | None) -> float | None:
    """Serialize Decimal as JSON number (OpenAPI number|null), not a string."""
    if value is None:
        return None
    return float(value)


class PageValueRowOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url_identity_id: uuid.UUID
    canonical_url: str
    landing_page_realized_value: Decimal | None
    landing_page_realized_value_status: str
    data_completeness: dict[str, Any]
    is_rankable: bool
    value_currency: str = Field(min_length=3, max_length=3)
    head_is_stale: bool
    reasons: list[str]

    @field_serializer("landing_page_realized_value")
    def serialize_landing_page_realized_value(
        self, value: Decimal | None
    ) -> float | None:
        return _decimal_as_json_number(value)


class PageValuesResponse(BaseModel):
    schema_version: str
    rows: list[PageValueRowOut]
    next_cursor: str | None = None


class DashboardResponse(BaseModel):
    schema_version: str
    head_is_stale: bool
    rankable_page_count: int
    total_landing_page_realized_value: Decimal | None
    value_currency: str | None

    @field_serializer("total_landing_page_realized_value")
    def serialize_total_landing_page_realized_value(
        self, value: Decimal | None
    ) -> float | None:
        return _decimal_as_json_number(value)


class DataHealthResponse(BaseModel):
    schema_version: str
    coverage: int
    partial: int
    failed: int


class SearchSeriesPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str
    clicks: int
    impressions: int


class SearchTotals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clicks: int
    impressions: int
    ctr: float | None = None
    avg_position: float | None = None


class SearchTopPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    clicks: int
    impressions: int
    position: float | None = None


class SearchTopQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    clicks: int
    impressions: int
    position: float | None = None


class SearchOverviewResponse(BaseModel):
    schema_version: str
    window_days: int
    date_start: str
    date_end: str
    series: list[SearchSeriesPoint]
    totals: SearchTotals
    top_pages: list[SearchTopPage]
    top_queries: list[SearchTopQuery]
