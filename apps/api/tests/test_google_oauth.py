"""Hardened Google OAuth (Task 8). Integration tests require Postgres."""

from __future__ import annotations

import os
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "test-admin-password"
ENCRYPT_KEY = "a" * 64
FIXED_REDIRECT = "http://localhost:8000/api/v1/sites/oauth-callback-fixed"
CLIENT_ID = "test-google-client-id"
CLIENT_SECRET = "test-google-client-secret"

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

def _site_payload(domain: str | None = None) -> dict:
    d = domain or f"acme-oauth-{uuid.uuid4().hex[:10]}.example"
    return {
        "name": "Acme Marketing",
        "domain": d,
        "timezone": "America/New_York",
        "currency": "USD",
        "allowed_hosts": [f"www.{d}", d],
    }


@pytest.fixture(scope="module")
def oauth_db_engine():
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
def oauth_client(oauth_db_engine, monkeypatch):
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
def auth_headers(oauth_client: TestClient) -> dict[str, str]:
    login = oauth_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture
def site_id(oauth_client: TestClient, auth_headers: dict[str, str]) -> str:
    created = oauth_client.post(
        "/api/v1/sites", json=_site_payload(), headers=auth_headers
    )
    assert created.status_code == 201
    return created.json()["id"]


def _parse_state(authorize_url: str) -> str:
    qs = parse_qs(urlparse(authorize_url).query)
    assert "state" in qs
    return qs["state"][0]


def _mock_token_exchange(monkeypatch, *, refresh_token: str | None = "refresh-1"):
    from app.services import google_oauth

    def fake_exchange(*, code: str, redirect_uri: str) -> dict:
        assert redirect_uri == FIXED_REDIRECT
        assert code
        payload = {
            "access_token": f"access-for-{code}",
            "expires_in": 3600,
            "scope": " ".join(google_oauth.OAUTH_SCOPES),
            "token_type": "Bearer",
        }
        if refresh_token is not None:
            payload["refresh_token"] = refresh_token
        return payload

    monkeypatch.setattr(google_oauth, "exchange_code_for_tokens", fake_exchange)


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


def _credential(site_uuid: uuid.UUID):
    from app.db import get_session_factory
    from app.models import GoogleCredential

    db: Session = get_session_factory()()
    try:
        return db.scalar(
            select(GoogleCredential).where(GoogleCredential.site_id == site_uuid)
        )
    finally:
        db.close()


def _oauth_state_exists(state: str) -> bool:
    from app.db import get_session_factory
    from app.models import OAuthState

    db: Session = get_session_factory()()
    try:
        return db.get(OAuthState, state) is not None
    finally:
        db.close()


@requires_postgres
def test_oauth_start_uses_fixed_redirect_and_one_time_state(
    oauth_client: TestClient,
    auth_headers: dict[str, str],
    site_id: str,
):
    start = oauth_client.post(
        f"/api/v1/sites/{site_id}/google/oauth/start",
        headers=auth_headers,
    )
    assert start.status_code == 200
    authorize_url = start.json()["authorize_url"]
    qs = parse_qs(urlparse(authorize_url).query)
    assert qs["redirect_uri"] == [FIXED_REDIRECT]
    assert qs["client_id"] == [CLIENT_ID]
    assert qs["response_type"] == ["code"]
    assert "state" in qs
    assert "access_type" in qs and qs["access_type"] == ["offline"]


@requires_postgres
def test_fixed_callback_completes_without_bearer_and_redirects(
    oauth_client: TestClient,
    auth_headers: dict[str, str],
    site_id: str,
    monkeypatch,
):
    """Browser Google redirect has no JWT; fixed URI must finish OAuth via state."""
    _mock_token_exchange(monkeypatch, refresh_token="refresh-fixed")

    start = oauth_client.post(
        f"/api/v1/sites/{site_id}/google/oauth/start",
        headers=auth_headers,
    )
    assert start.status_code == 200
    state = _parse_state(start.json()["authorize_url"])

    response = oauth_client.get(
        "/api/v1/sites/oauth-callback-fixed",
        params={"code": "fixed-ok", "state": state},
        follow_redirects=False,
    )
    assert response.status_code == 302
    location = response.headers["location"]
    assert "/data-sources" in location
    assert "google_oauth=connected" in location
    assert f"site_id={site_id}" in location

    rows = _binding_rows(uuid.UUID(site_id))
    assert len(rows) == 1
    assert rows[0].binding_version == 1
    cred = _credential(uuid.UUID(site_id))
    assert cred is not None
    assert cred.encrypted_refresh_token is not None


