import os

import pytest
from pydantic import ValidationError

PLACEHOLDER_KEY = "0" * 64


def test_production_rejects_placeholder_credential_encrypt_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", PLACEHOLDER_KEY)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    from app.config import Settings

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert "CREDENTIAL_ENCRYPT_KEY" in str(exc_info.value)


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
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    from app.config import Settings

    settings = Settings()
    assert settings.credential_encrypt_key == real_key