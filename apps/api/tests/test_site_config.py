"""Immutable site config snapshots + transactional versioning (Task 7)."""

from __future__ import annotations

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

DEFAULT_RULES = {
    "preferred_host": "www.example.com",
    "strip_params": ["utm_source"],
    "trailing_slash": "strip",
}


def _lead_def(*, fixed_value: float, def_id: uuid.UUID | None = None) -> dict:
    return {
        "id": str(def_id or uuid.uuid4()),
        "name": "lead_form",
        "event_name": "generate_lead",
        "counting_mode": "event_count",
        "value_source": "fixed",
        "fixed_value": fixed_value,
        "value_currency": "USD",
        "necessary": True,
        "effective_from": "2026-01-01",
        "effective_to": None,
    }


@pytest.fixture(scope="module")
def config_db_engine():
    from alembic import command
    from alembic.config import Config

    from app.config import get_settings

    os.environ["DATABASE_URL"] = DATABASE_URL
    get_settings.cache_clear()

    eng = create_engine(DATABASE_URL, pool_pre_ping=True)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS citext"))
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto"'))

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
    command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture
def db(config_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import Site

    get_settings.cache_clear()
    reset_db_state()

    factory = sessionmaker(bind=config_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    site = Site(
        id=uuid.uuid4(),
        name="Example",
        domain=f"ex-{uuid.uuid4().hex[:8]}.com",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["www.example.com", "example.com"],
    )
    session.add(site)
    session.flush()
    session.info["site"] = site
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _seed_binding_and_rules(db: Session, site_id: uuid.UUID):
    from app.models import SiteGoogleBinding
    from app.services.url_identity import create_or_advance_identity_rules

    rules = create_or_advance_identity_rules(
        db, site_id=site_id, rules=DEFAULT_RULES, algorithm_version="norm-v1"
    )
    binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site_id,
        ga4_property_id="properties/123",
        ga4_property_currency="USD",
        ga4_property_timezone="UTC",
        binding_version=1,
    )
    db.add(binding)
    db.flush()
    return rules, binding


@requires_postgres
def test_save_creates_version_and_live_rows(db: Session):
    from app.models import BusinessProfile, MoneyPage, SiteConfigVersion
    from app.services.site_config import save_site_config

    site = db.info["site"]
    rules, binding = _seed_binding_and_rules(db, site.id)
    def_id = uuid.uuid4()

    cfg = save_site_config(
        db,
        site_id=site.id,
        business_profile={"name": "Acme", "industry": "saas"},
        conversion_definitions=[_lead_def(fixed_value=100, def_id=def_id)],
        money_pages=[
            {"raw_url": "https://www.example.com/pricing", "category": "product", "notes": None}
        ],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )

    assert cfg.version == 1
    assert cfg.ga4_binding_id == binding.id
    assert cfg.ga4_binding_version == binding.binding_version
    assert cfg.snapshot_json["conversion_definitions"][0]["fixed_value"] == 100

    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.site_id == site.id))
    assert profile is not None
    assert profile.profile_json["name"] == "Acme"

    pages = list(db.scalars(select(MoneyPage).where(MoneyPage.site_id == site.id)))
    assert len(pages) == 1
    assert pages[0].category == "product"

    versions = list(
        db.scalars(select(SiteConfigVersion).where(SiteConfigVersion.site_id == site.id))
    )
    assert len(versions) == 1


