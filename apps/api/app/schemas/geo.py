"""Pydantic schemas for Phase-3 GEO APIs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class GeoQuestionIn(BaseModel):
    question_id: str
    text: str
    locale: str | None = None


class GeoBankCreate(BaseModel):
    name: str
    questions: list[GeoQuestionIn]


class GeoBankVersionCreate(BaseModel):
    questions: list[GeoQuestionIn]


class GeoBankOut(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    updated_at: datetime


class GeoBankVersionOut(BaseModel):
    id: uuid.UUID
    bank_id: uuid.UUID
    version_no: int
    status: str
    questions: list[Any]
    published_at: datetime | None = None
    created_at: datetime


class GeoBankCreateResponse(BaseModel):
    bank: GeoBankOut
    version: GeoBankVersionOut


class GeoRunCreate(BaseModel):
    bank_version_id: uuid.UUID
    platforms: list[str] = Field(default_factory=lambda: ["chatgpt", "gemini"])


class GeoRunCreateResponse(BaseModel):
    run_id: uuid.UUID
    status: str
    expected_slots: int
    completion_status: str | None = None
    request_fingerprint: str
    idempotent_replay: bool = False


class GeoParseJobSummary(BaseModel):
    id: uuid.UUID
    status: str
    attempt_count: int
    last_error: str | None = None


class GeoRunOut(BaseModel):
    id: uuid.UUID
    status: str
    completion_status: str | None = None
    bank_version_id: uuid.UUID
    platforms: list[Any]
    expected_slots: int
    request_fingerprint: str
    closed_at: datetime | None = None
    created_at: datetime
    slot_counts: dict[str, int] | None = None
    parse_job: GeoParseJobSummary | None = None


class GeoRunListResponse(BaseModel):
    items: list[GeoRunOut]
    next_cursor: str | None = None


class GeoSlotOut(BaseModel):
    id: uuid.UUID
    question_id: str
    platform: str
    slot_status: str
    status_reason: str | None = None
    answer: dict[str, Any] | None = None


class GeoSlotListResponse(BaseModel):
    items: list[GeoSlotOut]


class GeoAnswerPut(BaseModel):
    answer_text: str
    cited_urls: list[str] = Field(default_factory=list)
    citation_list_completeness: str = "unknown"


class GeoAnswerOut(BaseModel):
    id: uuid.UUID
    slot_id: uuid.UUID
    answer_text: str
    cited_urls: list[Any]
    citation_status: str
    citation_list_completeness: str
    citation_evidence_source: str
    parse_status: str


class GeoSlotPatch(BaseModel):
    slot_status: str
    status_reason: str | None = None


class GeoCloseBody(BaseModel):
    allow_partial: bool = False


class GeoCloseResponse(BaseModel):
    run_id: uuid.UUID
    status: str
    completion_status: str | None
    parse_job_id: uuid.UUID
    parse_job_enqueued: bool = True


class GeoCitationVerify(BaseModel):
    citation_status: str
    citation_verification_note: str


class GeoMetricsOut(BaseModel):
    run_id: uuid.UUID
    parser_version: str
    metrics: dict[str, Any]
    created_at: datetime


class GeoFindingOut(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    rule_id: str
    severity: str
    title: str
    detail: str
    evidence: dict[str, Any]
    status: str
    blocked_reason: str | None = None
    metric_grade_at_open: str
    ruleset_version: str
    created_at: datetime


class GeoFindingListResponse(BaseModel):
    items: list[GeoFindingOut]
    next_cursor: str | None = None
