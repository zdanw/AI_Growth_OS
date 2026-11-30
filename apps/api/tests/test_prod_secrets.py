import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import PLACEHOLDER_JWT_SECRET, get_settings
from app.main import app

PLACEHOLDER_KEY = "0" * 64
PRODUCTION_ADMIN_PASSWORD = "strong-production-admin-seed-password"


def test_production_rejects_placeholder_credential_encrypt_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", PLACEHOLDER_KEY)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    from app.config import Settings

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert "CREDENTIAL_ENCRYPT_KEY" in str(exc_info.value)


def test_production_rejects_placeholder_jwt_secret_key(monkeypatch):
    real_key = "a" * 64
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", real_key)
    monkeypatch.setenv("JWT_SECRET_KEY", PLACEHOLDER_JWT_SECRET)
    monkeypatch.setenv("ADMIN_SEED_PASSWORD", PRODUCTION_ADMIN_PASSWORD)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    from app.config import Settings

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert "JWT_SECRET_KEY" in str(exc_info.value)


def test_production_rejects_default_admin_seed_password(monkeypatch):
    real_key = "a" * 64
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", real_key)
    monkeypatch.setenv("JWT_SECRET_KEY", "production-jwt-secret-with-enough-entropy")
    monkeypatch.setenv("ADMIN_SEED_PASSWORD", "admin")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    from app.config import Settings

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert "ADMIN_SEED_PASSWORD" in str(exc_info.value)


def test_development_allows_placeholder_credential_encrypt_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", PLACEHOLDER_KEY)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    from app.config import Settings

    settings = Settings()
    assert settings.credential_encrypt_key == PLACEHOLDER_KEY


def test_production_accepts_non_placeholder_key(monkeypatch):
    real_key = "a" * 64
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", real_key)
    monkeypatch.setenv("JWT_SECRET_KEY", "production-jwt-secret-with-enough-entropy")
    monkeypatch.setenv("ADMIN_SEED_PASSWORD", PRODUCTION_ADMIN_PASSWORD)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    from app.config import Settings

    settings = Settings()
    assert settings.credential_encrypt_key == real_key


def test_get_settings_rejects_production_placeholder(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", PLACEHOLDER_KEY)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    with pytest.raises(ValidationError) as exc_info:
        get_settings()

    assert "CREDENTIAL_ENCRYPT_KEY" in str(exc_info.value)


def test_api_startup_lifespan_rejects_production_placeholder(monkeypatch):
    """Covers the same get_settings() path used by the API process at startup."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", PLACEHOLDER_KEY)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    with pytest.raises(ValidationError) as exc_info:
        with TestClient(app):
            pass

    assert "CREDENTIAL_ENCRYPT_KEY" in str(exc_info.value)


def test_api_startup_lifespan_loads_get_settings_in_development(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", PLACEHOLDER_KEY)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert get_settings().app_env == "development"