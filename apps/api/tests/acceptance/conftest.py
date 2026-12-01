"""Acceptance smoke fixtures — same Postgres migrate pattern as sibling suites."""

from __future__ import annotations

import os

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
def acceptance_db_engine():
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
def acceptance_client(acceptance_db_engine, monkeypatch):
    from app.config import get_settings
    from app.db import reset_db_state
    from app.main import app

    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("ADMIN_SEED_EMAIL", ADMIN_EMAIL)
    monkeypatch.setenv("ADMIN_SEED_PASSWORD", ADMIN_PASSWORD)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars!!")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", ENCRYPT_KEY)
    get_settings.cache_clear()
    reset_db_state()

    with TestClient(app) as client:
        yield client

    reset_db_state()
    get_settings.cache_clear()


@pytest.fixture
def auth_headers(acceptance_client: TestClient) -> dict[str, str]:
    login = acceptance_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture
def db_session(acceptance_client: TestClient) -> Session:
    """App-bound session after client has initialized DB state."""
    from app.db import get_session_factory

    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