@requires_postgres
def test_state_one_time_consume_no_double_binding(
    oauth_client: TestClient,
    auth_headers: dict[str, str],
    site_id: str,
    monkeypatch,
):
    _mock_token_exchange(monkeypatch, refresh_token="refresh-ok")

    start = oauth_client.post(
        f"/api/v1/sites/{site_id}/google/oauth/start",
        headers=auth_headers,
    )
    assert start.status_code == 200
    state = _parse_state(start.json()["authorize_url"])

    r1 = oauth_client.get(
        f"/api/v1/sites/{site_id}/google/oauth/callback",
        params={"code": "ok", "state": state},
        headers=auth_headers,
    )
    assert r1.status_code == 200

    rows = _binding_rows(uuid.UUID(site_id))
    assert len(rows) == 1
    assert rows[0].binding_version == 1

    r2 = oauth_client.get(
        f"/api/v1/sites/{site_id}/google/oauth/callback",
        params={"code": "ok", "state": state},
        headers=auth_headers,
    )
    assert r2.status_code == 400
    assert r2.json()["error"]["code"] == "oauth_state_invalid"

    rows_after = _binding_rows(uuid.UUID(site_id))
    assert len(rows_after) == 1
    assert rows_after[0].binding_version == 1


@requires_postgres
def test_no_refresh_does_not_overwrite_existing_refresh(
    oauth_client: TestClient,
    auth_headers: dict[str, str],
    site_id: str,
    monkeypatch,
):
    from app.security.token_crypto import decrypt_secret

    _mock_token_exchange(monkeypatch, refresh_token="refresh-original")
    start1 = oauth_client.post(
        f"/api/v1/sites/{site_id}/google/oauth/start",
        headers=auth_headers,
    )
    state1 = _parse_state(start1.json()["authorize_url"])
    first = oauth_client.get(
        f"/api/v1/sites/{site_id}/google/oauth/callback",
        params={"code": "first", "state": state1},
        headers=auth_headers,
    )
    assert first.status_code == 200

    cred_before = _credential(uuid.UUID(site_id))
    assert cred_before is not None
    assert (
        decrypt_secret(cred_before.encrypted_refresh_token, ENCRYPT_KEY)
        == "refresh-original"
    )
    old_access = decrypt_secret(cred_before.encrypted_access_token, ENCRYPT_KEY)

    _mock_token_exchange(monkeypatch, refresh_token=None)
    start2 = oauth_client.post(
        f"/api/v1/sites/{site_id}/google/oauth/start",
        headers=auth_headers,
    )
    state2 = _parse_state(start2.json()["authorize_url"])
    second = oauth_client.get(
        f"/api/v1/sites/{site_id}/google/oauth/callback",
        params={"code": "second", "state": state2},
        headers=auth_headers,
    )
    assert second.status_code == 200

    cred_after = _credential(uuid.UUID(site_id))
    assert cred_after is not None
    assert (
        decrypt_secret(cred_after.encrypted_refresh_token, ENCRYPT_KEY)
        == "refresh-original"
    )
    new_access = decrypt_secret(cred_after.encrypted_access_token, ENCRYPT_KEY)
    assert new_access == "access-for-second"
    assert new_access != old_access
    assert len(_binding_rows(uuid.UUID(site_id))) == 1


@requires_postgres
def test_exchange_failure_after_getdel_requires_restart(
    oauth_client: TestClient,
    auth_headers: dict[str, str],
    site_id: str,
    monkeypatch,
):
    from app.services import google_oauth

    call_order: list[str] = []
    real_getdel = google_oauth.getdel_oauth_state

    def tracking_getdel(db, state: str):
        call_order.append("getdel")
        return real_getdel(db, state)

    def failing_exchange(*, code: str, redirect_uri: str) -> dict:
        call_order.append("exchange")
        raise RuntimeError("google token endpoint down")

    monkeypatch.setattr(google_oauth, "getdel_oauth_state", tracking_getdel)
    monkeypatch.setattr(google_oauth, "exchange_code_for_tokens", failing_exchange)

    start = oauth_client.post(
        f"/api/v1/sites/{site_id}/google/oauth/start",
        headers=auth_headers,
    )
    assert start.status_code == 200
    state = _parse_state(start.json()["authorize_url"])
    assert _oauth_state_exists(state)

    failed = oauth_client.get(
        f"/api/v1/sites/{site_id}/google/oauth/callback",
        params={"code": "ok", "state": state},
        headers=auth_headers,
    )
    assert failed.status_code == 400
    assert failed.json()["error"]["code"] == "validation_error"
    assert call_order == ["getdel", "exchange"]
    assert not _oauth_state_exists(state)
    assert _binding_rows(uuid.UUID(site_id)) == []
    assert _credential(uuid.UUID(site_id)) is None

    replay = oauth_client.get(
        f"/api/v1/sites/{site_id}/google/oauth/callback",
        params={"code": "ok", "state": state},
        headers=auth_headers,
    )
    assert replay.status_code == 400
    assert replay.json()["error"]["code"] == "oauth_state_invalid"


