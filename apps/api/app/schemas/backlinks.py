"""Pydantic schemas for Phase-3 backlink import/list APIs."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from pydantic import BaseModel


class BacklinkImportResponse(BaseModel):
    job_id: uuid.UUID
    status: str
    generation: int | None = None
    extraction_scope_hash: str
    deduped_from_job_id: uuid.UUID | None = None
    force_reimport: bool = False
    competitor_key: str = ""
    export_kind: str
    source_provider: str


class BacklinkEdgeOut(BaseModel):
    id: uuid.UUID
    from_domain: str
    from_domain_raw: str
    domain_norm_version: str
    psl_version: str
    to_url: str
    to_url_identity_id: uuid.UUID | None = None
    export_kind: str
    freshness_status: str
    generation: int
    source_provider: str
    extraction_scope_hash: str
    competitor_key: str
    last_seen_at_source: datetime | None = None
    last_observed_at: datetime


class BacklinkEdgeListResponse(BaseModel):
    items: list[BacklinkEdgeOut]
    next_cursor: str | None = None


class BacklinkPageObservationOut(BaseModel):
    id: uuid.UUID
    url_identity_id: uuid.UUID
    page_observation_status: str
    has_linking_sites_sample: bool
    referring_domain_count: int | None = None
    generation: int
    source_provider: str
    extraction_scope_hash: str
    competitor_key: str


class BacklinkPageObservationListResponse(BaseModel):
    items: list[BacklinkPageObservationOut]
    next_cursor: str | None = None


class BacklinkCoverageOut(BaseModel):
    id: uuid.UUID
    source_provider: str
    extraction_scope_hash: str
    competitor_key: str
    generation: int
    export_kind: str
    is_current: bool
    is_sampled: bool
    source_snapshot_date: date | None = None
    edge_count: int
    page_observation_count: int
    published_at: datetime
    import_job_id: uuid.UUID


class BacklinkCoverageListResponse(BaseModel):
    items: list[BacklinkCoverageOut]


class BacklinkOpportunityOut(BaseModel):
    competitor_key: str
    from_domain: str
    competitor_generation: int
    site_generation: int | None = None
    site_is_sampled: bool | None = None
    freshness_gate: str
    example_competitor_to_url: str | None = None


class BacklinkOpportunityListResponse(BaseModel):
    items: list[BacklinkOpportunityOut]
    blocked_reason: str | None = None
