from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PLACEHOLDER_CREDENTIAL_ENCRYPT_KEY = "0" * 64
PLACEHOLDER_JWT_SECRET = "dev-only-change-me"
DEFAULT_ADMIN_SEED_PASSWORD = "admin"

# Prefer apps/api/.env, then repo-root .env (README places the file at repo root).
_CONFIG_DIR = Path(__file__).resolve().parent
_ENV_CANDIDATES = (
    _CONFIG_DIR.parent / ".env",  # apps/api/.env
    _CONFIG_DIR.parents[2] / ".env",  # repo root /.env
)
_ENV_FILES = tuple(path for path in _ENV_CANDIDATES if path.is_file())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILES or ".env",
        extra="ignore",
    )

    app_env: str = "development"
    credential_encrypt_key: str = PLACEHOLDER_CREDENTIAL_ENCRYPT_KEY
    database_url: str = (
        "postgresql+psycopg://postgres:postgres@localhost:5432/website_intelligence"
    )
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret_key: str = PLACEHOLDER_JWT_SECRET
    admin_seed_email: str = "admin@localhost"
    admin_seed_password: str = DEFAULT_ADMIN_SEED_PASSWORD
    google_client_id: str = ""
    google_client_secret: str = ""
    google_oauth_redirect_uri: str = ""
    frontend_base_url: str = "http://localhost:5173"
    # Comma-separated allowlist. Production must set explicit HTTPS origins.
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    login_max_failures: int = 10
    login_failure_window_seconds: int = 900
    data_retention_days: int = 90
    # Phase 2 LLM (DeepSeek only; key never persisted to DB)
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    llm_quota_chat_daily: int = 50
    llm_quota_suggestion_daily: int = 20
    llm_pricing_version: str = "deepseek-chat-v1"
    llm_concurrency_per_site: int = 2
    llm_concurrency_global: int = 8
    # Comma-separated IPs/CIDRs allowed for crawler + LLM egress DNS even when
    # non-global (e.g. 198.18.0.0/16 under Clash fake-ip). Leave empty in production.
    crawl_ip_allowlist: str = ""
    # Phase3 D18-F: GEO agent_tasks writes (403 geo_tasks_disabled when false).
    geo_tasks_enabled: bool = True

    @property
    def crawl_ip_allowlist_entries(self) -> list[str]:
        return [entry.strip() for entry in self.crawl_ip_allowlist.split(",") if entry.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @model_validator(mode="after")
    def reject_placeholder_in_production(self) -> Self:
        if self.app_env != "production":
            return self
        if self.credential_encrypt_key == PLACEHOLDER_CREDENTIAL_ENCRYPT_KEY:
            raise ValueError(
                "CREDENTIAL_ENCRYPT_KEY must not be the placeholder in production"
            )
        if self.jwt_secret_key == PLACEHOLDER_JWT_SECRET:
            raise ValueError("JWT_SECRET_KEY must not be the placeholder in production")
        if self.admin_seed_password == DEFAULT_ADMIN_SEED_PASSWORD:
            raise ValueError(
                "ADMIN_SEED_PASSWORD must not be the default weak value in production"
            )
        origins = self.cors_origin_list
        if not origins:
            raise ValueError("CORS_ORIGINS must list at least one explicit origin in production")
        if any("*" in origin for origin in origins):
            raise ValueError("CORS_ORIGINS must not contain wildcard origins in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()