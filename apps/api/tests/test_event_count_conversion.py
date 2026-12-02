"""event_count landing_event_daily → ga4_conversion_daily materialization."""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

DAY = date(2026, 11, 15)


@pytest.fixture(scope="module")
def eng():
    from alembic import command
    from alembic.config import Config

    from app.config import get_settings

    os.environ["DATABASE_URL"] = DATABASE_URL
    get_settings.cache_clear()
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS citext"))
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto"'))
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
    command.upgrade(cfg, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def db(eng) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import Ga4LandingEventDaily, Site, SiteGoogleBinding
    from app.services.site_config import save_site_config
    from app.services.url_identity import create_or_advance_identity_rules

    get_settings.cache_clear()
    reset_db_state()
    factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    site = Site(
        id=uuid.uuid4(),
        name="EC",
        domain="shop.example",
        timezone="America/New_York",
        currency="USD",
        allowed_hosts=["shop.example"],
    )
    session.add(site)
    session.flush()
    rules = create_or_advance_identity_rules(
        session,
        site_id=site.id,
        rules={
            "preferred_host": "shop.example",
            "strip_params": ["utm_source"],
            "trailing_slash": "strip",
        },
        algorithm_version="norm-v1",
    )
    binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site.id,
        ga4_property_id="properties/1",
        ga4_property_currency="USD",
        ga4_property_timezone="America/New_York",
        binding_version=1,
    )
    session.add(binding)
    session.flush()
    def_id = uuid.uuid4()
    cfg = save_site_config(
        session,
        site_id=site.id,
        business_profile={"name": "EC"},
        conversion_definitions=[
            {
                "id": str(def_id),
                "name": "ATC",
                "event_name": "add_to_cart",
                "counting_mode": "event_count",
                "value_source": "fixed",
                "fixed_value": 2,
                "value_currency": "USD",
                "necessary": False,
            }
        ],
        money_pages=[],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    landing = Ga4LandingEventDaily(
        id=uuid.uuid4(),
        site_id=site.id,
        date=DAY,
        raw_path="/products/a",
        channel_group="Organic Search",
        event_name="add_to_cart",
        ga4_binding_id=binding.id,
        sync_batch_id=uuid.uuid4(),
        sessions=3,
        event_count=5,
        actual_value=None,
        source_currency="USD",
        timezone_at_write="America/New_York",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    session.add(landing)
    session.flush()
    session.info["site"] = site
    session.info["binding"] = binding
    session.info["config"] = cfg
    session.info["def_id"] = def_id
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


@requires_postgres
def test_event_count_materializes_realized_value(db: Session):
    from app.models import Ga4ConversionDaily
    from app.services.dedupe_attribution import write_conversion_daily_from_event_count

    site = db.info["site"]
    binding = db.info["binding"]
    cfg = db.info["config"]
    definition = cfg.snapshot_json["conversion_definitions"][0]

    rows = write_conversion_daily_from_event_count(
        db,
        site_id=site.id,
        day=DAY,
        definition=definition,
        config_version=cfg.version,
        ga4_binding_id=binding.id,
        aggregate_cap="ready",
        unique_cap="unsupported",
        source_currency="USD",
    )
    assert len(rows) == 1
    assert rows[0].event_count == 5
    assert rows[0].realized_value_component == Decimal("10")
    assert rows[0].aggregation_only is True
    assert rows[0].row_result_status == "known"
    assert rows[0].attribution_revision == 0

    stored = db.scalars(select(Ga4ConversionDaily)).all()
    assert len(stored) == 1


@requires_postgres
def test_normalize_hostname_on_site_create(
    eng, monkeypatch
):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.db import reset_db_state
    from app.main import app
    from app.schemas.site import normalize_hostname

    assert normalize_hostname("https://bebcare.com/") == "bebcare.com"
    assert normalize_hostname("www.bebcare.com") == "www.bebcare.com"

    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("ADMIN_SEED_EMAIL", "admin@test.local")
    monkeypatch.setenv("ADMIN_SEED_PASSWORD", "test-admin-password")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars!!")
    get_settings.cache_clear()
    reset_db_state()
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@test.local", "password": "test-admin-password"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        created = client.post(
            "/api/v1/sites",
            headers=headers,
            json={
                "name": "Beb",
                "domain": "https://bebcare.com/path",
                "timezone": "America/New_York",
                "currency": "USD",
                "allowed_hosts": ["https://www.bebcare.com/"],
            },
        )
        assert created.status_code == 201
        body = created.json()
        assert body["domain"] == "bebcare.com"
        assert body["allowed_hosts"] == ["www.bebcare.com"]
    reset_db_state()
    get_settings.cache_clear()
