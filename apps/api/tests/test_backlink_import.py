"""Backlink import: freshness, idempotency, publish head switch."""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, orm, select, text
from sqlalchemy.orm import Session

from app.services.backlink_import import (
    BacklinkImportError,
    compute_freshness,
    import_and_publish,
)
from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

ENCRYPT_KEY = "b" * 64


@pytest.fixture(scope="module")
def backlink_db_engine():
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
def db(backlink_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import Site

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = orm.sessionmaker(bind=backlink_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    site = Site(
        id=uuid.uuid4(),
        name="backlink-test",
        domain=f"bl-{uuid.uuid4().hex[:10]}.example",
        timezone="UTC",
        currency="USD",
        allowed_hosts=[],
    )
    session.add(site)
    session.flush()
    session.info["site_id"] = site.id
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def test_compute_freshness_full_snapshot():
    today = date(2026, 12, 16)
    assert (
        compute_freshness(
            import_mode="full_snapshot",
            source_snapshot_date=today - timedelta(days=10),
            last_seen_at_source=None,
            site_today=today,
        )
        == "fresh"
    )
    assert (
        compute_freshness(
            import_mode="full_snapshot",
            source_snapshot_date=today - timedelta(days=40),
            last_seen_at_source=None,
            site_today=today,
        )
        == "stale"
    )
    assert (
        compute_freshness(
            import_mode="full_snapshot",
            source_snapshot_date=None,
            last_seen_at_source=None,
            site_today=today,
        )
        == "unknown"
    )


def test_compute_freshness_incremental_prefers_last_seen():
    today = date(2026, 12, 16)
    last_seen = datetime(2026, 12, 10, tzinfo=timezone.utc)
    assert (
        compute_freshness(
            import_mode="incremental_merge",
            source_snapshot_date=today - timedelta(days=200),
            last_seen_at_source=last_seen,
            site_today=today,
        )
        == "fresh"
    )


@requires_postgres
def test_import_idempotent_and_force(db: Session):
    from app.models.backlinks import BacklinkCoverage, BacklinkEdge

    site_id = db.info["site_id"]
    csv = (
        b"to_url,from_domain\n"
        b"https://example.com/,news.example.org\n"
        b"https://example.com/,blog.foo.com\n"
    )
    scope = {"export_kind": "gsc_linking_sites"}
    job1, deduped1 = import_and_publish(
        db,
        site_id=site_id,
        content=csv,
        source_provider="gsc",
        export_kind="gsc_linking_sites",
        import_mode="full_snapshot",
        extraction_scope=scope,
        source_snapshot_date=date(2026, 12, 10),
        site_today=date(2026, 12, 16),
    )
    db.flush()
    assert not deduped1
    assert job1.status == "published"
    assert job1.generation == 1

    job2, deduped2 = import_and_publish(
        db,
        site_id=site_id,
        content=csv,
        source_provider="gsc",
        export_kind="gsc_linking_sites",
        import_mode="full_snapshot",
        extraction_scope=scope,
        source_snapshot_date=date(2026, 12, 10),
        site_today=date(2026, 12, 16),
    )
    assert deduped2
    assert job2.id == job1.id

    job3, deduped3 = import_and_publish(
        db,
        site_id=site_id,
        content=csv,
        source_provider="gsc",
        export_kind="gsc_linking_sites",
        import_mode="full_snapshot",
        extraction_scope=scope,
        force_reimport=True,
        source_snapshot_date=date(2026, 12, 10),
        site_today=date(2026, 12, 16),
    )
    db.flush()
    assert not deduped3
    assert job3.generation == 2

    current = db.scalars(
        select(BacklinkCoverage).where(
            BacklinkCoverage.site_id == site_id,
            BacklinkCoverage.is_current.is_(True),
        )
    ).all()
    assert len(current) == 1
    assert current[0].generation == 2

    edges = db.scalars(
        select(BacklinkEdge).where(
            BacklinkEdge.site_id == site_id,
            BacklinkEdge.generation == 2,
        )
    ).all()
    assert len(edges) == 2
    assert all(e.freshness_status == "fresh" for e in edges)
    assert {e.from_domain for e in edges} == {"example.org", "foo.com"}


@requires_postgres
def test_import_rejects_invalid_domain(db: Session):
    site_id = db.info["site_id"]
    csv = b"to_url,from_domain\nhttps://example.com/,127.0.0.1\n"
    with pytest.raises(BacklinkImportError) as exc:
        import_and_publish(
            db,
            site_id=site_id,
            content=csv,
            source_provider="gsc",
            export_kind="gsc_linking_sites",
            import_mode="full_snapshot",
            extraction_scope={"export_kind": "gsc_linking_sites"},
            source_snapshot_date=date(2026, 12, 10),
            site_today=date(2026, 12, 16),
        )
    assert exc.value.code == "validation_error"
