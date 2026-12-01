"""Task 15: delete site durable audit, site_busy, worker deleted-site no-op."""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "test-admin-password"

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

SITE_PAYLOAD = {
    "name": "Delete Audit Site",
    "domain": "delete-audit.example",
    "timezone": "UTC",
    "currency": "USD",
    "allowed_hosts": ["delete-audit.example"],
}


@pytest.fixture(scope="module")
def delete_db_engine():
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
def delete_client(delete_db_engine, monkeypatch):
    from app.config import get_settings
    from app.db import reset_db_state
    from app.main import app

    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("ADMIN_SEED_EMAIL", ADMIN_EMAIL)
    monkeypatch.setenv("ADMIN_SEED_PASSWORD", ADMIN_PASSWORD)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars!!")
    get_settings.cache_clear()
    reset_db_state()

    with TestClient(app) as client:
        yield client

    reset_db_state()
    get_settings.cache_clear()


@pytest.fixture
def auth_headers(delete_client: TestClient) -> dict[str, str]:
    login = delete_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture
def db(delete_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    factory = sessionmaker(bind=delete_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


@requires_postgres
def test_delete_site_persists_audit_event(
    delete_client: TestClient,
    auth_headers: dict[str, str],
    delete_db_engine,
):
    from app.models import AuditEvent, Site

    create = delete_client.post(
        "/api/v1/sites",
        headers=auth_headers,
        json={**SITE_PAYLOAD, "domain": f"audit-{uuid.uuid4().hex[:8]}.example"},
    )
    assert create.status_code == 201
    site_id = uuid.UUID(create.json()["id"])
    domain = create.json()["domain"]

    delete = delete_client.delete(f"/api/v1/sites/{site_id}", headers=auth_headers)
    assert delete.status_code == 204

    factory = sessionmaker(bind=delete_db_engine, autoflush=False, autocommit=False)
    with factory() as session:
        assert session.get(Site, site_id) is None
        event = session.scalar(
            select(AuditEvent).where(
                AuditEvent.site_id_historical == site_id,
                AuditEvent.action == "site.delete",
            )
        )
        assert event is not None
        assert event.actor_user_id is not None
        assert event.payload["domain"] == domain
        assert event.payload["site_id"] == str(site_id)


@requires_postgres
def test_delete_site_running_sync_returns_site_busy(
    delete_client: TestClient,
    auth_headers: dict[str, str],
    delete_db_engine,
):
    from app.models import SyncJob

    create = delete_client.post(
        "/api/v1/sites",
        headers=auth_headers,
        json={**SITE_PAYLOAD, "domain": f"busy-{uuid.uuid4().hex[:8]}.example"},
    )
    assert create.status_code == 201
    site_id = uuid.UUID(create.json()["id"])

    factory = sessionmaker(bind=delete_db_engine, autoflush=False, autocommit=False)
    with factory() as session:
        with session.begin():
            session.add(
                SyncJob(
                    id=uuid.uuid4(),
                    site_id=site_id,
                    source="gsc",
                    status="running",
                    sync_batch_id=uuid.uuid4(),
                    updated_at=datetime.now(timezone.utc),
                )
            )

    response = delete_client.delete(f"/api/v1/sites/{site_id}", headers=auth_headers)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "site_busy"

    still = delete_client.get(f"/api/v1/sites/{site_id}", headers=auth_headers)
    assert still.status_code == 200


@requires_postgres
def test_delete_site_cancels_pending_sync(db: Session):
    from app.models import AuditEvent, Site, SyncJob
    from app.services.site_delete import delete_site

    site = Site(
        id=uuid.uuid4(),
        name="Pending Cancel",
        domain=f"pend-{uuid.uuid4().hex[:8]}.example",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["example.com"],
    )
    db.add(site)
    db.flush()
    db.add(
        SyncJob(
            id=uuid.uuid4(),
            site_id=site.id,
            source="ga4",
            status="pending",
            updated_at=datetime.now(timezone.utc),
        )
    )
    db.flush()
    actor = uuid.uuid4()

    delete_site(db, site_id=site.id, actor_user_id=actor)
    db.flush()

    assert db.get(Site, site.id) is None
    event = db.scalar(
        select(AuditEvent).where(AuditEvent.site_id_historical == site.id)
    )
    assert event is not None
    assert event.actor_user_id == actor
    assert event.payload["cancelled_sync_jobs"] == 1


@requires_postgres
def test_delete_site_with_immutable_versions_and_outbox(db: Session):
    """Regression: identity+config+relation+outbox must cascade past immutability guards."""
    from app.models import (
        AuditEvent,
        Ga4RecomputeOutbox,
        IdentityRuleVersion,
        Site,
        SiteConfigVersion,
        SiteGoogleBinding,
        UrlRelationVersion,
    )
    from app.services.dedupe_attribution import dates_hash
    from app.services.site_config import save_site_config
    from app.services.site_delete import delete_site
    from app.services.url_identity import create_or_advance_identity_rules
    from app.services.url_relations import commit_relation_version

    site = Site(
        id=uuid.uuid4(),
        name="Immutable Graph",
        domain=f"imm-{uuid.uuid4().hex[:8]}.example",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["example.com"],
    )
    db.add(site)
    db.flush()

    rules = create_or_advance_identity_rules(
        db,
        site_id=site.id,
        rules={
            "preferred_host": "example.com",
            "strip_params": ["utm_source"],
            "trailing_slash": "strip",
        },
        algorithm_version="norm-v1",
    )
    relation = commit_relation_version(db, site_id=site.id)
    binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site.id,
        ga4_property_id="properties/999",
        ga4_property_currency="USD",
        ga4_property_timezone="UTC",
        binding_version=1,
    )
    db.add(binding)
    db.flush()
    def_id = uuid.uuid4()
    cfg = save_site_config(
        db,
        site_id=site.id,
        business_profile={"name": "Immutable"},
        conversion_definitions=[
            {
                "id": str(def_id),
                "name": "lead",
                "event_name": "generate_lead",
                "counting_mode": "event_count",
                "value_source": "fixed",
                "fixed_value": 10,
                "value_currency": "USD",
                "necessary": True,
                "effective_from": "2026-01-01",
                "effective_to": None,
            }
        ],
        money_pages=[],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    assert relation.version >= 1

    affected = [date(2026, 11, 1)]
    outbox = Ga4RecomputeOutbox(
        id=uuid.uuid4(),
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        affected_dates=affected,
        affected_dates_hash=dates_hash(affected),
        payload_version=1,
        attribution_revision=1,
        status="pending",
    )
    db.add(outbox)
    db.flush()
    site_id = site.id
    actor = uuid.uuid4()

    delete_site(db, site_id=site_id, actor_user_id=actor)
    db.flush()

    assert db.get(Site, site_id) is None
    assert (
        db.scalar(
            select(IdentityRuleVersion).where(IdentityRuleVersion.site_id == site_id)
        )
        is None
    )
    assert (
        db.scalar(
            select(SiteConfigVersion).where(SiteConfigVersion.site_id == site_id)
        )
        is None
    )
    assert (
        db.scalar(
            select(UrlRelationVersion).where(UrlRelationVersion.site_id == site_id)
        )
        is None
    )
    assert (
        db.scalar(
            select(Ga4RecomputeOutbox).where(Ga4RecomputeOutbox.site_id == site_id)
        )
        is None
    )
    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.site_id_historical == site_id,
            AuditEvent.action == "site.delete",
        )
    )
    assert event is not None
    assert event.actor_user_id == actor
    assert event.payload["superseded_ga4_outbox"] == 1


