"""Thin OpenAPI wrappers for business-profile / sync / crawl (Task 16)."""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "test-admin-password"
ENCRYPT_KEY = "b" * 64

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)


@pytest.fixture(scope="module")
def biz_db_engine():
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
def client(biz_db_engine, monkeypatch):
    from app.config import get_settings
    from app.db import reset_db_state
    from app.main import app

    async def _fake_enqueue(**_kwargs):
        return "test-arq-job-id"

    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("ADMIN_SEED_EMAIL", ADMIN_EMAIL)
    monkeypatch.setenv("ADMIN_SEED_PASSWORD", ADMIN_PASSWORD)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars!!")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", ENCRYPT_KEY)
    monkeypatch.setattr("app.api.routes_sync.enqueue_sync_job", _fake_enqueue)
    get_settings.cache_clear()
    reset_db_state()

    with TestClient(app) as c:
        yield c

    reset_db_state()
    get_settings.cache_clear()


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    login = client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _app_db() -> Session:
    from app.db import get_session_factory

    return get_session_factory()()


def _create_site(client: TestClient, headers: dict[str, str]) -> uuid.UUID:
    domain = f"biz-{uuid.uuid4().hex[:8]}.example"
    resp = client.post(
        "/api/v1/sites",
        headers=headers,
        json={
            "name": "Biz Site",
            "domain": domain,
            "timezone": "UTC",
            "currency": "USD",
            "allowed_hosts": [domain, f"www.{domain}"],
        },
    )
    assert resp.status_code == 201
    return uuid.UUID(resp.json()["id"])


def _seed_prereqs(site_id: uuid.UUID) -> None:
    from app.models import SiteGoogleBinding
    from app.services.url_identity import create_or_advance_identity_rules

    db = _app_db()
    try:
        create_or_advance_identity_rules(
            db,
            site_id=site_id,
            rules={
                "preferred_host": "www.example.com",
                "strip_params": ["utm_source"],
                "trailing_slash": "strip",
            },
            algorithm_version="norm-v1",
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
        db.commit()
    finally:
        db.close()


@requires_postgres
def test_sync_job_create_list_and_get(client: TestClient, auth_headers: dict[str, str]):
    site_id = _create_site(client, auth_headers)
    created = client.post(
        f"/api/v1/sites/{site_id}/sync/jobs",
        headers=auth_headers,
        json={"source": "gsc"},
    )
    assert created.status_code == 201
    job = created.json()
    assert job["source"] == "gsc"
    assert job["status"] == "pending"
    assert job["site_id"] == str(site_id)

    listed = client.get(f"/api/v1/sites/{site_id}/sync/jobs", headers=auth_headers)
    assert listed.status_code == 200
    assert len(listed.json()["items"]) >= 1

    got = client.get(
        f"/api/v1/sites/{site_id}/sync/jobs/{job['id']}",
        headers=auth_headers,
    )
    assert got.status_code == 200
    assert got.json()["id"] == job["id"]

    conflict = client.post(
        f"/api/v1/sites/{site_id}/sync/jobs",
        headers=auth_headers,
        json={"source": "gsc"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "conflict"


@requires_postgres
def test_crawl_create_and_list(client: TestClient, auth_headers: dict[str, str]):
    site_id = _create_site(client, auth_headers)
    listed = client.get(f"/api/v1/sites/{site_id}/crawl/jobs", headers=auth_headers)
    assert listed.status_code == 200
    assert listed.json()["items"] == []

    created = client.post(
        f"/api/v1/sites/{site_id}/crawl/jobs",
        headers=auth_headers,
        json={},
    )
    # Crawl trigger is implemented: creates a pending job and enqueues it.
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "pending"
    assert body["url_limit"] == 500
    assert body["robots_mode"] == "respect"

    listed_again = client.get(
        f"/api/v1/sites/{site_id}/crawl/jobs", headers=auth_headers
    )
    assert listed_again.status_code == 200
    items = listed_again.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == body["id"]


@requires_postgres
def test_business_profile_get_put(client: TestClient, auth_headers: dict[str, str]):
    site_id = _create_site(client, auth_headers)
    empty = client.get(
        f"/api/v1/sites/{site_id}/business-profile", headers=auth_headers
    )
    assert empty.status_code == 200
    assert empty.json()["profile_json"] == {}

    # Without binding/rules, PUT must fail honestly.
    blocked = client.put(
        f"/api/v1/sites/{site_id}/business-profile",
        headers=auth_headers,
        json={"profile_json": {"name": "Acme"}},
    )
    assert blocked.status_code == 422

    _seed_prereqs(site_id)
    saved = client.put(
        f"/api/v1/sites/{site_id}/business-profile",
        headers=auth_headers,
        json={"profile_json": {"name": "Acme", "industry": "saas"}},
    )
    assert saved.status_code == 200
    assert saved.json()["profile_json"]["name"] == "Acme"
    assert saved.json()["config_version"] == 1

    money = client.put(
        f"/api/v1/sites/{site_id}/money-pages",
        headers=auth_headers,
        json={
            "items": [
                {
                    "raw_url": "https://www.example.com/pricing",
                    "category": "product",
                    "notes": None,
                }
            ]
        },
    )
    assert money.status_code == 200
    assert len(money.json()["items"]) == 1

    defs = client.put(
        f"/api/v1/sites/{site_id}/conversion-definitions",
        headers=auth_headers,
        json={
            "items": [
                {
                    "name": "lead_form",
                    "event_name": "generate_lead",
                    "counting_mode": "event_count",
                    "value_source": "fixed",
                    "fixed_value": 100,
                    "value_currency": "USD",
                    "necessary": True,
                    "effective_from": "2026-01-01",
                    "effective_to": None,
                }
            ]
        },
    )
    assert defs.status_code == 200
    assert len(defs.json()["items"]) == 1
    assert defs.json()["config_version"] == 3
