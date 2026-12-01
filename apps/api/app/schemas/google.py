from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class OAuthStartResponse(BaseModel):
    authorize_url: str


class GoogleBindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    site_id: uuid.UUID
    gsc_site_url: str | None
    ga4_property_id: str | None
    ga4_property_currency: str | None
    ga4_property_timezone: str | None
    binding_version: int
    valid_from: datetime
    valid_to: datetime | None


class GscSiteResource(BaseModel):
    site_url: str
    permission_level: str = ""


class Ga4PropertyResource(BaseModel):
    property_id: str
    display_name: str
    account_display_name: str = ""


class GoogleResourcesOut(BaseModel):
    gsc_sites: list[GscSiteResource]
    ga4_properties: list[Ga4PropertyResource]
    warnings: list[str] = []


class GoogleBindingUpdate(BaseModel):
    gsc_site_url: str | None = None
    ga4_property_id: str | None = None


class DisconnectResponse(BaseModel):
    status: str


class RevokeResponse(BaseModel):
    status: str
    revoke_status: str
