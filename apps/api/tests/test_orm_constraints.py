"""Constraint tests for frozen DATA_DICTIONARY (Task 2).

Requires Postgres. Skip when DATABASE_URL is unreachable.
"""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    # 与其他测试统一：默认指向独立测试库，禁止对开发库 DROP SCHEMA
    "postgresql+psycopg://postgres:postgres@localhost:5432/website_intelligence_test",
)


def _postgres_available() -> bool:
    engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2},
    )
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
    finally:
        engine.dispose()


pytestmark = pytest.mark.skipif(
    not _postgres_available(),
    reason="Postgres unavailable (Docker daemon down or DB not reachable)",
)


@pytest.fixture(scope="module")
def engine():
    from alembic import command
    from alembic.config import Config

    eng = create_engine(DATABASE_URL, pool_pre_ping=True)
    # Wipe public schema then migrate fresh for constraint suite.
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS citext"))
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto"'))

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
    # Ensure settings pick up same URL for env.py
    os.environ["DATABASE_URL"] = DATABASE_URL
    from app.config import get_settings

    get_settings.cache_clear()
    command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine):
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = SessionLocal()
    try:
        yield session
        session.rollback()
    finally:
        session.close()


def _site(db: Session):
    from app.models import Site

    site = Site(
        id=uuid.uuid4(),
        name="Test",
        domain=f"example-{uuid.uuid4().hex[:8]}.com",
        timezone="Asia/Shanghai",
        currency="USD",
    )
    db.add(site)
    db.flush()
    return site


def _binding(db: Session, site, version: int = 1):
    from app.models import SiteGoogleBinding

    binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site.id,
        ga4_property_id="properties/123",
        ga4_property_currency="USD",
        ga4_property_timezone="Asia/Shanghai",
        binding_version=version,
    )
    db.add(binding)
    db.flush()
    return binding


def _identity_rules(db: Session, site, version: int = 1):
    from app.models import IdentityRuleVersion

    row = IdentityRuleVersion(
        id=uuid.uuid4(),
        site_id=site.id,
        version=version,
        rules_json={"preferred_host": "www.example.com"},
        normalization_algorithm_version="norm-v1",
        rules_hash="hash-1",
    )
    db.add(row)
    db.flush()
    return row


