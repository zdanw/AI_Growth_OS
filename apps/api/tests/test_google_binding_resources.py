"""List/save GA4 + GSC resources onto Google binding."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

ADMIN_EMAIL = "admin@bind.local"
ADMIN_PASSWORD = "test-admin-password"
ENCRYPT_KEY = "b" * 64
FIXED_REDIRECT = "http://localhost:8000/api/v1/sites/oauth-callback-fixed"
CLIENT_ID = "test-google-client-id"
CLIENT_SECRET = "test-google-client-secret"

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)


def _site_payload(domain: str | None = None) -> dict:
    d = domain or f"bind-{uuid.uuid4().hex[:10]}.example"
    return {
        "name": "Bind Site",
        "domain": d,
        "timezone": "America/New_York",
        "currency": "USD",
        "allowed_hosts": [f"www.{d}", d],
    }


@pytest.fixture(scope="module")
def bind_db_engine():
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
def bind_client(bind_db_engine, monkeypatch):
    from app.config import get_settings
    from app.db import reset_db_state
    from app.main import app

    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("ADMIN_SEED_EMAIL", ADMIN_EMAIL)
    monkeypatch.setenv("ADMIN_SEED_PASSWORD", ADMIN_PASSWORD)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars!!")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", ENCRYPT_KEY)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("GOOGLE_OAUTH_REDIRECT_URI", FIXED_REDIRECT)
    monkeypatch.setenv("FRONTEND_BASE_URL", "http://localhost:5173")
    get_settings.cache_clear()
    reset_db_state()

    with TestClient(app) as client:
        yield client

    reset_db_state()
    get_settings.cache_clear()


@pytest.fixture
def auth_headers(bind_client: TestClient) -> dict[str, str]:
    login = bind_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture
def site_id(bind_client: TestClient, auth_headers: dict[str, str]) -> str:
    created = bind_client.post(
        "/api/v1/sites", json=_site_payload(), headers=auth_headers
    )
    assert created.status_code == 201
    return created.json()["id"]


def _parse_state(authorize_url: str) -> str:
    return parse_qs(urlparse(authorize_url).query)["state"][0]


def _mock_token_exchange(monkeypatch):
    from app.services import google_oauth

    def fake_exchange(*, code: str, redirect_uri: str) -> dict:
        return {
            "access_token": f"access-{code}",
            "refresh_token": "refresh-bind",
            "expires_in": 3600,
            "scope": " ".join(google_oauth.OAUTH_SCOPES),
            "token_type": "Bearer",
        }

    monkeypatch.setattr(google_oauth, "exchange_code_for_tokens", fake_exchange)


def _complete_oauth(
    client: TestClient, headers: dict[str, str], site_id: str, monkeypatch
) -> None:
    _mock_token_exchange(monkeypatch)
    start = client.post(
        f"/api/v1/sites/{site_id}/google/oauth/start", headers=headers
    )
    assert start.status_code == 200
    state = _parse_state(start.json()["authorize_url"])
    cb = client.get(
        "/api/v1/sites/oauth-callback-fixed",
        params={"code": "ok", "state": state},
        follow_redirects=False,
    )
    assert cb.status_code == 302


def _binding_rows(site_uuid: uuid.UUID) -> list:
    from app.db import get_session_factory
    from app.models import SiteGoogleBinding

    db: Session = get_session_factory()()
    try:
        return list(
            db.scalars(
                select(SiteGoogleBinding)
                .where(SiteGoogleBinding.site_id == site_uuid)
                .order_by(SiteGoogleBinding.binding_version)
            ).all()
        )
    finally:
        db.close()


@requires_postgres
def test_list_resources_after_oauth(
    bind_client: TestClient,
    auth_headers: dict[str, str],
    site_id: str,
    monkeypatch,
):
    from app.services import google_binding

    _complete_oauth(bind_client, auth_headers, site_id, monkeypatch)

    monkeypatch.setattr(
        google_binding,
        "fetch_gsc_sites",
        lambda **_: [{"site_url": "sc-domain:example.com", "permission_level": "siteOwner"}],
    )
    monkeypatch.setattr(
        google_binding,
        "fetch_ga4_properties",
        lambda **_: [
            {
                "property_id": "properties/111",
                "display_name": "Main",
                "account_display_name": "Acme",
            }
        ],
    )

    res = bind_client.get(
        f"/api/v1/sites/{site_id}/google/resources",
        headers=auth_headers,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["gsc_sites"][0]["site_url"] == "sc-domain:example.com"
    assert body["ga4_properties"][0]["property_id"] == "properties/111"


@requires_postgres
def test_put_binding_first_fill(
    bind_client: TestClient,
    auth_headers: dict[str, str],
    site_id: str,
    monkeypatch,
):
    from app.services import google_binding

    _complete_oauth(bind_client, auth_headers, site_id, monkeypatch)
    monkeypatch.setattr(
        google_binding,
        "fetch_property_metadata_for_binding",
        lambda **_: {
            "property_id": "properties/111",
            "timezone": "America/New_York",
            "currency": "USD",
        },
    )

    put = bind_client.put(
        f"/api/v1/sites/{site_id}/google/binding",
        headers=auth_headers,
        json={
            "gsc_site_url": "sc-domain:example.com",
            "ga4_property_id": "properties/111",
        },
    )
    assert put.status_code == 200
    body = put.json()
    assert body["gsc_site_url"] == "sc-domain:example.com"
    assert body["ga4_property_id"] == "properties/111"
    assert body["ga4_property_timezone"] == "America/New_York"
    assert body["ga4_property_currency"] == "USD"
    assert body["binding_version"] == 1
    assert len(_binding_rows(uuid.UUID(site_id))) == 1


@requires_postgres
def test_put_binding_ga4_change_rotates_version(
    bind_client: TestClient,
    auth_headers: dict[str, str],
    site_id: str,
    monkeypatch,
):
    from app.services import google_binding

    _complete_oauth(bind_client, auth_headers, site_id, monkeypatch)

    def meta(*, property_id: str, **_k):
        return {
            "property_id": property_id,
            "timezone": "America/New_York",
            "currency": "USD",
        }

    monkeypatch.setattr(google_binding, "fetch_property_metadata_for_binding", meta)

    first = bind_client.put(
        f"/api/v1/sites/{site_id}/google/binding",
        headers=auth_headers,
        json={
            "gsc_site_url": "sc-domain:example.com",
            "ga4_property_id": "properties/111",
        },
    )
    assert first.status_code == 200

    second = bind_client.put(
        f"/api/v1/sites/{site_id}/google/binding",
        headers=auth_headers,
        json={"ga4_property_id": "properties/222"},
    )
    assert second.status_code == 200
    assert second.json()["ga4_property_id"] == "properties/222"
    assert second.json()["binding_version"] == 2
    assert second.json()["gsc_site_url"] == "sc-domain:example.com"
    rows = _binding_rows(uuid.UUID(site_id))
    assert len(rows) == 2
    assert rows[0].valid_to is not None
    assert rows[1].valid_to is None
