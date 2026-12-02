"""Shared Postgres reachability check for integration tests.

Uses a dedicated test database by default so pytest DROP SCHEMA cannot wipe
local development data in `website_intelligence`.
"""

from __future__ import annotations

import os

from sqlalchemy import create_engine, text

# Prefer TEST_DATABASE_URL. Never default to the app DATABASE_URL — tests
# recreate schema with DROP SCHEMA CASCADE.
DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5432/website_intelligence_test",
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
        if os.environ.get("REQUIRE_POSTGRES"):
            # CI sets REQUIRE_POSTGRES=1 so the suite cannot "pass" by skipping.
            raise RuntimeError(
                "Postgres is required but unreachable at "
                f"{DATABASE_URL!r}; start the service or fix TEST_DATABASE_URL"
            ) from None
        return False
    finally:
        engine.dispose()