@requires_postgres
def test_sync_worker_noop_when_site_missing(db: Session):
    from app.workers.tasks_sync import sync_ga4_for_site, sync_gsc_for_site

    missing = uuid.uuid4()
    gsc = sync_gsc_for_site(
        db,
        site_id=missing,
        start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 2),
    )
    assert gsc["status"] == "noop"
    assert gsc["reason"] == "site_deleted"
    assert "sync_batch_id" in gsc

    ga4 = sync_ga4_for_site(
        db,
        site_id=missing,
        start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 2),
    )
    assert ga4["status"] == "noop"
    assert ga4["reason"] == "site_deleted"


@requires_postgres
def test_value_worker_noop_when_site_missing(db: Session, monkeypatch):
    from app.models import Site, ValueRecomputeQueue
    from app.workers import tasks_value
    from app.workers.tasks_value import process_value_recompute

    site = Site(
        id=uuid.uuid4(),
        name="Value Noop",
        domain=f"val-{uuid.uuid4().hex[:8]}.example",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["example.com"],
    )
    db.add(site)
    db.flush()
    row = ValueRecomputeQueue(
        id=uuid.uuid4(),
        site_id=site.id,
        channel="organic",
        window_days=28,
        reason_codes=["test"],
        trigger_refs=[{"k": "v"}],
        merge_key=f"{site.id}:organic:28",
        payload_version=1,
        status="leased",
        lease_token="tok",
        lease_owner="worker-test",
        lease_until=datetime.now(timezone.utc),
    )
    db.add(row)
    db.flush()

    monkeypatch.setattr(tasks_value, "lock_site_or_none", lambda _db, _sid: None)

    result = process_value_recompute(
        db, queue_id=row.id, lease_token="tok", owner="worker-test"
    )
    assert result == {"status": "done", "reason": "site_deleted"}
    db.refresh(row)
    assert row.status == "done"
    assert row.last_error == "site_deleted"


