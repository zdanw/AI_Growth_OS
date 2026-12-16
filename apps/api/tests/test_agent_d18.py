"""Phase3 M3 D18: backfill, dual UK, GEO gate, coalesce read path."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, orm, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

ENCRYPT_KEY = "b" * 64
RULESET_VERSION = "phase3-r6-geo-v1"


@pytest.fixture(scope="module")
def d18_engine():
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
def db(d18_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY
    factory = orm.sessionmaker(bind=d18_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _site(db: Session):
    from app.models import Site

    domain = f"d18-{uuid.uuid4().hex[:10]}.example"
    site = Site(
        id=uuid.uuid4(),
        name="d18",
        domain=domain,
        timezone="UTC",
        currency="USD",
        allowed_hosts=[domain],
    )
    db.add(site)
    db.flush()
    return site


def _seo_finding(db: Session, site):
    from app.models import DiagnosisFinding, DiagnosisRun, DiagnosisRuleConfigVersion

    config_json = {"rules": {}}
    cfg = DiagnosisRuleConfigVersion(
        id=uuid.uuid4(),
        site_id=site.id,
        version=1,
        status="published",
        config_json=config_json,
        config_hash=hashlib.sha256(
            json.dumps(config_json, sort_keys=True).encode()
        ).hexdigest(),
        published_at=datetime.now(timezone.utc),
    )
    db.add(cfg)
    db.flush()
    run = DiagnosisRun(
        id=uuid.uuid4(),
        site_id=site.id,
        status="complete",
        config_version_id=cfg.id,
        ruleset_version=RULESET_VERSION,
        input_fingerprint="fp",
        evidence_snapshot_json={},
    )
    db.add(run)
    db.flush()
    finding = DiagnosisFinding(
        id=uuid.uuid4(),
        site_id=site.id,
        run_id=run.id,
        finding_identity_hash=uuid.uuid4().hex,
        rule_id="R1-TECH-001",
        causal_layer=1,
        severity="medium",
        title="t",
        detail="d",
        evidence={},
        status="open",
        rule_config_version_id=cfg.id,
        ruleset_version=RULESET_VERSION,
    )
    db.add(finding)
    db.flush()
    return finding


def _geo_finding(db: Session, site):
    from app.models.geo import (
        GeoFinding,
        GeoQuestionBank,
        GeoQuestionBankVersion,
        GeoRun,
    )

    bank = GeoQuestionBank(site_id=site.id, name="b")
    db.add(bank)
    db.flush()
    ver = GeoQuestionBankVersion(
        site_id=site.id,
        bank_id=bank.id,
        version_no=1,
        status="published",
        questions=[{"question_id": "q1", "text": "Q?"}],
        published_at=datetime.now(timezone.utc),
    )
    db.add(ver)
    db.flush()
    run = GeoRun(
        site_id=site.id,
        bank_version_id=ver.id,
        status="closed",
        completion_status="complete",
        platforms=["chatgpt"],
        expected_slots=1,
        idempotency_key=uuid.uuid4().hex,
        request_fingerprint="fp",
    )
    db.add(run)
    db.flush()
    finding = GeoFinding(
        site_id=site.id,
        run_id=run.id,
        finding_identity_hash=uuid.uuid4().hex,
        rule_id="GEO-MENTION-001",
        severity="medium",
        title="geo",
        detail="d",
        evidence={},
        status="open",
        metric_grade_at_open="official",
        ruleset_version=RULESET_VERSION,
    )
    db.add(finding)
    db.flush()
    return finding


def _proposed_seo_task(db: Session, site, finding, *, task_type: str = "suggestion_brief"):
    from app.models import AgentTask

    task = AgentTask(
        site_id=site.id,
        finding_id=finding.id,
        source_kind="seo_finding",
        seo_finding_id=finding.id,
        geo_finding_id=None,
        task_type=task_type,
        title="a",
        brief_json={},
        generation_status="pending",
    )
    db.add(task)
    db.flush()
    task.generation_status = "running"
    db.flush()
    task.generation_status = "succeeded"
    task.status = "proposed"
    db.flush()
    return task


@requires_postgres
def test_d18_columns_and_indexes(d18_engine):
    with d18_engine.connect() as conn:
        cols = {
            r[0]
            for r in conn.execute(
                text(
                    """
                    SELECT column_name FROM information_schema.columns
                    WHERE table_name='agent_tasks'
                    """
                )
            )
        }
        assert {"source_kind", "seo_finding_id", "geo_finding_id"} <= cols
        idxs = [
            r[0]
            for r in conn.execute(
                text(
                    """
                    SELECT indexname FROM pg_indexes
                    WHERE tablename='agent_tasks'
                    """
                )
            )
        ]
        assert "uq_agent_tasks_active_seo_type" in idxs
        assert "uq_agent_tasks_active_geo_type" in idxs
        assert "uq_agent_tasks_active_finding_type" not in idxs


@requires_postgres
def test_seo_dual_write_and_active_uk(db: Session):
    from app.models import AgentTask

    site = _site(db)
    finding = _seo_finding(db, site)
    _proposed_seo_task(db, site, finding)
    t2 = AgentTask(
        site_id=site.id,
        finding_id=finding.id,
        source_kind="seo_finding",
        seo_finding_id=finding.id,
        geo_finding_id=None,
        task_type="suggestion_brief",
        title="b",
        brief_json={},
        generation_status="pending",
    )
    db.add(t2)
    db.flush()
    t2.generation_status = "running"
    db.flush()
    t2.generation_status = "succeeded"
    t2.status = "proposed"
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


@requires_postgres
def test_geo_uk_and_request_gate(db: Session, monkeypatch):
    from app.config import get_settings
    from app.models import AgentTask
    from app.services import agent_orchestrator

    site = _site(db)
    finding = _geo_finding(db, site)

    monkeypatch.setenv("GEO_TASKS_ENABLED", "false")
    get_settings.cache_clear()
    with pytest.raises(agent_orchestrator.GeoTasksDisabled):
        agent_orchestrator.request_geo_suggestion(
            db, site_id=site.id, geo_finding_id=finding.id
        )

    monkeypatch.setenv("GEO_TASKS_ENABLED", "true")
    get_settings.cache_clear()
    task = agent_orchestrator.request_geo_suggestion(
        db, site_id=site.id, geo_finding_id=finding.id
    )
    assert task.source_kind == "geo_finding"
    assert task.geo_finding_id == finding.id
    assert task.seo_finding_id is None
    assert task.finding_id is None
    assert task.task_type == "geo_mention_brief"
    db.flush()
    task.generation_status = "running"
    db.flush()
    task.generation_status = "succeeded"
    task.status = "proposed"
    db.flush()

    t2 = AgentTask(
        site_id=site.id,
        finding_id=None,
        source_kind="geo_finding",
        seo_finding_id=None,
        geo_finding_id=finding.id,
        task_type="geo_mention_brief",
        title="dup",
        brief_json={},
        generation_status="pending",
    )
    db.add(t2)
    db.flush()
    t2.generation_status = "running"
    db.flush()
    t2.generation_status = "succeeded"
    t2.status = "proposed"
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_resolve_seo_coalesce():
    from types import SimpleNamespace

    from app.services.agent_source import resolve_seo_finding_id

    a = uuid.uuid4()
    b = uuid.uuid4()
    assert resolve_seo_finding_id(SimpleNamespace(seo_finding_id=a, finding_id=b)) == a
    assert resolve_seo_finding_id(SimpleNamespace(seo_finding_id=None, finding_id=b)) == b


@requires_postgres
def test_new_task_types_accepted(db: Session):
    site = _site(db)
    finding = _seo_finding(db, site)
    task = _proposed_seo_task(db, site, finding, task_type="backlink_need_brief")
    assert task.task_type == "backlink_need_brief"
