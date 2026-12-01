"""Admin JWT auth (Task 3). Integration tests need Postgres; unit tests always run."""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.security.jwt import create_access_token, decode_user_id
from app.security.passwords import hash_password, verify_password
from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "test-admin-password"

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)


def test_password_hash_and_verify_roundtrip():
    plain = "integration-test-password"
    digest = hash_password(plain)
    assert digest != plain
    assert verify_password(plain, digest)
    assert not verify_password("wrong", digest)


def test_jwt_encode_decode_roundtrip():
    user_id = uuid.uuid4()
    secret = "unit-test-jwt-secret-key"
    token = create_access_token(user_id, secret)
    assert decode_user_id(token, secret) == user_id

    import jwt

    with pytest.raises(jwt.PyJWTError):
        decode_user_id(token, "other-secret")


@pytest.fixture(scope="module")
def auth_db_engine():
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
def auth_client(auth_db_engine, monkeypatch):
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


@requires_postgres
def test_login_returns_access_token(auth_client):
    response = auth_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 200
    body = response.json()
    assert "access_token" in body
    assert isinstance(body["access_token"], str)
    assert len(body["access_token"]) > 20


@requires_postgres
def test_login_wrong_password_returns_401(auth_client):
    response = auth_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": "wrong-password"},
    )
    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "invalid_credentials"


@requires_postgres
def test_protected_route_without_token_returns_401(auth_client):
    response = auth_client.get("/api/v1/auth/me")
    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "unauthorized"


@requires_postgres
def test_protected_route_with_valid_token(auth_client):
    login = auth_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    token = login.json()["access_token"]
    response = auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == ADMIN_EMAIL
    assert body["locale"] == "zh-CN"


@requires_postgres
def test_me_returns_default_locale_zh_cn(auth_client):
    login = auth_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    token = login.json()["access_token"]
    response = auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == ADMIN_EMAIL
    assert body["locale"] == "zh-CN"


@requires_postgres
def test_patch_me_locale_updates(auth_client):
    login = auth_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    patched = auth_client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"locale": "en"},
    )
    assert patched.status_code == 200
    assert patched.json()["locale"] == "en"
    me = auth_client.get("/api/v1/auth/me", headers=headers)
    assert me.json()["locale"] == "en"


@requires_postgres
def test_patch_me_locale_rejects_invalid(auth_client):
    login = auth_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    token = login.json()["access_token"]
    response = auth_client.patch(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
        json={"locale": "fr"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


@requires_postgres
def test_patch_me_requires_auth(auth_client):
    response = auth_client.patch("/api/v1/auth/me", json={"locale": "en"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"