@requires_postgres
def test_value_worker_locks_site_before_queue(db: Session, monkeypatch):
    """Regression: site → queue lock order (matches delete_site / sync)."""
    from app.models import Site, ValueRecomputeQueue
    from app.workers import tasks_value
    from app.workers.site_guard import lock_site_or_none as real_lock_site
    from app.workers.tasks_value import process_value_recompute

    site = Site(
        id=uuid.uuid4(),
        name="Lock Order",
        domain=f"lock-{uuid.uuid4().hex[:8]}.example",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["example.com"],
    )
    db.add(site)
    db.flush()
    row = ValueRecomputeQueue(
        id=uuid.uuid4(),
        site_id=site.id,
        channel="organic",
        window_days=28,
        reason_codes=["test"],
        trigger_refs=[{"k": "v"}],
        merge_key=f"{site.id}:organic:28",
        payload_version=1,
        status="leased",
        lease_token="tok",
        lease_owner="worker-test",
        lease_until=datetime.now(timezone.utc),
    )
    db.add(row)
    db.flush()

    order: list[str] = []
    real_queue_lock = tasks_value._lock_value_queue

    def tracking_site(sess, site_id):
        order.append("site")
        return real_lock_site(sess, site_id)

    def tracking_queue(sess, queue_id):
        order.append("queue")
        return real_queue_lock(sess, queue_id)

    monkeypatch.setattr(tasks_value, "lock_site_or_none", tracking_site)
    monkeypatch.setattr(tasks_value, "_lock_value_queue", tracking_queue)

    result = process_value_recompute(
        db, queue_id=row.id, lease_token="tok", owner="worker-test"
    )
    assert "site" in order and "queue" in order
    assert order.index("site") < order.index("queue")
    # Without SiteValueHead the worker fails after locks; order already asserted.
    assert result["status"] in {"failed", "done", "wait_blockers"}


@requires_postgres
def test_crawl_worker_noop_when_site_missing(db: Session, monkeypatch):
    from app.models import CrawlJob, Site
    from app.workers import tasks_crawl
    from app.workers.tasks_crawl import run_crawl_job

    site = Site(
        id=uuid.uuid4(),
        name="Crawl Noop",
        domain=f"crawl-{uuid.uuid4().hex[:8]}.example",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["example.com"],
    )
    db.add(site)
    db.flush()
    job = CrawlJob(
        id=uuid.uuid4(),
        site_id=site.id,
        status="pending",
        robots_mode="respect",
        updated_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.flush()

    monkeypatch.setattr(tasks_crawl, "site_missing", lambda _db, _sid: True)
    result = run_crawl_job(db, job_id=job.id)
    assert result["status"] == "noop"
    assert result["reason"] == "site_deleted"
    assert result["site_id"] == str(site.id)
