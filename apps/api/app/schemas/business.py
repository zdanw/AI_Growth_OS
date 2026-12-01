from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class BusinessProfileOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_json: dict[str, Any]
    updated_at: datetime | None = None
    config_version: int | None = None


class BusinessProfilePut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_json: dict[str, Any]


class MoneyPageItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw_url: str = Field(min_length=1)
    category: str
    notes: str | None = None
    url_identity_id: uuid.UUID | None = None


class MoneyPagesOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[MoneyPageItem]
    config_version: int | None = None


class MoneyPagesPut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[MoneyPageItem]


class ConversionDefinitionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID | None = None
    name: str
    event_name: str
    counting_mode: str
    value_source: str
    fixed_value: float | None = None
    value_currency: str = Field(min_length=3, max_length=3)
    necessary: bool = True
    effective_from: date | None = None
    effective_to: date | None = None


class ConversionDefinitionsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[dict[str, Any]]
    config_version: int | None = None


class ConversionDefinitionsPut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[dict[str, Any]]
