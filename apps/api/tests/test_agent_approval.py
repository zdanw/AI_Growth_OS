"""Task 12: agent task approval state machine (AGENT_TASK_CONTRACT §4, frozen)."""

from __future__ import annotations

import json
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available
from tests.test_diagnosis_job import RULESET_VERSION, _published_config, _queued_run, _site

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "test-admin-password"
ENCRYPT_KEY = "b" * 64


@pytest.fixture(scope="module")
def approval_db_engine():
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
def db(approval_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = __import__("sqlalchemy").orm.sessionmaker(
        bind=approval_db_engine, autoflush=False, autocommit=False
    )
    session = factory()
    session.begin()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _task(db: Session, *, status: str | None = "proposed", site=None):
    """Succeeded agent task in the given human status (walks legal combos)."""
    from sqlalchemy import select as _select

    from app.models import AgentTask, DiagnosisFinding, DiagnosisRuleConfigVersion

    if site is None:
        site = _site(db)
    config = db.scalar(
        _select(DiagnosisRuleConfigVersion).where(
            DiagnosisRuleConfigVersion.site_id == site.id,
            DiagnosisRuleConfigVersion.status == "published",
        )
    )
    if config is None:
        config = _published_config(db, site)
    run = _queued_run(db, site, config)
    finding = DiagnosisFinding(
        finding_identity_hash=f"ap-{uuid.uuid4().hex[:12]}",
        run_id=run.id,
        site_id=site.id,
        rule_id="R1-TECH-001",
        causal_layer=1,
        severity="low",
        title="审批测试 finding",
        detail="d",
        evidence={"k": 1},
        status="open",
        rule_config_version_id=config.id,
        ruleset_version=RULESET_VERSION,
    )
    db.add(finding)
    db.flush()
    task = AgentTask(
        site_id=site.id,
        finding_id=finding.id,
        source_kind="seo_finding",
        seo_finding_id=finding.id,
        geo_finding_id=None,
        task_type="suggestion_brief",
        title="t",
        brief_json={"action_steps": ["a"], "risk_notes": "r", "user_experience_field": ""},
        generation_status="pending",
    )
    db.add(task)
    db.flush()
    if status is not None:
        task.generation_status = "running"
        db.flush()
        task.generation_status = "succeeded"
        task.status = "proposed"
        db.flush()
        task.status = status  # 由 proposed 迁移到目标状态（走合法路径）
        if status == "dismissed":
            task.dismissed_reason = "seed"
        if status == "blocked":
            task.blocked_reason = "seed"
        db.flush()
    return task


def _transition(db: Session, task_id: uuid.UUID, action: str, reason: str | None = None):
    from app.services.agent_orchestrator import transition_task

    return transition_task(
        db, task_id=task_id, action=action, actor_user_id=uuid.uuid4(), reason=reason
    )


def _audit_payloads(db: Session, action: str) -> list[dict]:
    from app.models import AuditEvent

    rows = list(
        db.scalars(select(AuditEvent).where(AuditEvent.action == action)).all()
    )
    return [r.payload for r in rows]


# --- 合法迁移表 ---


@requires_postgres
def test_legal_transitions_succeed(db: Session):
    # proposed → approved
    t = _task(db, status="proposed")
    assert _transition(db, t.id, "approve").status == "approved"
    # approved → blocked
    assert _transition(db, t.id, "block", reason="等待资质").status == "blocked"
    # blocked → approved
    assert _transition(db, t.id, "approve").status == "approved"
    # approved → dismissed
    assert _transition(db, t.id, "dismiss", reason="不再需要").status == "dismissed"
    # dismissed → proposed (reopen)
    assert _transition(db, t.id, "reopen").status == "proposed"
    # proposed → dismissed → reopen → approved → completed（人工确认终态）
    _transition(db, t.id, "dismiss", reason="搁置")
    _transition(db, t.id, "reopen")
    _transition(db, t.id, "approve")
    assert _transition(db, t.id, "complete").status == "completed"


@requires_postgres
def test_blocked_to_completed(db: Session):
    t = _task(db, status="approved")
    _transition(db, t.id, "block", reason="外部依赖")
    assert _transition(db, t.id, "complete").status == "completed"


@requires_postgres
def test_illegal_transitions_raise_422_reasons(db: Session):
    from app.services.agent_orchestrator import TaskTransitionError

    cases = [
        ("proposed", "complete", None),          # proposed→completed 非法
        ("proposed", "block", "r"),              # proposed→blocked 非法
        ("proposed", "reopen", None),            # proposed→reopen 非法
        ("approved", "approve", None),           # approved→approved 非法
        ("dismissed", "approve", None),          # dismissed→approved 非法
    ]
    for status, action, reason in cases:
        t = _task(db, status=status)
        with pytest.raises(TaskTransitionError) as exc:
            _transition(db, t.id, action, reason)
        assert exc.value.reason == "invalid_state_transition"


@requires_postgres
def test_completed_is_terminal(db: Session):
    from app.services.agent_orchestrator import TaskTransitionError

    t = _task(db, status="approved")
    _transition(db, t.id, "complete")
    for action, reason in (("approve", None), ("dismiss", "r"), ("reopen", None)):
        with pytest.raises(TaskTransitionError):
            _transition(db, t.id, action, reason)


@requires_postgres
def test_generation_rows_cannot_transition(db: Session):
    """pending/running/failed 生成行（status NULL）不得进入人工状态机。"""
    from app.services.agent_orchestrator import TaskTransitionError

    for gen in ("pending", "running", "failed"):
        t = _task(db, status=None)
        t.generation_status = gen
        db.flush()
        with pytest.raises(TaskTransitionError) as exc:
            _transition(db, t.id, "approve")
        assert exc.value.reason == "generation_not_succeeded"


@requires_postgres
def test_dismiss_and_block_require_reason(db: Session):
    from app.services.agent_orchestrator import TaskTransitionError

    t = _task(db, status="proposed")
    with pytest.raises(TaskTransitionError) as exc:
        _transition(db, t.id, "dismiss", reason=None)
    assert exc.value.reason == "dismissed_reason_required"

    t2 = _task(db, status="approved")
    with pytest.raises(TaskTransitionError) as exc2:
        _transition(db, t2.id, "block", reason=None)
    assert exc2.value.reason == "blocked_reason_required"


# --- 审计 ---


@requires_postgres
def test_every_transition_writes_audit_with_actor_and_chain(db: Session):
    t = _task(db, status="proposed")
    actor = uuid.uuid4()
    from app.services.agent_orchestrator import transition_task

    transition_task(db, task_id=t.id, action="approve", actor_user_id=actor)
    payloads = _audit_payloads(db, "agent.task_approved")
    assert len(payloads) == 1
    assert payloads[0]["from_status"] == "proposed"
    assert payloads[0]["to_status"] == "approved"

    db.refresh(t)
    assert t.approved_by == actor
    assert t.approved_at is not None


@requires_postgres
def test_audit_actions_use_full_english_past_tense_names(db: Session):
    """Regression: never emit dismissd/blockd via naive action+'d'."""
    from app.models import AuditEvent
    from app.services.agent_orchestrator import transition_task

    actor = uuid.uuid4()
    t = _task(db, status="proposed")
    transition_task(db, task_id=t.id, action="approve", actor_user_id=actor)
    transition_task(db, task_id=t.id, action="block", actor_user_id=actor, reason="wait")
    transition_task(db, task_id=t.id, action="complete", actor_user_id=actor)

    t2 = _task(db, status="proposed")
    transition_task(db, task_id=t2.id, action="dismiss", actor_user_id=actor, reason="nope")
    transition_task(db, task_id=t2.id, action="reopen", actor_user_id=actor)

    actions = {
        row.action
        for row in db.scalars(
            select(AuditEvent).where(AuditEvent.actor_user_id == actor)
        ).all()
    }
    assert actions == {
        "agent.task_approved",
        "agent.task_blocked",
        "agent.task_completed",
        "agent.task_dismissed",
        "agent.task_reopened",
    }
    assert "agent.task_dismissd" not in actions
    assert "agent.task_blockd" not in actions


@requires_postgres
def test_reopen_records_reopened_by_at(db: Session):
    t = _task(db, status="approved")
    _transition(db, t.id, "dismiss", reason="r")
    actor = uuid.uuid4()
    from app.services.agent_orchestrator import transition_task

    transition_task(db, task_id=t.id, action="reopen", actor_user_id=actor)
    db.refresh(t)
    assert t.reopened_by == actor
    assert t.reopened_at is not None
    assert t.status == "proposed"


# --- 批量审批：逐条迁移逐条审计 ---


@requires_postgres
def test_batch_approve_mixed_results_with_per_item_audit(db: Session):
    t1 = _task(db, status="proposed")
    t2 = _task(db, status="proposed")
    missing_id = uuid.uuid4()

    from app.services.agent_orchestrator import transition_task, TaskTransitionError

    results = []
    for tid in (t1.id, missing_id, t2.id):
        try:
            task = transition_task(db, task_id=tid, action="approve", actor_user_id=uuid.uuid4())
            results.append((tid, True, task.status))
        except TaskTransitionError as exc:
            results.append((tid, False, exc.reason))

    assert results[0] == (t1.id, True, "approved")
    assert results[1][1] is False and results[1][2] == "task_not_found"
    assert results[2] == (t2.id, True, "approved")
    assert len(_audit_payloads(db, "agent.task_approved")) == 2  # 逐条审计


# --- API 层 ---


@pytest.fixture
def approval_client(approval_db_engine, monkeypatch):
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
def ap_auth_headers(approval_client: TestClient) -> dict[str, str]:
    login = approval_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@requires_postgres
def test_approval_endpoints_contract(approval_client, ap_auth_headers):
    from app.db import get_session_factory

    session = get_session_factory()()
    site = _site(session)
    t = _task(session, status="proposed", site=site)
    site_id = str(site.id)
    t_id = str(t.id)
    session.commit()
    session.close()

    base = f"/api/v1/sites/{site_id}/agent/tasks/{t_id}"
    resp = approval_client.post(f"{base}/approve", headers=ap_auth_headers, json={})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"site_id": site_id, "task_id": t_id, "status": "approved"}

    # completed 仅能由人工确认触达（此任务为 approved → complete 合法）
    resp = approval_client.post(f"{base}/complete", headers=ap_auth_headers, json={})
    assert resp.status_code == 200
    assert resp.json()["status"] == "completed"

    # 终态后任何迁移 → 422 invalid_state_transition
    resp = approval_client.post(f"{base}/reopen", headers=ap_auth_headers, json={})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_state_transition"