def _config(db: Session, site, binding, identity, version: int = 1):
    from app.models import SiteConfigVersion

    cfg = SiteConfigVersion(
        id=uuid.uuid4(),
        site_id=site.id,
        version=version,
        snapshot_json={"definitions": []},
        snapshot_hash="snap-1",
        identity_rules_version=identity.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    db.add(cfg)
    db.flush()
    return cfg


def _raw(
    db: Session,
    *,
    site,
    cfg,
    binding,
    dedupe_key_name: str | None,
    dedupe_key_value: str | None,
    source_observation_id: str | None = None,
    event_name: str = "purchase",
    definition_id: uuid.UUID | None = None,
):
    from app.models import Ga4LandingEventRaw

    row = Ga4LandingEventRaw(
        id=uuid.uuid4(),
        site_id=site.id,
        date=date(2026, 11, 1),
        raw_path="/a",
        channel_group="Organic Search",
        event_name=event_name,
        conversion_definition_id=definition_id or uuid.uuid4(),
        config_version=cfg.version,
        dedupe_key_name=dedupe_key_name,
        dedupe_key_value=dedupe_key_value,
        event_value=Decimal("1.0000"),
        source_currency="USD",
        ga4_binding_id=binding.id,
        sync_batch_id=uuid.uuid4(),
        property_timezone_at_write="Asia/Shanghai",
        source_observation_id=source_observation_id,
        observed_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.flush()
    return row


class TestBindingAndConfigFKs:
    def test_binding_unique_site_version_and_composite_with_id(self, engine):
        insp = inspect(engine)
        uqs = {tuple(sorted(u["column_names"])) for u in insp.get_unique_constraints("site_google_bindings")}
        # Also consider unique indexes
        for ix in insp.get_indexes("site_google_bindings"):
            if ix.get("unique"):
                uqs.add(tuple(sorted(ix["column_names"])))
        assert ("binding_version", "site_id") in uqs
        assert ("binding_version", "id", "site_id") in uqs

    def test_config_composite_fk_to_binding(self, db):
        site = _site(db)
        binding = _binding(db, site, version=1)
        identity = _identity_rules(db, site)
        # Wrong: binding_version does not match binding.id row
        from app.models import SiteConfigVersion

        bad = SiteConfigVersion(
            id=uuid.uuid4(),
            site_id=site.id,
            version=1,
            snapshot_json={},
            snapshot_hash="x",
            identity_rules_version=identity.version,
            ga4_binding_id=binding.id,
            ga4_binding_version=999,
        )
        db.add(bad)
        with pytest.raises(IntegrityError):
            db.flush()

    def test_config_uk_includes_ga4_binding_id(self, engine):
        insp = inspect(engine)
        uqs = {tuple(sorted(u["column_names"])) for u in insp.get_unique_constraints("site_config_versions")}
        for ix in insp.get_indexes("site_config_versions"):
            if ix.get("unique"):
                uqs.add(tuple(sorted(ix["column_names"])))
        assert ("site_id", "version") in uqs or ("version", "site_id") in uqs
        assert ("ga4_binding_id", "site_id", "version") in uqs


class TestRawGeneratedAndCheck:
    def test_has_dedupe_key_generated_true(self, db):
        site = _site(db)
        binding = _binding(db, site)
        identity = _identity_rules(db, site)
        cfg = _config(db, site, binding, identity)
        raw = _raw(
            db,
            site=site,
            cfg=cfg,
            binding=binding,
            dedupe_key_name="transaction_id",
            dedupe_key_value="T-1",
        )
        db.refresh(raw)
        assert raw.has_dedupe_key is True

    def test_has_dedupe_key_generated_false(self, db):
        site = _site(db)
        binding = _binding(db, site)
        identity = _identity_rules(db, site)
        cfg = _config(db, site, binding, identity)
        raw = _raw(
            db,
            site=site,
            cfg=cfg,
            binding=binding,
            dedupe_key_name=None,
            dedupe_key_value=None,
            source_observation_id="obs-1",
        )
        db.refresh(raw)
        assert raw.has_dedupe_key is False

    def test_empty_string_dedupe_key_rejected(self, db):
        site = _site(db)
        binding = _binding(db, site)
        identity = _identity_rules(db, site)
        cfg = _config(db, site, binding, identity)
        with pytest.raises(IntegrityError):
            _raw(
                db,
                site=site,
                cfg=cfg,
                binding=binding,
                dedupe_key_name="",
                dedupe_key_value="x",
            )

    def test_partial_key_name_only_rejected(self, db):
        site = _site(db)
        binding = _binding(db, site)
        identity = _identity_rules(db, site)
        cfg = _config(db, site, binding, identity)
        with pytest.raises(IntegrityError):
            _raw(
                db,
                site=site,
                cfg=cfg,
                binding=binding,
                dedupe_key_name="transaction_id",
                dedupe_key_value=None,
            )

    def test_raw_composite_fk_requires_config_binding(self, db):
        site = _site(db)
        binding = _binding(db, site, version=1)
        other = _binding(db, site, version=2)
        identity = _identity_rules(db, site)
        cfg = _config(db, site, binding, identity)
        with pytest.raises(IntegrityError):
            _raw(
                db,
                site=site,
                cfg=cfg,
                binding=other,  # wrong binding for this config
                dedupe_key_name="k",
                dedupe_key_value="v",
            )

    def test_partial_unique_with_key(self, db):
        site = _site(db)
        binding = _binding(db, site)
        identity = _identity_rules(db, site)
        cfg = _config(db, site, binding, identity)
        def_id = uuid.uuid4()
        _raw(
            db,
            site=site,
            cfg=cfg,
            binding=binding,
            dedupe_key_name="transaction_id",
            dedupe_key_value="dup",
            definition_id=def_id,
        )
        with pytest.raises(IntegrityError):
            _raw(
                db,
                site=site,
                cfg=cfg,
                binding=binding,
                dedupe_key_name="transaction_id",
                dedupe_key_value="dup",
                definition_id=def_id,
            )

    def test_no_key_rows_not_collapsed_by_nulls_not_distinct(self, db):
        """Two no-key rows without observation_id must both insert (no NULLS NOT DISTINCT)."""
        site = _site(db)
        binding = _binding(db, site)
        identity = _identity_rules(db, site)
        cfg = _config(db, site, binding, identity)
        def_id = uuid.uuid4()
        _raw(
            db,
            site=site,
            cfg=cfg,
            binding=binding,
            dedupe_key_name=None,
            dedupe_key_value=None,
            source_observation_id=None,
            definition_id=def_id,
        )
        # Second identical no-key row without observation_id must succeed
        _raw(
            db,
            site=site,
            cfg=cfg,
            binding=binding,
            dedupe_key_name=None,
            dedupe_key_value=None,
            source_observation_id=None,
            definition_id=def_id,
        )

    def test_partial_unique_no_key_with_observation_id(self, db):
        site = _site(db)
        binding = _binding(db, site)
        identity = _identity_rules(db, site)
        cfg = _config(db, site, binding, identity)
        def_id = uuid.uuid4()
        _raw(
            db,
            site=site,
            cfg=cfg,
            binding=binding,
            dedupe_key_name=None,
            dedupe_key_value=None,
            source_observation_id="obs-same",
            definition_id=def_id,
        )
        with pytest.raises(IntegrityError):
            _raw(
                db,
                site=site,
                cfg=cfg,
                binding=binding,
                dedupe_key_name=None,
                dedupe_key_value=None,
                source_observation_id="obs-same",
                definition_id=def_id,
            )


class TestConversionAndAttribution:
    def test_conversion_daily_has_no_binding_id_column(self, engine):
        insp = inspect(engine)
        cols = {c["name"] for c in insp.get_columns("ga4_conversion_daily")}
        assert "ga4_binding_id" not in cols

    def test_conversion_daily_fk_to_config(self, db):
        site = _site(db)
        from app.models import Ga4ConversionDaily

        row = Ga4ConversionDaily(
            id=uuid.uuid4(),
            site_id=site.id,
            date=date(2026, 11, 1),
            raw_path="/a",
            channel_group="Organic Search",
            event_name="purchase",
            conversion_definition_id=uuid.uuid4(),
            config_version=99,  # missing config
            event_count=1,
            row_result_status="unknown",
            aggregate_count_capability="unknown",
            event_level_unique_capability="unknown",
        )
        db.add(row)
        with pytest.raises(IntegrityError):
            db.flush()

    def test_attribution_fk_to_config_and_winner_restrict(self, db):
        site = _site(db)
        binding = _binding(db, site)
        identity = _identity_rules(db, site)
        cfg = _config(db, site, binding, identity)
        def_id = uuid.uuid4()
        raw = _raw(
            db,
            site=site,
            cfg=cfg,
            binding=binding,
            dedupe_key_name="transaction_id",
            dedupe_key_value="W1",
            definition_id=def_id,
            event_name="purchase",
        )
        from app.models import Ga4DedupeAttribution

        attr = Ga4DedupeAttribution(
            id=uuid.uuid4(),
            site_id=site.id,
            conversion_definition_id=def_id,
            config_version=cfg.version,
            event_name="purchase",
            dedupe_key_name="transaction_id",
            dedupe_key_value="W1",
            winner_raw_event_id=raw.id,
            winner_date=raw.date,
            winner_raw_path=raw.raw_path,
            winner_channel_group=raw.channel_group,
            attribution_method="session_landing",
            status="attributed",
            attribution_epoch=1,
        )
        db.add(attr)
        db.flush()

        # ON DELETE RESTRICT: cannot delete referenced raw
        db.delete(raw)
        with pytest.raises(IntegrityError):
            db.flush()

    def test_attribution_revision_pk_and_fk(self, db):
        site = _site(db)
        binding = _binding(db, site)
        identity = _identity_rules(db, site)
        cfg = _config(db, site, binding, identity)
        from app.models import Ga4AttributionRevision

        rev = Ga4AttributionRevision(
            site_id=site.id,
            conversion_definition_id=uuid.uuid4(),
            config_version=cfg.version,
            revision=1,
        )
        db.add(rev)
        db.flush()

        bad = Ga4AttributionRevision(
            site_id=site.id,
            conversion_definition_id=uuid.uuid4(),
            config_version=404,
            revision=1,
        )
        db.add(bad)
        with pytest.raises(IntegrityError):
            db.flush()


class TestCoverageAndVersions:
    def test_coverage_history_append_only_table_exists(self, engine):
        insp = inspect(engine)
        assert "source_date_coverage_history" in insp.get_table_names()
        assert "source_date_coverage" in insp.get_table_names()

    def test_identity_rule_version_restrict_when_config_refs(self, db):
        site = _site(db)
        binding = _binding(db, site)
        identity = _identity_rules(db, site)
        _config(db, site, binding, identity)
        db.delete(identity)
        with pytest.raises(IntegrityError):
            db.flush()

    def test_scope_proof_and_head_tables(self, engine):
        insp = inspect(engine)
        assert "ga4_dedupe_scope_proof" in insp.get_table_names()
        assert "ga4_dedupe_scope_coverage_head" in insp.get_table_names()

    def test_audit_events_no_site_fk(self, engine):
        insp = inspect(engine)
        fks = insp.get_foreign_keys("audit_events")
        referred = {fk["referred_table"] for fk in fks}
        assert "sites" not in referred

    def test_sync_jobs_partial_unique_active(self, db):
        site = _site(db)
        from app.models import SyncJob

        db.add(
            SyncJob(
                id=uuid.uuid4(),
                site_id=site.id,
                source="gsc",
                status="pending",
            )
        )
        db.flush()
        db.add(
            SyncJob(
                id=uuid.uuid4(),
                site_id=site.id,
                source="gsc",
                status="running",
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()


class TestSchemaPresence:
    EXPECTED_TABLES = {
        "users",
        "sites",
        "google_credentials",
        "site_google_bindings",
        "oauth_states",
        "identity_rule_versions",
        "url_relation_versions",
        "site_config_versions",
        "business_profiles",
        "money_pages",
        "url_identities",
        "url_relations",
        "url_match_issues",
        "gsc_page_daily",
        "gsc_query_daily",
        "gsc_query_page_daily",
        "ga4_landing_event_daily",
        "ga4_conversion_daily",
        "ga4_landing_event_raw",
        "ga4_dedupe_attribution",
        "ga4_attribution_revision",
        "ga4_recompute_outbox",
        "value_recompute_queue",
        "ga4_definition_date_status",
        "source_date_coverage",
        "source_date_coverage_history",
        "ga4_dedupe_scope_proof",
        "ga4_dedupe_scope_coverage_head",
        "site_value_head",
        "page_value_snapshots",
        "page_value_rows",
        "sync_jobs",
        "crawl_jobs",
        "crawl_urls",
        "audit_events",
    }

    def test_all_dictionary_tables_exist(self, engine):
        insp = inspect(engine)
        tables = set(insp.get_table_names())
        missing = self.EXPECTED_TABLES - tables
        assert not missing, f"missing tables: {sorted(missing)}"

    def test_raw_has_generated_column(self, engine):
        insp = inspect(engine)
        cols = {c["name"]: c for c in insp.get_columns("ga4_landing_event_raw")}
        assert "has_dedupe_key" in cols
        # SQLAlchemy may expose computed; also verify via pg catalog
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT is_generated
                    FROM information_schema.columns
                    WHERE table_name = 'ga4_landing_event_raw'
                      AND column_name = 'has_dedupe_key'
                    """
                )
            ).one()
        assert row[0] == "ALWAYS"
