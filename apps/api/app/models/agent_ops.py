"""Phase-2 agent_tasks model (DATA_DICTIONARY_PHASE2 §6–7)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class AgentTask(Base):
    __tablename__ = "agent_tasks"
    __table_args__ = (
        CheckConstraint(
            "task_type IN ("
            "'suggestion_brief', 'content_update_plan', 'observation_checklist'"
            ")",
            name="ck_agent_tasks_task_type",
        ),
        CheckConstraint(
            "generation_status IN ('pending', 'running', 'succeeded', 'failed')",
            name="ck_agent_tasks_generation_status",
        ),
        CheckConstraint(
            "status IS NULL OR status IN ("
            "'proposed', 'approved', 'completed', 'dismissed', 'blocked'"
            ")",
            name="ck_agent_tasks_status",
        ),
        CheckConstraint(
            "("
            " (status IS NULL AND generation_status IN ('pending','running','failed'))"
            " OR (status IS NOT NULL AND generation_status = 'succeeded')"
            ")",
            name="ck_agent_tasks_generation_combo",
        ),
        CheckConstraint(
            "status <> 'blocked' OR blocked_reason IS NOT NULL",
            name="ck_agent_tasks_blocked_reason",
        ),
        CheckConstraint(
            "status <> 'dismissed' OR dismissed_reason IS NOT NULL",
            name="ck_agent_tasks_dismissed_reason",
        ),
        ForeignKeyConstraint(
            ["site_id", "finding_id"],
            ["diagnosis_findings.site_id", "diagnosis_findings.id"],
            name="fk_agent_tasks_finding",
            ondelete="CASCADE",
        ),
        Index(
            "uq_agent_tasks_active_finding_type",
            "site_id",
            "finding_id",
            "task_type",
            unique=True,
            postgresql_where=text("status IN ('proposed','approved','blocked')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sites.id", ondelete="CASCADE"),
        nullable=False,
    )
    task_type: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    brief_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    generation_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    generation_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    generation_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    status: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    dismissed_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    blocked_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reopened_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    reopened_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
