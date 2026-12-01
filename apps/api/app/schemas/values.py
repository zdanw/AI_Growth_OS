from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


VALUES_SCHEMA_VERSION = "1"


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


class DataHealthResponse(BaseModel):
    schema_version: str
    coverage: int
    partial: int
    failed: int