@requires_postgres
def test_old_snapshot_fixed_value_unchanged_after_resave(db: Session):
    from app.models import SiteConfigVersion
    from app.services.site_config import load_config_version, save_site_config

    site = db.info["site"]
    rules, binding = _seed_binding_and_rules(db, site.id)
    def_id = uuid.uuid4()

    v1 = save_site_config(
        db,
        site_id=site.id,
        business_profile={"name": "Acme"},
        conversion_definitions=[_lead_def(fixed_value=100, def_id=def_id)],
        money_pages=[],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    assert v1.version == 1

    v2 = save_site_config(
        db,
        site_id=site.id,
        business_profile={"name": "Acme"},
        conversion_definitions=[_lead_def(fixed_value=250, def_id=def_id)],
        money_pages=[],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    assert v2.version == 2
    assert v2.snapshot_json["conversion_definitions"][0]["fixed_value"] == 250

    pinned = load_config_version(db, site_id=site.id, version=1)
    assert pinned["conversion_definitions"][0]["fixed_value"] == 100

    row = db.scalar(
        select(SiteConfigVersion).where(
            SiteConfigVersion.site_id == site.id,
            SiteConfigVersion.version == 1,
        )
    )
    assert row is not None
    assert row.snapshot_json["conversion_definitions"][0]["fixed_value"] == 100
    assert row.snapshot_hash == v1.snapshot_hash


@requires_postgres
def test_recompute_from_specified_version(db: Session):
    from app.services.site_config import (
        recompute_from_config_version,
        save_site_config,
    )

    site = db.info["site"]
    rules, binding = _seed_binding_and_rules(db, site.id)
    def_id = uuid.uuid4()

    save_site_config(
        db,
        site_id=site.id,
        business_profile={"name": "Acme"},
        conversion_definitions=[_lead_def(fixed_value=100, def_id=def_id)],
        money_pages=[
            {"raw_url": "https://www.example.com/buy", "category": "product", "notes": "v1"}
        ],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    save_site_config(
        db,
        site_id=site.id,
        business_profile={"name": "Acme2"},
        conversion_definitions=[_lead_def(fixed_value=999, def_id=def_id)],
        money_pages=[
            {"raw_url": "https://www.example.com/other", "category": "lead", "notes": "v2"}
        ],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )

    reconstructed = recompute_from_config_version(db, site_id=site.id, version=1)
    assert reconstructed["business_profile"]["name"] == "Acme"
    assert reconstructed["conversion_definitions"][0]["fixed_value"] == 100
    assert reconstructed["money_pages"][0]["raw_url"] == "https://www.example.com/buy"
    assert reconstructed["ga4_binding_id"] == str(binding.id)
    assert reconstructed["ga4_binding_version"] == 1
    assert reconstructed["identity_rules_version"] == rules.version


@requires_postgres
def test_site_config_versions_immutable(db: Session):
    from app.models import SiteConfigVersion
    from app.services.site_config import save_site_config

    site = db.info["site"]
    rules, binding = _seed_binding_and_rules(db, site.id)
    v1 = save_site_config(
        db,
        site_id=site.id,
        business_profile={"name": "Acme"},
        conversion_definitions=[_lead_def(fixed_value=100)],
        money_pages=[],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )

    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text(
                    "UPDATE site_config_versions SET snapshot_hash = 'tampered' WHERE id = :id"
                ),
                {"id": v1.id},
            )
            db.flush()

    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text("DELETE FROM site_config_versions WHERE id = :id"),
                {"id": v1.id},
            )
            db.flush()

    still = db.get(SiteConfigVersion, v1.id)
    assert still is not None
    assert still.snapshot_hash == v1.snapshot_hash


@requires_postgres
def test_rejects_value_currency_mismatch(db: Session):
    from app.services.site_config import CurrencyMismatchError, save_site_config

    site = db.info["site"]
    rules, binding = _seed_binding_and_rules(db, site.id)
    bad = _lead_def(fixed_value=100)
    bad["value_currency"] = "EUR"

    with pytest.raises(CurrencyMismatchError):
        save_site_config(
            db,
            site_id=site.id,
            business_profile={"name": "Acme"},
            conversion_definitions=[bad],
            money_pages=[],
            identity_rules_version=rules.version,
            ga4_binding_id=binding.id,
            ga4_binding_version=binding.binding_version,
        )


@requires_postgres
def test_concurrent_saves_allocate_versions_1_and_2(config_db_engine):
    """Two concurrent saves under site FOR UPDATE → versions {1, 2}."""
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import Site, SiteConfigVersion, SiteGoogleBinding
    from app.services.site_config import save_site_config
    from app.services.url_identity import create_or_advance_identity_rules

    get_settings.cache_clear()
    reset_db_state()

    factory = sessionmaker(bind=config_db_engine, autoflush=False, autocommit=False)
    setup = factory()
    site = Site(
        id=uuid.uuid4(),
        name="Concurrent",
        domain=f"conc-{uuid.uuid4().hex[:8]}.com",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["www.example.com"],
    )
    setup.add(site)
    setup.flush()
    rules = create_or_advance_identity_rules(
        setup, site_id=site.id, rules=DEFAULT_RULES, algorithm_version="norm-v1"
    )
    binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site.id,
        ga4_property_id="properties/999",
        ga4_property_currency="USD",
        ga4_property_timezone="UTC",
        binding_version=1,
    )
    setup.add(binding)
    setup.commit()
    site_id = site.id
    rules_version = rules.version
    binding_id = binding.id
    binding_version = binding.binding_version
    setup.close()

    barrier = threading.Barrier(2)
    results: list[int] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker(fixed: float) -> None:
        session = factory()
        try:
            barrier.wait(timeout=10)
            cfg = save_site_config(
                session,
                site_id=site_id,
                business_profile={"name": f"save-{fixed}"},
                conversion_definitions=[_lead_def(fixed_value=fixed)],
                money_pages=[],
                identity_rules_version=rules_version,
                ga4_binding_id=binding_id,
                ga4_binding_version=binding_version,
            )
            session.commit()
            with lock:
                results.append(cfg.version)
        except BaseException as exc:  # noqa: BLE001 — collect for assertion
            session.rollback()
            with lock:
                errors.append(exc)
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(worker, 100.0), pool.submit(worker, 200.0)]
        for f in futs:
            f.result(timeout=30)

    assert errors == [], f"workers failed: {errors}"
    assert sorted(results) == [1, 2]

    verify = factory()
    versions = list(
        verify.scalars(
            select(SiteConfigVersion)
            .where(SiteConfigVersion.site_id == site_id)
            .order_by(SiteConfigVersion.version)
        )
    )
    verify.close()
    assert [v.version for v in versions] == [1, 2]
    fixed_values = {
        v.version: v.snapshot_json["conversion_definitions"][0]["fixed_value"]
        for v in versions
    }
    assert set(fixed_values.values()) == {100, 200}

    reset_db_state()
    get_settings.cache_clear()
