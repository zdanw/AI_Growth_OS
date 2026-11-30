from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, CHAR, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ValueRecomputeQueue(Base):
    __tablename__ = "value_recompute_queue"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sites.id", ondelete="CASCADE"),
        nullable=False,
    )
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    window_days: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    trigger_refs: Mapped[list[Any] | dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    blocking_ga4_outbox_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, server_default=text("'{}'")
    )
    merge_key: Mapped[str] = mapped_column(Text, nullable=False)
    payload_version: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("8")
    )
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    successor_queue_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("value_recompute_queue.id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class PageValueSnapshot(Base):
    __tablename__ = "page_value_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["site_id", "config_version"],
            ["site_config_versions.site_id", "site_config_versions.version"],
            name="fk_page_value_snapshots_config",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["site_id", "identity_rules_version"],
            ["identity_rule_versions.site_id", "identity_rule_versions.version"],
            name="fk_page_value_snapshots_identity",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["site_id", "url_relation_version"],
            ["url_relation_versions.site_id", "url_relation_versions.version"],
            name="fk_page_value_snapshots_relation",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ga4_binding_id"],
            ["site_google_bindings.id"],
            name="fk_page_value_snapshots_binding",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["site_id", "ga4_binding_version", "ga4_binding_id"],
            [
                "site_google_bindings.site_id",
                "site_google_bindings.binding_version",
                "site_google_bindings.id",
            ],
            name="fk_page_value_snapshots_binding_composite",
            ondelete="RESTRICT",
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
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    window_days: Mapped[int] = mapped_column(Integer, nullable=False)
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    identity_rules_version: Mapped[int] = mapped_column(Integer, nullable=False)
    normalization_algorithm_version: Mapped[str] = mapped_column(Text, nullable=False)
    url_relation_version: Mapped[int] = mapped_column(Integer, nullable=False)
    calculation_version: Mapped[str] = mapped_column(Text, nullable=False)
    ga4_binding_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ga4_binding_version: Mapped[int] = mapped_column(Integer, nullable=False)
    input_manifest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    input_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SiteValueHead(Base):
    __tablename__ = "site_value_head"

    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    channel: Mapped[str] = mapped_column(Text, primary_key=True)
    window_days: Mapped[int] = mapped_column(Integer, primary_key=True)
    current_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("page_value_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_stale: Mapped[bool] = mapped_column(Boolean, nullable=False)
    stale_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_definition_revisions: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    expected_input_manifest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    expected_input_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PageValueRow(Base):
    __tablename__ = "page_value_rows"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id", "url_identity_id", name="uq_page_value_rows_snapshot_identity"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("page_value_snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    url_identity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("url_identities.id", ondelete="RESTRICT"),
        nullable=False,
    )
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    landing_page_realized_value: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4), nullable=True
    )
    landing_page_realized_value_status: Mapped[str] = mapped_column(Text, nullable=False)
    data_completeness: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    is_rankable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    value_currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    reasons: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
