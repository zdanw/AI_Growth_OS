from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class SyncJobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["gsc", "ga4"]
    # 拉取窗口三选一（优先级：start/end > window_days > 默认 28）：
    # - start_date+end_date 成对给出（自然日，截至站点时区昨天的完整日）
    # - window_days（1-365）
    # - 都不给 = 默认最近 28 天
    # 上限 365：GSC API 历史保留约 16 个月，GA4 标准属性事件约 14 个月。
    window_days: int | None = Field(default=None, ge=1, le=365)
    start_date: date | None = None
    end_date: date | None = None


class SyncJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    site_id: uuid.UUID
    source: str
    status: str
    sync_batch_id: uuid.UUID | None
    cursor_json: dict[str, Any] | None
    error: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class SyncJobListResponse(BaseModel):
    items: list[SyncJobOut]
    next_cursor: str | None = None


class CrawlJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    site_id: uuid.UUID
    status: str
    url_limit: int
    robots_mode: str
    max_redirects: int
    sync_batch_id: uuid.UUID | None
    stats_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class CrawlJobListResponse(BaseModel):
    items: list[CrawlJobOut]
    next_cursor: str | None = None


class CrawlJobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Design §14: default 500, hard cap 2000.
    url_limit: int = Field(default=500, ge=1, le=2000)
    robots_mode: Literal["respect", "ignore_approved"] = "respect"
    max_redirects: int = Field(default=5, ge=0, le=5)
