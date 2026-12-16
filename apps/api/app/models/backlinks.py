"""Phase-3 backlink tables (DATA_DICTIONARY_PHASE3 ERRATA-1)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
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


class BacklinkImportScope(Base):
    __tablename__ = "backlink_import_scopes"
    __table_args__ = (
        UniqueConstraint(
            "site_id",
            "source_provider",
            "extraction_scope_hash",
            "competitor_key",
            name="uq_backlink_import_scopes_identity",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    source_provider: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_scope_hash: Mapped[str] = mapped_column(Text, nullable=False)
    competitor_key: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    next_generation: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    current_generation: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BacklinkImportJob(Base):
    __tablename__ = "backlink_import_jobs"
    __table_args__ = (
        UniqueConstraint("site_id", "id", name="uq_backlink_import_jobs_site_id"),
        CheckConstraint(
            "status IN ('queued','running','failed','published','rolled_back')",
            name="ck_backlink_import_jobs_status",
        ),
        CheckConstraint(
            "import_mode IN ('full_snapshot','incremental_merge')",
            name="ck_backlink_import_jobs_mode",
        ),
        CheckConstraint(
            "source_provider IN ('gsc','competitor_csv','manual_csv','gsc_api')",
            name="ck_backlink_import_jobs_provider",
        ),
        CheckConstraint(
            "export_kind IN ("
            "'gsc_top_linked_pages','gsc_linking_sites','competitor_csv','manual_csv'"
            ")",
            name="ck_backlink_import_jobs_export_kind",
        ),
        Index(
            "uq_backlink_jobs_idempotent_published",
            "site_id",
            "source_provider",
            "extraction_scope_hash",
            "competitor_key",
            "file_fingerprint",
            unique=True,
            postgresql_where=text(
                "status = 'published' AND force_reimport IS NOT TRUE"
            ),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    source_provider: Mapped[str] = mapped_column(Text, nullable=False)
    export_kind: Mapped[str] = mapped_column(Text, nullable=False)
    import_mode: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_scope: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    extraction_scope_hash: Mapped[str] = mapped_column(Text, nullable=False)
    scope_hash_algorithm: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'sha256_v1'")
    )
    competitor_key: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    is_sampled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    source_snapshot_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    file_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    force_reimport: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    generation: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_token: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("3"))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BacklinkEdge(Base):
    __tablename__ = "backlink_edges"
    __table_args__ = (
        UniqueConstraint("site_id", "id", name="uq_backlink_edges_site_id"),
        ForeignKeyConstraint(
            ["site_id", "import_job_id"],
            ["backlink_import_jobs.site_id", "backlink_import_jobs.id"],
            name="fk_backlink_edges_job",
            ondelete="CASCADE",
        ),
        Index(
            "uq_backlink_edges_scope_row",
            "site_id",
            "source_provider",
            "extraction_scope_hash",
            "competitor_key",
            "generation",
            "raw_row_hash",
            unique=True,
        ),
        CheckConstraint(
            "freshness_status IN ('fresh','stale','unknown')",
            name="ck_backlink_edges_freshness",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    import_job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    source_provider: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_scope_hash: Mapped[str] = mapped_column(Text, nullable=False)
    competitor_key: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    export_kind: Mapped[str] = mapped_column(Text, nullable=False)
    from_domain_raw: Mapped[str] = mapped_column(Text, nullable=False)
    from_domain: Mapped[str] = mapped_column(Text, nullable=False)
    domain_norm_version: Mapped[str] = mapped_column(Text, nullable=False)
    psl_version: Mapped[str] = mapped_column(Text, nullable=False)
    to_url: Mapped[str] = mapped_column(Text, nullable=False)
    to_url_identity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("url_identities.id", ondelete="SET NULL"),
        nullable=True,
    )
    identity_rules_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    freshness_status: Mapped[str] = mapped_column(Text, nullable=False)
    last_seen_at_source: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    raw_row_hash: Mapped[str] = mapped_column(Text, nullable=False)


class BacklinkPageObservation(Base):
    __tablename__ = "backlink_page_observations"
    __table_args__ = (
        UniqueConstraint("site_id", "id", name="uq_backlink_page_obs_site_id"),
        ForeignKeyConstraint(
            ["site_id", "import_job_id"],
            ["backlink_import_jobs.site_id", "backlink_import_jobs.id"],
            name="fk_backlink_page_obs_job",
            ondelete="CASCADE",
        ),
        Index(
            "uq_backlink_page_obs_scope",
            "site_id",
            "source_provider",
            "extraction_scope_hash",
            "competitor_key",
            "generation",
            "url_identity_id",
            unique=True,
        ),
        CheckConstraint(
            "page_observation_status IN ("
            "'observed_with_links','not_in_sample','unknown','observed_zero'"
            ")",
            name="ck_backlink_page_obs_status",
        ),
        CheckConstraint(
            "source_provider <> 'gsc' OR page_observation_status <> 'observed_zero'",
            name="ck_backlink_page_obs_no_gsc_zero",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    import_job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    source_provider: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_scope_hash: Mapped[str] = mapped_column(Text, nullable=False)
    competitor_key: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    url_identity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("url_identities.id", ondelete="RESTRICT"),
        nullable=False,
    )
    page_observation_status: Mapped[str] = mapped_column(Text, nullable=False)
    has_linking_sites_sample: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    referring_domain_count: Mapped[int | None] = mapped_column(Integer, nullable=True)


class BacklinkCoverage(Base):
    __tablename__ = "backlink_coverage"
    __table_args__ = (
        UniqueConstraint("site_id", "id", name="uq_backlink_coverage_site_id"),
        ForeignKeyConstraint(
            ["site_id", "import_job_id"],
            ["backlink_import_jobs.site_id", "backlink_import_jobs.id"],
            name="fk_backlink_coverage_job",
            ondelete="CASCADE",
        ),
        Index(
            "uq_backlink_coverage_scope_gen",
            "site_id",
            "source_provider",
            "extraction_scope_hash",
            "competitor_key",
            "generation",
            unique=True,
        ),
        Index(
            "uq_backlink_coverage_one_current",
            "site_id",
            "source_provider",
            "extraction_scope_hash",
            "competitor_key",
            unique=True,
            postgresql_where=text("is_current IS TRUE"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    import_job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    source_provider: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_scope_hash: Mapped[str] = mapped_column(Text, nullable=False)
    competitor_key: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    export_kind: Mapped[str] = mapped_column(Text, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    is_sampled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    source_snapshot_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    edge_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    page_observation_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BacklinkCompetitorSet(Base):
    __tablename__ = "backlink_competitor_sets"
    __table_args__ = (
        UniqueConstraint(
            "site_id",
            "competitor_key",
            "extraction_scope_hash",
            "generation",
            name="uq_backlink_competitor_sets_scope_gen",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    competitor_key: Mapped[str] = mapped_column(Text, nullable=False)
    source_provider: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_scope_hash: Mapped[str] = mapped_column(Text, nullable=False)
    import_job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    domain_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