@requires_postgres
def test_callback_rejects_user_site_mismatch(
    oauth_client: TestClient,
    auth_headers: dict[str, str],
    site_id: str,
    monkeypatch,
):
    _mock_token_exchange(monkeypatch)
    other = oauth_client.post(
        "/api/v1/sites",
        json=_site_payload(),
        headers=auth_headers,
    )
    assert other.status_code == 201
    other_id = other.json()["id"]

    start = oauth_client.post(
        f"/api/v1/sites/{site_id}/google/oauth/start",
        headers=auth_headers,
    )
    state = _parse_state(start.json()["authorize_url"])

    mismatched = oauth_client.get(
        f"/api/v1/sites/{other_id}/google/oauth/callback",
        params={"code": "ok", "state": state},
        headers=auth_headers,
    )
    assert mismatched.status_code == 400
    assert mismatched.json()["error"]["code"] == "oauth_state_invalid"
    assert _binding_rows(uuid.UUID(site_id)) == []
    assert _binding_rows(uuid.UUID(other_id)) == []


@requires_postgres
def test_get_binding_and_disconnect(
    oauth_client: TestClient,
    auth_headers: dict[str, str],
    site_id: str,
    monkeypatch,
):
    _mock_token_exchange(monkeypatch, refresh_token="refresh-disc")
    start = oauth_client.post(
        f"/api/v1/sites/{site_id}/google/oauth/start",
        headers=auth_headers,
    )
    state = _parse_state(start.json()["authorize_url"])
    assert (
        oauth_client.get(
            f"/api/v1/sites/{site_id}/google/oauth/callback",
            params={"code": "ok", "state": state},
            headers=auth_headers,
        ).status_code
        == 200
    )

    binding = oauth_client.get(
        f"/api/v1/sites/{site_id}/google/binding",
        headers=auth_headers,
    )
    assert binding.status_code == 200
    body = binding.json()
    assert body["binding_version"] == 1
    assert "ga4_property_id" in body
    assert "ga4_property_timezone" in body
    assert "ga4_property_currency" in body

    disc = oauth_client.post(
        f"/api/v1/sites/{site_id}/google/disconnect",
        headers=auth_headers,
    )
    assert disc.status_code == 200
    cred = _credential(uuid.UUID(site_id))
    assert cred is not None
    assert cred.encrypted_refresh_token is None
    assert cred.encrypted_access_token is None


@requires_postgres
def test_revoke_clears_tokens_even_when_google_fails(
    oauth_client: TestClient,
    auth_headers: dict[str, str],
    site_id: str,
    monkeypatch,
):
    from app.services import google_oauth

    _mock_token_exchange(monkeypatch, refresh_token="refresh-rev")
    start = oauth_client.post(
        f"/api/v1/sites/{site_id}/google/oauth/start",
        headers=auth_headers,
    )
    state = _parse_state(start.json()["authorize_url"])
    assert (
        oauth_client.get(
            f"/api/v1/sites/{site_id}/google/oauth/callback",
            params={"code": "ok", "state": state},
            headers=auth_headers,
        ).status_code
        == 200
    )

    def boom(*_a, **_k):
        raise RuntimeError("google revoke unavailable")

    monkeypatch.setattr(google_oauth, "revoke_google_token", boom)

    rev = oauth_client.post(
        f"/api/v1/sites/{site_id}/google/revoke",
        headers=auth_headers,
    )
    assert rev.status_code == 200
    assert rev.json()["revoke_status"] == "failed"
    cred = _credential(uuid.UUID(site_id))
    assert cred.encrypted_refresh_token is None
    assert cred.encrypted_access_token is None
