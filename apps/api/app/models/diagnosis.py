"""Phase-2 diagnosis ORM (DATA_DICTIONARY_PHASE2 §§2–4)."""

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


class DiagnosisRuleConfigVersion(Base):
    __tablename__ = "diagnosis_rule_config_versions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'published', 'superseded')",
            name="ck_diagnosis_rule_config_versions_status",
        ),
        UniqueConstraint(
            "site_id", "version", name="uq_diagnosis_rule_config_versions_site_version"
        ),
        UniqueConstraint(
            "site_id", "id", name="uq_diagnosis_rule_config_versions_site_id"
        ),
        Index(
            "uq_diagnosis_rule_config_versions_one_published",
            "site_id",
            unique=True,
            postgresql_where=text("status = 'published'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sites.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    config_hash: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'draft'")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class DiagnosisRun(Base):
    __tablename__ = "diagnosis_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'complete', 'failed')",
            name="ck_diagnosis_runs_status",
        ),
        CheckConstraint(
            "triggered_by IN ('manual')",
            name="ck_diagnosis_runs_triggered_by",
        ),
        UniqueConstraint("site_id", "id", name="uq_diagnosis_runs_site_id"),
        ForeignKeyConstraint(
            ["site_id", "config_version_id"],
            [
                "diagnosis_rule_config_versions.site_id",
                "diagnosis_rule_config_versions.id",
            ],
            name="fk_diagnosis_runs_config_version",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_diagnosis_runs_site_status_next_attempt",
            "site_id",
            "status",
            "next_attempt_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sites.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'queued'")
    )
    triggered_by: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'manual'")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    evidence_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    input_fingerprint: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_value_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("page_value_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    config_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    ruleset_version: Mapped[str] = mapped_column(Text, nullable=False)
    payload_version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    lease_owner: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_token: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    lease_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("3")
    )
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DiagnosisFinding(Base):
    __tablename__ = "diagnosis_findings"
    __table_args__ = (
        CheckConstraint(
            "causal_layer BETWEEN 1 AND 6",
            name="ck_diagnosis_findings_causal_layer",
        ),
        CheckConstraint(
            "severity IN ('low', 'medium', 'high')",
            name="ck_diagnosis_findings_severity",
        ),
        CheckConstraint(
            "status IN ("
            "'open', 'acknowledged', 'dismissed', 'blocked', "
            "'insufficient_data', 'superseded'"
            ")",
            name="ck_diagnosis_findings_status",
        ),
        CheckConstraint(
            "status <> 'blocked' OR blocked_reason IS NOT NULL",
            name="ck_diagnosis_findings_blocked_reason",
        ),
        UniqueConstraint("site_id", "id", name="uq_diagnosis_findings_site_id"),
        UniqueConstraint(
            "run_id",
            "finding_identity_hash",
            name="uq_diagnosis_findings_run_identity",
        ),
        ForeignKeyConstraint(
            ["site_id", "run_id"],
            ["diagnosis_runs.site_id", "diagnosis_runs.id"],
            name="fk_diagnosis_findings_run",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["site_id", "rule_config_version_id"],
            [
                "diagnosis_rule_config_versions.site_id",
                "diagnosis_rule_config_versions.id",
            ],
            name="fk_diagnosis_findings_rule_config",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["site_id", "superseded_by_run_id"],
            ["diagnosis_runs.site_id", "diagnosis_runs.id"],
            name="fk_diagnosis_findings_superseded_by_run",
            ondelete="SET NULL (superseded_by_run_id)",
        ),
        Index(
            "ix_diagnosis_findings_site_status_layer",
            "site_id",
            "status",
            "causal_layer",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sites.id", ondelete="CASCADE"),
        nullable=False,
    )
    finding_identity_hash: Mapped[str] = mapped_column(Text, nullable=False)
    rule_id: Mapped[str] = mapped_column(Text, nullable=False)
    causal_layer: Mapped[int] = mapped_column(Integer, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'open'")
    )
    blocked_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rule_config_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    ruleset_version: Mapped[str] = mapped_column(Text, nullable=False)
    rule_disabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    superseded_by_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
