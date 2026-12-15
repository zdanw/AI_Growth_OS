"""Phase-2 LLM usage + reservation ledger models (DATA_DICTIONARY_PHASE2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class LlmUsageEvent(Base):
    __tablename__ = "llm_usage_events"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('chat', 'suggestion')",
            name="ck_llm_usage_events_purpose",
        ),
        CheckConstraint(
            "attempt_no BETWEEN 1 AND 3",
            name="ck_llm_usage_events_attempt_no",
        ),
        CheckConstraint(
            "status IN ('ok', 'failed', 'unknown')",
            name="ck_llm_usage_events_status",
        ),
        UniqueConstraint(
            "provider_attempt_id", name="uq_llm_usage_events_provider_attempt_id"
        ),
        Index("ix_llm_usage_events_site_purpose_created", "site_id", "purpose", "created_at"),
        Index("ix_llm_usage_events_logical_request_id", "logical_request_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    logical_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    provider_attempt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    attempt_no: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    model: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    currency: Mapped[str | None] = mapped_column(Text, nullable=True)
    pricing_version: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LlmReservation(Base):
    __tablename__ = "llm_reservations"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('chat', 'suggestion')",
            name="ck_llm_reservations_purpose",
        ),
        CheckConstraint(
            "state IN ('reserved', 'dispatched', 'succeeded', 'failed', 'unknown')",
            name="ck_llm_reservations_state",
        ),
        UniqueConstraint(
            "site_id",
            "purpose",
            "logical_request_id",
            name="uq_llm_reservations_site_purpose_logical",
        ),
        Index(
            "ix_llm_reservations_site_purpose_state",
            "site_id",
            "purpose",
            "state",
        ),
        Index("ix_llm_reservations_state_updated", "state", "updated_at"),
        Index(
            "ix_llm_reservations_terminal_at",
            "terminal_at",
            postgresql_where=text("terminal_at IS NOT NULL"),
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
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    logical_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    quota_bucket: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'reserved'")
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    result_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    terminal_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    redis_synced: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
