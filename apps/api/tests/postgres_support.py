"""Shared Postgres reachability check for integration tests."""

from __future__ import annotations

import os

from sqlalchemy import create_engine, text

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5432/website_intelligence",
)

POSTGRES_SKIP_REASON = (
    "Postgres unavailable (Docker daemon down or DB not reachable at DATABASE_URL="
    f"{DATABASE_URL!r})"
)


def postgres_available() -> bool:
    engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2},
    )
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
    finally:
        engine.dispose()