@requires_postgres
def test_dismiss_requires_reason_via_api(approval_client, ap_auth_headers):
    from app.db import get_session_factory

    session = get_session_factory()()
    site = _site(session)
    t = _task(session, status="proposed", site=site)
    site_id, t_id = str(site.id), str(t.id)
    session.commit()
    session.close()

    base = f"/api/v1/sites/{site_id}/agent/tasks/{t_id}"
    resp = approval_client.post(f"{base}/dismiss", headers=ap_auth_headers, json={})
    assert resp.status_code == 422
    resp = approval_client.post(
        f"{base}/dismiss", headers=ap_auth_headers, json={"reason": "不需要"}
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "dismissed"


@requires_postgres
def test_batch_approve_endpoint(approval_client, ap_auth_headers):
    from app.db import get_session_factory

    session = get_session_factory()()
    site = _site(session)
    t1 = _task(session, status="proposed", site=site)
    t2 = _task(session, status="proposed", site=site)
    site_id = str(site.id)
    ids = [str(t1.id), str(t2.id)]
    session.commit()
    session.close()

    resp = approval_client.post(
        f"/api/v1/sites/{site_id}/agent/tasks/batch-approve",
        headers=ap_auth_headers,
        json={"ids": ids},
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert all(i["ok"] and i["status"] == "approved" for i in items)
