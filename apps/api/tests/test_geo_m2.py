"""Phase3 M2 GEO: bank → run → answer → close → metrics/findings."""

from __future__ import annotations

import os
import uuid
from typing import Any

import pytest
from sqlalchemy import create_engine, orm, select, text
from sqlalchemy.orm import Session

from app.services.geo_bank import create_bank, publish_version
from app.services.geo_common import GeoError, request_fingerprint
from app.services.geo_parse import compute_metrics, run_parse_job
from app.services.geo_runs import (
    close_run,
    create_run,
    infer_citation_status,
    put_answer,
)
from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

ENCRYPT_KEY = "b" * 64


@pytest.fixture(scope="module")
def geo_db_engine():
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
def db(geo_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import BusinessProfile, Site

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = orm.sessionmaker(bind=geo_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    domain = f"geo-{uuid.uuid4().hex[:10]}.example.com"
    site = Site(
        id=uuid.uuid4(),
        name="geo-test",
        domain=domain,
        timezone="UTC",
        currency="USD",
        allowed_hosts=[domain],
    )
    session.add(site)
    session.flush()
    session.add(
        BusinessProfile(
            site_id=site.id,
            profile_json={"brand_name": "BrandX"},
        )
    )
    session.flush()
    session.info["site_id"] = site.id
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def test_request_fingerprint_platform_set_semantic():
    a = request_fingerprint(
        bank_version_id="11111111-1111-1111-1111-111111111111",
        platforms=["gemini", "chatgpt"],
    )
    b = request_fingerprint(
        bank_version_id="11111111-1111-1111-1111-111111111111",
        platforms=["chatgpt", "gemini", "chatgpt"],
    )
    assert a == b


def test_infer_citation_status_fixture_cases():
    status, _ = infer_citation_status(
        cited_urls=["https://example.com/product"],
        list_completeness="complete",
        site_domain="example.com",
    )
    assert status == "confirmed_site"

    status, _ = infer_citation_status(
        cited_urls=[],
        list_completeness="unknown",
        site_domain="example.com",
    )
    assert status == "unresolved"

    status, _ = infer_citation_status(
        cited_urls=["https://other.com/a", "https://wiki.org/b"],
        list_completeness="complete",
        site_domain="example.com",
    )
    assert status == "confirmed_none"


@requires_postgres
def test_geo_idempotent_run_and_conflict(db: Session):
    site_id = db.info["site_id"]
    bank, draft = create_bank(
        db,
        site_id=site_id,
        name="Bank",
        questions=[
            {"question_id": "q1", "text": "Who is BrandX?"},
            {"question_id": "q2", "text": "Alternatives?"},
        ],
    )
    published = publish_version(db, site_id=site_id, version_id=draft.id)
    db.flush()

    run1, replay1 = create_run(
        db,
        site_id=site_id,
        bank_version_id=published.id,
        platforms=["chatgpt", "gemini"],
        idempotency_key="key-1",
    )
    assert not replay1
    assert run1.expected_slots == 4

    run2, replay2 = create_run(
        db,
        site_id=site_id,
        bank_version_id=published.id,
        platforms=["gemini", "chatgpt"],
        idempotency_key="key-1",
    )
    assert replay2
    assert run2.id == run1.id

    with pytest.raises(GeoError) as exc:
        create_run(
            db,
            site_id=site_id,
            bank_version_id=published.id,
            platforms=["chatgpt"],
            idempotency_key="key-1",
        )
    assert exc.value.code == "idempotency_key_conflict"
    assert exc.value.http_status == 409


@requires_postgres
def test_geo_close_partial_and_parse(db: Session):
    from app.models.geo import GeoCollectionSlot, GeoFinding, GeoMetricSnapshot

    site_id = db.info["site_id"]
    _bank, draft = create_bank(
        db,
        site_id=site_id,
        name="Bank2",
        questions=[
            {"question_id": "q1", "text": "Who is BrandX?"},
            {"question_id": "q2", "text": "Alternatives?"},
        ],
    )
    published = publish_version(db, site_id=site_id, version_id=draft.id)
    run, _ = create_run(
        db,
        site_id=site_id,
        bank_version_id=published.id,
        platforms=["chatgpt", "gemini"],
        idempotency_key="key-close",
    )
    slots = list(
        db.scalars(
            select(GeoCollectionSlot).where(
                GeoCollectionSlot.site_id == site_id,
                GeoCollectionSlot.run_id == run.id,
            )
        ).all()
    )
    # Fill 3 of 4; leave one pending → partial
    for slot in slots[:3]:
        urls: list[str]
        completeness: str
        if slot.question_id == "q1" and slot.platform == "chatgpt":
            text = "BrandX is mentioned. See https://example.com/product"
            # site domain is geo-xxx.example.com — use that host for confirmed_site
            site_domain = db.get(
                __import__("app.models", fromlist=["Site"]).Site, site_id
            ).domain
            urls = [f"https://{site_domain}/product"]
            completeness = "complete"
        else:
            text = "Several vendors exist."
            urls = []
            completeness = "unknown"
        put_answer(
            db,
            site_id=site_id,
            run_id=run.id,
            slot_id=slot.id,
            answer_text=text,
            cited_urls=urls,
            citation_list_completeness=completeness,
            actor_user_id=None,
        )

    with pytest.raises(GeoError) as exc:
        close_run(db, site_id=site_id, run_id=run.id, allow_partial=False)
    assert exc.value.code == "pending_slots_remain"

    closed, job = close_run(db, site_id=site_id, run_id=run.id, allow_partial=True)
    assert closed.status == "closed"
    assert closed.completion_status == "partial"
    assert job.status == "queued"

    # pending still pending
    pending = [
        s
        for s in db.scalars(
            select(GeoCollectionSlot).where(GeoCollectionSlot.run_id == run.id)
        ).all()
        if s.slot_status == "pending"
    ]
    assert len(pending) == 1

    run_parse_job(db, site_id=site_id, parse_job_id=job.id)
    db.flush()
    snap = db.scalar(
        select(GeoMetricSnapshot).where(GeoMetricSnapshot.run_id == run.id)
    )
    assert snap is not None
    assert snap.metrics["mention_rate"]["grade"] == "observational"
    findings = list(
        db.scalars(select(GeoFinding).where(GeoFinding.run_id == run.id)).all()
    )
    assert findings
    assert any(f.blocked_reason == "geo_metric_not_official" for f in findings)


@requires_postgres
def test_geo_complete_official_gate_math(db: Session):
    site_id = db.info["site_id"]
    questions = [{"question_id": f"q{i}", "text": f"Q{i} BrandX?"} for i in range(5)]
    _bank, draft = create_bank(
        db, site_id=site_id, name="Bank3", questions=questions
    )
    published = publish_version(db, site_id=site_id, version_id=draft.id)
    run, _ = create_run(
        db,
        site_id=site_id,
        bank_version_id=published.id,
        platforms=["chatgpt", "gemini"],
        idempotency_key="key-complete",
    )
    from app.models.geo import GeoCollectionSlot

    site = db.get(__import__("app.models", fromlist=["Site"]).Site, site_id)
    assert site is not None
    slots = list(
        db.scalars(
            select(GeoCollectionSlot).where(GeoCollectionSlot.run_id == run.id)
        ).all()
    )
    assert len(slots) == 10
    for slot in slots:
        put_answer(
            db,
            site_id=site_id,
            run_id=run.id,
            slot_id=slot.id,
            answer_text="BrandX details here.",
            cited_urls=[f"https://{site.domain}/p"],
            citation_list_completeness="complete",
            actor_user_id=None,
        )
    closed, job = close_run(db, site_id=site_id, run_id=run.id, allow_partial=False)
    assert closed.completion_status == "complete"
    run_parse_job(db, site_id=site_id, parse_job_id=job.id)
    db.flush()
    metrics = compute_metrics(db, site_id=site_id, run=closed)
    assert metrics["mention_rate"]["N"] == 10
    assert metrics["mention_rate"]["M"] == 10
    assert metrics["mention_rate"]["grade"] == "official"
    assert metrics["citation_visibility"]["grade"] == "official"
