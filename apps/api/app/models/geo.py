"""Phase-3 GEO tables (DATA_DICTIONARY_PHASE3 §6–11)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class GeoQuestionBank(Base):
    __tablename__ = "geo_question_banks"
    __table_args__ = (
        UniqueConstraint("site_id", "id", name="uq_geo_question_banks_site_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GeoQuestionBankVersion(Base):
    __tablename__ = "geo_question_bank_versions"
    __table_args__ = (
        UniqueConstraint("site_id", "id", name="uq_geo_bank_versions_site_id"),
        ForeignKeyConstraint(
            ["site_id", "bank_id"],
            ["geo_question_banks.site_id", "geo_question_banks.id"],
            name="fk_geo_bank_versions_bank",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "status IN ('draft','published','superseded')",
            name="ck_geo_bank_versions_status",
        ),
        Index(
            "uq_geo_bank_versions_one_published",
            "site_id",
            "bank_id",
            unique=True,
            postgresql_where=text("status = 'published'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    bank_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    questions: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GeoRun(Base):
    __tablename__ = "geo_runs"
    __table_args__ = (
        UniqueConstraint("site_id", "id", name="uq_geo_runs_site_id"),
        UniqueConstraint("site_id", "idempotency_key", name="uq_geo_runs_idempotency"),
        ForeignKeyConstraint(
            ["site_id", "bank_version_id"],
            ["geo_question_bank_versions.site_id", "geo_question_bank_versions.id"],
            name="fk_geo_runs_bank_version",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('open','closed','failed')",
            name="ck_geo_runs_status",
        ),
        CheckConstraint(
            "completion_status IS NULL OR completion_status IN ('complete','partial')",
            name="ck_geo_runs_completion",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    bank_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'open'"))
    completion_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    platforms: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    expected_slots: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GeoCollectionSlot(Base):
    __tablename__ = "geo_collection_slots"
    __table_args__ = (
        UniqueConstraint("site_id", "id", name="uq_geo_slots_site_id"),
        UniqueConstraint(
            "site_id",
            "run_id",
            "question_id",
            "platform",
            name="uq_geo_slots_run_q_plat",
        ),
        ForeignKeyConstraint(
            ["site_id", "run_id"],
            ["geo_runs.site_id", "geo_runs.id"],
            name="fk_geo_slots_run",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "slot_status IN ('pending','captured','unavailable','skipped')",
            name="ck_geo_slots_status",
        ),
        CheckConstraint(
            "platform IN ('chatgpt','gemini','perplexity','other')",
            name="ck_geo_slots_platform",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    question_id: Mapped[str] = mapped_column(Text, nullable=False)
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    slot_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    status_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class GeoSlotStatusEvent(Base):
    __tablename__ = "geo_slot_status_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    slot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("geo_collection_slots.id", ondelete="CASCADE"),
        nullable=False,
    )
    from_status: Mapped[str] = mapped_column(Text, nullable=False)
    to_status: Mapped[str] = mapped_column(Text, nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GeoParseJob(Base):
    __tablename__ = "geo_parse_jobs"
    __table_args__ = (
        UniqueConstraint("site_id", "id", name="uq_geo_parse_jobs_site_id"),
        UniqueConstraint("site_id", "run_id", name="uq_geo_parse_jobs_run"),
        ForeignKeyConstraint(
            ["site_id", "run_id"],
            ["geo_runs.site_id", "geo_runs.id"],
            name="fk_geo_parse_jobs_run",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed')",
            name="ck_geo_parse_jobs_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("3"))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_token: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GeoRawAnswer(Base):
    __tablename__ = "geo_raw_answers"
    __table_args__ = (
        UniqueConstraint("site_id", "id", name="uq_geo_raw_answers_site_id"),
        UniqueConstraint("slot_id", name="uq_geo_raw_answers_slot"),
        ForeignKeyConstraint(
            ["site_id", "slot_id"],
            ["geo_collection_slots.site_id", "geo_collection_slots.id"],
            name="fk_geo_raw_answers_slot",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "citation_status IN ('confirmed_site','confirmed_none','unresolved')",
            name="ck_geo_raw_answers_citation_status",
        ),
        CheckConstraint(
            "citation_evidence_source IN ('cited_urls','answer_text','manual')",
            name="ck_geo_raw_answers_evidence_source",
        ),
        CheckConstraint(
            "citation_list_completeness IN ('complete','partial','unknown')",
            name="ck_geo_raw_answers_list_completeness",
        ),
        CheckConstraint(
            "parse_status IN ('pending','ok','failed')",
            name="ck_geo_raw_answers_parse_status",
        ),
        CheckConstraint(
            "citation_evidence_source <> 'manual' OR ("
            "verified_by IS NOT NULL AND citation_verified_at IS NOT NULL "
            "AND length(trim(coalesce(citation_verification_note, ''))) > 0"
            ")",
            name="ck_geo_raw_answers_manual_fields",
        ),
        CheckConstraint(
            "NOT ("
            "citation_status = 'confirmed_none' "
            "AND citation_evidence_source = 'cited_urls' "
            "AND citation_list_completeness <> 'complete'"
            ")",
            name="ck_geo_raw_answers_none_requires_complete",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    slot_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    answer_text: Mapped[str] = mapped_column(Text, nullable=False)
    cited_urls: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'"))
    citation_status: Mapped[str] = mapped_column(Text, nullable=False)
    citation_evidence_source: Mapped[str] = mapped_column(Text, nullable=False)
    citation_list_completeness: Mapped[str] = mapped_column(Text, nullable=False)
    citations_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    verified_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    citation_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    citation_verification_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    parser_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    parse_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GeoCitationVerificationEvent(Base):
    __tablename__ = "geo_citation_verification_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    answer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("geo_raw_answers.id", ondelete="CASCADE"),
        nullable=False,
    )
    previous_status: Mapped[str] = mapped_column(Text, nullable=False)
    new_status: Mapped[str] = mapped_column(Text, nullable=False)
    verification_source: Mapped[str] = mapped_column(Text, nullable=False)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    verification_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    parser_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    list_completeness: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GeoMetricSnapshot(Base):
    __tablename__ = "geo_metric_snapshots"
    __table_args__ = (
        UniqueConstraint("site_id", "run_id", name="uq_geo_metric_snapshots_run"),
        ForeignKeyConstraint(
            ["site_id", "run_id"],
            ["geo_runs.site_id", "geo_runs.id"],
            name="fk_geo_metric_snapshots_run",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    parser_version: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GeoFinding(Base):
    __tablename__ = "geo_findings"
    __table_args__ = (
        UniqueConstraint("site_id", "id", name="uq_geo_findings_site_id"),
        UniqueConstraint(
            "run_id",
            "finding_identity_hash",
            name="uq_geo_findings_identity",
        ),
        ForeignKeyConstraint(
            ["site_id", "run_id"],
            ["geo_runs.site_id", "geo_runs.id"],
            name="fk_geo_findings_run",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "severity IN ('low','medium','high')",
            name="ck_geo_findings_severity",
        ),
        CheckConstraint(
            "status IN ('open','acknowledged','dismissed','blocked','insufficient_data')",
            name="ck_geo_findings_status",
        ),
        CheckConstraint(
            "metric_grade_at_open IN ('official','observational')",
            name="ck_geo_findings_grade",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    finding_identity_hash: Mapped[str] = mapped_column(Text, nullable=False)
    rule_id: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'open'"))
    blocked_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    metric_grade_at_open: Mapped[str] = mapped_column(Text, nullable=False)
    ruleset_version: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
