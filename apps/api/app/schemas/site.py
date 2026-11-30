from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class SiteCreate(BaseModel):
    name: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    timezone: str = Field(min_length=1)
    currency: str = Field(min_length=3, max_length=3)
    allowed_hosts: list[str] = Field(default_factory=list)


class SiteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    domain: str | None = Field(default=None, min_length=1)
    timezone: str | None = Field(default=None, min_length=1)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    allowed_hosts: list[str] | None = None


class SiteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    domain: str
    timezone: str
    currency: str
    allowed_hosts: list[str]
    created_at: datetime
    updated_at: datetime


class SiteListResponse(BaseModel):
    items: list[SiteOut]
    next_cursor: str | None = None