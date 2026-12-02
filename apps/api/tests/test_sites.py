"""Multi-site CRUD (Task 4). Integration tests require Postgres."""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "test-admin-password"

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

SITE_PAYLOAD = {
    "name": "Acme Marketing",
    "domain": "acme.example",
    "timezone": "America/New_York",
    "currency": "USD",
    "allowed_hosts": ["www.acme.example", "acme.example"],
}


@pytest.fixture(scope="module")
def sites_db_engine():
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
def sites_client(sites_db_engine, monkeypatch):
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
def auth_headers(sites_client: TestClient) -> dict[str, str]:
    login = sites_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@requires_postgres
def test_sites_routes_require_auth(sites_client: TestClient):
    site_id = uuid.uuid4()
    cases: list[tuple[str, str, dict | None]] = [
        ("get", "/api/v1/sites", None),
        ("post", "/api/v1/sites", SITE_PAYLOAD),
        ("get", f"/api/v1/sites/{site_id}", None),
        ("patch", f"/api/v1/sites/{site_id}", {"name": "x"}),
        ("delete", f"/api/v1/sites/{site_id}", None),
    ]
    for method, path, json_body in cases:
        if method == "get":
            response = sites_client.get(path)
        elif method == "post":
            response = sites_client.post(path, json=json_body)
        elif method == "patch":
            response = sites_client.patch(path, json=json_body)
        else:
            response = sites_client.delete(path)
        assert response.status_code == 401, (method, path)
        assert response.json()["error"]["code"] == "unauthorized"


@requires_postgres
def test_duplicate_domain_returns_409(
    sites_client: TestClient, auth_headers: dict[str, str]
):
    first = sites_client.post(
        "/api/v1/sites",
        headers=auth_headers,
        json={**SITE_PAYLOAD, "domain": "dup.example"},
    )
    assert first.status_code == 201

    second = sites_client.post(
        "/api/v1/sites",
        headers=auth_headers,
        json={**SITE_PAYLOAD, "domain": "dup.example", "name": "Other name"},
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "conflict"


@requires_postgres
def test_create_and_list_sites(
    sites_client: TestClient, auth_headers: dict[str, str], sites_db_engine
):
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from app.models import IdentityRuleVersion

    create = sites_client.post(
        "/api/v1/sites",
        headers=auth_headers,
        json={**SITE_PAYLOAD, "domain": "list.example"},
    )
    assert create.status_code == 201
    created = create.json()
    assert created["name"] == SITE_PAYLOAD["name"]
    assert created["domain"] == "list.example"
    assert created["timezone"] == SITE_PAYLOAD["timezone"]
    assert created["currency"] == SITE_PAYLOAD["currency"]
    assert created["allowed_hosts"] == SITE_PAYLOAD["allowed_hosts"]
    assert "id" in created
    assert "created_at" in created
    assert "updated_at" in created

    SessionLocal = sessionmaker(bind=sites_db_engine, autoflush=False)
    with SessionLocal() as db:
        rules = db.scalar(
            select(IdentityRuleVersion).where(
                IdentityRuleVersion.site_id == uuid.UUID(created["id"])
            )
        )
        assert rules is not None
        assert rules.version == 1
        assert rules.rules_json["preferred_host"] == "list.example"
        assert rules.normalization_algorithm_version == "norm-v1"

    listing = sites_client.get("/api/v1/sites", headers=auth_headers)
    assert listing.status_code == 200
    body = listing.json()
    assert "items" in body
    assert any(item["id"] == created["id"] for item in body["items"])
    assert body.get("next_cursor") is None


@requires_postgres
def test_get_patch_delete_site(sites_client: TestClient, auth_headers: dict[str, str]):
    create = sites_client.post(
        "/api/v1/sites",
        headers=auth_headers,
        json={**SITE_PAYLOAD, "domain": "patch.example"},
    )
    site_id = create.json()["id"]

    get_one = sites_client.get(f"/api/v1/sites/{site_id}", headers=auth_headers)
    assert get_one.status_code == 200
    assert get_one.json()["domain"] == "patch.example"

    patch = sites_client.patch(
        f"/api/v1/sites/{site_id}",
        headers=auth_headers,
        json={"name": "Renamed", "currency": "EUR"},
    )
    assert patch.status_code == 200
    patched = patch.json()
    assert patched["name"] == "Renamed"
    assert patched["currency"] == "EUR"
    assert patched["domain"] == "patch.example"

    delete = sites_client.delete(f"/api/v1/sites/{site_id}", headers=auth_headers)
    assert delete.status_code == 204

    gone = sites_client.get(f"/api/v1/sites/{site_id}", headers=auth_headers)
    assert gone.status_code == 404
    assert gone.json()["error"]["code"] == "not_found"


@requires_postgres
def test_missing_site_returns_404(sites_client: TestClient, auth_headers: dict[str, str]):
    missing = uuid.uuid4()
    for method, path in (
        ("get", f"/api/v1/sites/{missing}"),
        ("patch", f"/api/v1/sites/{missing}"),
        ("delete", f"/api/v1/sites/{missing}"),
    ):
        if method == "get":
            response = sites_client.get(path, headers=auth_headers)
        elif method == "patch":
            response = sites_client.patch(path, headers=auth_headers, json={"name": "x"})
        else:
            response = sites_client.delete(path, headers=auth_headers)
        assert response.status_code == 404, method
        assert response.json()["error"]["code"] == "not_found"