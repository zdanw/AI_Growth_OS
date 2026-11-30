from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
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


class Ga4LandingEventDaily(Base):
    __tablename__ = "ga4_landing_event_daily"
    __table_args__ = (
        UniqueConstraint(
            "site_id",
            "date",
            "raw_path",
            "channel_group",
            "event_name",
            "ga4_binding_id",
            name="uq_ga4_landing_event_daily_dims",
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
    date: Mapped[date] = mapped_column(Date, nullable=False)
    raw_path: Mapped[str] = mapped_column(Text, nullable=False)
    url_identity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("url_identities.id", ondelete="SET NULL"),
        nullable=True,
    )
    channel_group: Mapped[str] = mapped_column(Text, nullable=False)
    event_name: Mapped[str] = mapped_column(Text, nullable=False)
    ga4_binding_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("site_google_bindings.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sync_batch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    sessions: Mapped[int] = mapped_column(Integer, nullable=False)
    event_count: Mapped[int] = mapped_column(Integer, nullable=False)
    actual_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    source_currency: Mapped[str | None] = mapped_column(CHAR(3), nullable=True)
    timezone_at_write: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Ga4ConversionDaily(Base):
    __tablename__ = "ga4_conversion_daily"
    __table_args__ = (
        UniqueConstraint(
            "site_id",
            "date",
            "raw_path",
            "channel_group",
            "event_name",
            "conversion_definition_id",
            "config_version",
            name="uq_ga4_conversion_daily_dims",
        ),
        ForeignKeyConstraint(
            ["site_id", "config_version"],
            ["site_config_versions.site_id", "site_config_versions.version"],
            name="fk_ga4_conversion_daily_config",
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
    date: Mapped[date] = mapped_column(Date, nullable=False)
    raw_path: Mapped[str] = mapped_column(Text, nullable=False)
    channel_group: Mapped[str] = mapped_column(Text, nullable=False)
    event_name: Mapped[str] = mapped_column(Text, nullable=False)
    url_identity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("url_identities.id", ondelete="RESTRICT"),
        nullable=True,
    )
    conversion_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    event_count: Mapped[int] = mapped_column(Integer, nullable=False)
    realized_value_component: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4), nullable=True
    )
    source_currency: Mapped[str | None] = mapped_column(CHAR(3), nullable=True)
    unique_dedupe_claimed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    aggregation_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    row_result_status: Mapped[str] = mapped_column(Text, nullable=False)
    aggregate_count_capability: Mapped[str] = mapped_column(Text, nullable=False)
    event_level_unique_capability: Mapped[str] = mapped_column(Text, nullable=False)
    reasons: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    attribution_revision: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Ga4LandingEventRaw(Base):
    __tablename__ = "ga4_landing_event_raw"
    __table_args__ = (
        CheckConstraint(
            "("
            "has_dedupe_key = TRUE "
            "AND dedupe_key_name IS NOT NULL AND dedupe_key_name <> '' "
            "AND dedupe_key_value IS NOT NULL AND dedupe_key_value <> ''"
            ") OR ("
            "has_dedupe_key = FALSE "
            "AND dedupe_key_name IS NULL "
            "AND dedupe_key_value IS NULL"
            ")",
            name="chk_ga4_raw_dedupe_key_consistency",
        ),
        ForeignKeyConstraint(
            ["site_id", "config_version", "ga4_binding_id"],
            [
                "site_config_versions.site_id",
                "site_config_versions.version",
                "site_config_versions.ga4_binding_id",
            ],
            name="fk_ga4_raw_config_binding",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ga4_binding_id"],
            ["site_google_bindings.id"],
            name="fk_ga4_raw_binding_id",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "site_id",
            "conversion_definition_id",
            "config_version",
            "event_name",
            "dedupe_key_name",
            "dedupe_key_value",
            "id",
            name="uq_ga4_raw_attribution_scope",
        ),
        Index(
            "uq_ga4_event_raw_obs_with_key",
            "site_id",
            "date",
            "raw_path",
            "channel_group",
            "event_name",
            "conversion_definition_id",
            "config_version",
            "dedupe_key_name",
            "dedupe_key_value",
            unique=True,
            postgresql_where=text("has_dedupe_key = TRUE"),
        ),
        Index(
            "uq_ga4_event_raw_obs_no_key",
            "site_id",
            "date",
            "raw_path",
            "channel_group",
            "event_name",
            "conversion_definition_id",
            "config_version",
            "source_observation_id",
            unique=True,
            postgresql_where=text(
                "has_dedupe_key = FALSE AND source_observation_id IS NOT NULL"
            ),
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
    date: Mapped[date] = mapped_column(Date, nullable=False)
    raw_path: Mapped[str] = mapped_column(Text, nullable=False)
    channel_group: Mapped[str] = mapped_column(Text, nullable=False)
    event_name: Mapped[str] = mapped_column(Text, nullable=False)
    conversion_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    dedupe_key_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    dedupe_key_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    has_dedupe_key: Mapped[bool] = mapped_column(
        Boolean,
        Computed(
            "dedupe_key_name IS NOT NULL AND dedupe_key_value IS NOT NULL",
            persisted=True,
        ),
        nullable=False,
    )
    event_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    source_currency: Mapped[str | None] = mapped_column(CHAR(3), nullable=True)
    ga4_binding_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    sync_batch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    property_timezone_at_write: Mapped[str] = mapped_column(Text, nullable=False)
    session_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    session_landing_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_observation_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    counts_toward_known: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Ga4DedupeAttribution(Base):
    __tablename__ = "ga4_dedupe_attribution"
    __table_args__ = (
        UniqueConstraint(
            "site_id",
            "conversion_definition_id",
            "config_version",
            "event_name",
            "dedupe_key_name",
            "dedupe_key_value",
            name="uq_ga4_dedupe_attribution_scope",
        ),
        ForeignKeyConstraint(
            ["site_id", "config_version"],
            ["site_config_versions.site_id", "site_config_versions.version"],
            name="fk_ga4_dedupe_attribution_config",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["winner_raw_event_id"],
            ["ga4_landing_event_raw.id"],
            name="fk_ga4_dedupe_attribution_winner_raw",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            [
                "site_id",
                "conversion_definition_id",
                "config_version",
                "event_name",
                "dedupe_key_name",
                "dedupe_key_value",
                "winner_raw_event_id",
            ],
            [
                "ga4_landing_event_raw.site_id",
                "ga4_landing_event_raw.conversion_definition_id",
                "ga4_landing_event_raw.config_version",
                "ga4_landing_event_raw.event_name",
                "ga4_landing_event_raw.dedupe_key_name",
                "ga4_landing_event_raw.dedupe_key_value",
                "ga4_landing_event_raw.id",
            ],
            name="fk_ga4_dedupe_attribution_winner_scope",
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
    conversion_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    event_name: Mapped[str] = mapped_column(Text, nullable=False)
    dedupe_key_name: Mapped[str] = mapped_column(Text, nullable=False)
    dedupe_key_value: Mapped[str] = mapped_column(Text, nullable=False)
    winner_raw_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    winner_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    winner_raw_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    winner_channel_group: Mapped[str | None] = mapped_column(Text, nullable=True)
    attribution_method: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    conflict_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    attribution_epoch: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Ga4AttributionRevision(Base):
    __tablename__ = "ga4_attribution_revision"
    __table_args__ = (
        ForeignKeyConstraint(
            ["site_id", "config_version"],
            ["site_config_versions.site_id", "site_config_versions.version"],
            name="fk_ga4_attribution_revision_config",
            ondelete="RESTRICT",
        ),
    )

    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    conversion_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True
    )
    config_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Ga4RecomputeOutbox(Base):
    __tablename__ = "ga4_recompute_outbox"
    __table_args__ = (
        ForeignKeyConstraint(
            ["site_id", "config_version"],
            ["site_config_versions.site_id", "site_config_versions.version"],
            name="fk_ga4_recompute_outbox_config",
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
    conversion_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    affected_dates: Mapped[list[date]] = mapped_column(ARRAY(Date), nullable=False)
    affected_dates_hash: Mapped[str] = mapped_column(Text, nullable=False)
    payload_version: Mapped[int] = mapped_column(Integer, nullable=False)
    attribution_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    successor_outbox_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ga4_recompute_outbox.id", ondelete="RESTRICT"),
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


class Ga4DefinitionDateStatus(Base):
    __tablename__ = "ga4_definition_date_status"
    __table_args__ = (
        UniqueConstraint(
            "site_id",
            "date",
            "conversion_definition_id",
            "config_version",
            name="uq_ga4_definition_date_status",
        ),
        ForeignKeyConstraint(
            ["site_id", "config_version"],
            ["site_config_versions.site_id", "site_config_versions.version"],
            name="fk_ga4_definition_date_status_config",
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
    date: Mapped[date] = mapped_column(Date, nullable=False)
    conversion_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_counting_mode: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    aggregate_count_capability: Mapped[str] = mapped_column(Text, nullable=False)
    event_level_unique_capability: Mapped[str] = mapped_column(Text, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class Ga4DedupeScopeProof(Base):
    __tablename__ = "ga4_dedupe_scope_proof"
    __table_args__ = (
        ForeignKeyConstraint(
            ["site_id", "config_version"],
            ["site_config_versions.site_id", "site_config_versions.version"],
            name="fk_ga4_dedupe_scope_proof_config",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ga4_binding_id"],
            ["site_google_bindings.id"],
            name="fk_ga4_dedupe_scope_proof_binding",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["site_id", "ga4_binding_version", "ga4_binding_id"],
            [
                "site_google_bindings.site_id",
                "site_google_bindings.binding_version",
                "site_google_bindings.id",
            ],
            name="fk_ga4_dedupe_scope_proof_binding_composite",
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
    conversion_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    ga4_binding_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ga4_binding_version: Mapped[int] = mapped_column(Integer, nullable=False)
    scope_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    scope_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    reconciliation_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_dataset: Mapped[str] = mapped_column(Text, nullable=False)
    source_coverage_fingerprint: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reconciled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class Ga4DedupeScopeCoverageHead(Base):
    __tablename__ = "ga4_dedupe_scope_coverage_head"
    __table_args__ = (
        ForeignKeyConstraint(
            ["site_id", "config_version"],
            ["site_config_versions.site_id", "site_config_versions.version"],
            name="fk_ga4_dedupe_scope_head_config",
            ondelete="RESTRICT",
        ),
    )

    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    conversion_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True
    )
    config_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    current_proof_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ga4_dedupe_scope_proof.id", ondelete="RESTRICT"),
        nullable=True,
    )
    is_stale: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
