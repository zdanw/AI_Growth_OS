"""Task 11: suggestion generation (finding → brief; AGENT_TASK_CONTRACT §3/§7.1)."""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone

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

GOOD_BRIEF = json.dumps(
    {
        "title": "为首页补充转化路径内容",
        "action_steps": ["梳理现有落地页", "补充案例区块"],
        "risk_notes": "改动可能影响首屏加载",
    },
    ensure_ascii=False,
)


class SuggestionStubProvider:
    def __init__(self, *, content: str = GOOD_BRIEF, exc: Exception | None = None):
        from app.llm import LLMResult

        self._LLMResult = LLMResult
        self.content = content
        self.exc = exc
        self.calls: list[dict] = []

    def complete(self, site_id, purpose, logical_request_id, messages, **_):  # noqa: ANN001
        self.calls.append({"purpose": purpose, "site_id": site_id, "messages": messages})
        if self.exc is not None:
            raise self.exc
        return self._LLMResult(
            content=self.content, status="ok", logical_request_id=logical_request_id
        )


@pytest.fixture(scope="module")
def suggestion_db_engine():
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
def db(suggestion_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = __import__("sqlalchemy").orm.sessionmaker(
        bind=suggestion_db_engine, autoflush=False, autocommit=False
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


def _finding(db: Session, *, status: str = "open"):
    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    from app.models import DiagnosisFinding

    finding = DiagnosisFinding(
        finding_identity_hash=f"sg-{uuid.uuid4().hex[:12]}",
        run_id=run.id,
        site_id=site.id,
        rule_id="R1-TECH-001",
        causal_layer=1,
        severity="medium",
        title="标题缺失风险信号",
        detail="首页缺少明确的转化路径内容",
        evidence={"source": "crawl", "note": "demo"},
        status=status,
        rule_config_version_id=config.id,
        ruleset_version=RULESET_VERSION,
    )
    db.add(finding)
    db.flush()
    return finding


def _audit_actions(db: Session) -> list[str]:
    from app.models import AuditEvent

    return [a.action for a in db.scalars(select(AuditEvent)).all()]


# --- 请求受理 ---


@requires_postgres
def test_request_creates_pending_row_and_audits(db: Session):
    from app.services import agent_orchestrator

    finding = _finding(db)
    task = agent_orchestrator.request_suggestion(
        db, site_id=finding.site_id, finding_id=finding.id
    )
    assert task.generation_status == "pending"
    assert task.status is None  # 生成期不存在人工任务状态

    assert "agent.suggestion_requested" in _audit_actions(db)


@requires_postgres
def test_active_task_conflict(db: Session):
    from app.services import agent_orchestrator

    finding = _finding(db)
    task = agent_orchestrator.request_suggestion(
        db, site_id=finding.site_id, finding_id=finding.id
    )
    # 走合法生成状态机制造「有效未完成任务」：succeeded 与 status 同事务落库（§5 CHECK）
    task.generation_status = "running"
    db.flush()
    task.generation_status = "succeeded"
    task.status = "proposed"
    db.flush()

    with pytest.raises(agent_orchestrator.SuggestionConflict):
        agent_orchestrator.request_suggestion(
            db, site_id=finding.site_id, finding_id=finding.id
        )


@requires_postgres
def test_in_flight_generation_conflict(db: Session):
    from app.services import agent_orchestrator

    finding = _finding(db)
    agent_orchestrator.request_suggestion(
        db, site_id=finding.site_id, finding_id=finding.id
    )
    with pytest.raises(agent_orchestrator.SuggestionConflict) as exc:
        agent_orchestrator.request_suggestion(
            db, site_id=finding.site_id, finding_id=finding.id
        )
    assert "in_progress" in str(exc.value)


@requires_postgres
def test_unknown_finding_raises_not_found(db: Session):
    from app.services import agent_orchestrator

    site = _site(db)
    with pytest.raises(agent_orchestrator.SuggestionNotFound):
        agent_orchestrator.request_suggestion(
            db, site_id=site.id, finding_id=uuid.uuid4()
        )


# --- 生成执行 ---


@requires_postgres
def test_generation_success_sets_proposed_with_template_fields(db: Session):
    from app.services import agent_orchestrator

    finding = _finding(db)
    task = agent_orchestrator.request_suggestion(
        db, site_id=finding.site_id, finding_id=finding.id
    )
    provider = SuggestionStubProvider()
    result = agent_orchestrator.run_suggestion_generation(
        db, task_id=task.id, provider=provider
    )
    assert result["status"] == "proposed"

    db.refresh(task)
    assert task.generation_status == "succeeded"
    assert task.status == "proposed"
    assert task.generation_attempts == 1
    brief = task.brief_json
    assert brief["user_experience_field"] == ""  # 真实经验补充位留空
    assert isinstance(brief["action_steps"], list) and brief["action_steps"]
    assert "risk_notes" in brief
    # 证据自动填充自冻结证据（模型无法编造）
    assert brief["evidence"]["finding_evidence"] == {"source": "crawl", "note": "demo"}
    assert provider.calls[0]["purpose"] == "suggestion"
    assert "agent.suggestion_generated" in _audit_actions(db)


@requires_postgres
def test_generation_failure_never_creates_terminal_task(db: Session):
    from app.llm import LLMUnavailable
    from app.services import agent_orchestrator

    finding = _finding(db)
    task = agent_orchestrator.request_suggestion(
        db, site_id=finding.site_id, finding_id=finding.id
    )
    result = agent_orchestrator.run_suggestion_generation(
        db, task_id=task.id, provider=SuggestionStubProvider(exc=LLMUnavailable("down"))
    )
    assert result["status"] == "failed"

    db.refresh(task)
    assert task.generation_status == "failed"
    assert task.status is None  # 不产生人工任务终态
    assert task.generation_error
    assert "agent.suggestion_failed" in _audit_actions(db)


@requires_postgres
def test_quota_exceeded_marks_failed_retryable(db: Session):
    from app.llm import LLMQuotaExceeded
    from app.services import agent_orchestrator

    finding = _finding(db)
    task = agent_orchestrator.request_suggestion(
        db, site_id=finding.site_id, finding_id=finding.id
    )
    agent_orchestrator.run_suggestion_generation(
        db, task_id=task.id, provider=SuggestionStubProvider(exc=LLMQuotaExceeded())
    )
    db.refresh(task)
    assert task.generation_status == "failed"
    assert task.status is None


@requires_postgres
def test_template_invalid_marks_failed(db: Session):
    from app.services import agent_orchestrator

    finding = _finding(db)
    task = agent_orchestrator.request_suggestion(
        db, site_id=finding.site_id, finding_id=finding.id
    )
    agent_orchestrator.run_suggestion_generation(
        db,
        task_id=task.id,
        provider=SuggestionStubProvider(content=json.dumps({"title": "只有标题"})),
    )
    db.refresh(task)
    assert task.generation_status == "failed"
    assert "template_invalid" in (task.generation_error or "")
    assert task.status is None


@requires_postgres
def test_retry_after_failure_succeeds_and_counts_attempts(db: Session):
    from app.llm import LLMUnavailable
    from app.services import agent_orchestrator

    finding = _finding(db)
    task = agent_orchestrator.request_suggestion(
        db, site_id=finding.site_id, finding_id=finding.id
    )
    agent_orchestrator.run_suggestion_generation(
        db, task_id=task.id, provider=SuggestionStubProvider(exc=LLMUnavailable("down"))
    )
    failed_id = task.id

    # 用户重试（复用 failed 行，不新建；触发器禁止 failed→pending，
    # 重试排队语义 = 保持 failed，由 worker claim 走 failed→running）
    retried = agent_orchestrator.request_suggestion(
        db, site_id=finding.site_id, finding_id=finding.id
    )
    assert retried.id == failed_id
    assert retried.generation_status == "failed"
    assert retried.generation_error is None

    result = agent_orchestrator.run_suggestion_generation(
        db, task_id=task.id, provider=SuggestionStubProvider()
    )
    assert result["status"] == "proposed"
    db.refresh(task)
    assert task.generation_attempts == 2  # 每次运行 +1
    assert task.status == "proposed"


@requires_postgres
def test_double_claim_only_first_wins(db: Session):
    from app.services import agent_orchestrator

    finding = _finding(db)
    task = agent_orchestrator.request_suggestion(
        db, site_id=finding.site_id, finding_id=finding.id
    )
    first = agent_orchestrator.claim_suggestion_task(db, task_id=task.id)
    assert first is not None
    second = agent_orchestrator.claim_suggestion_task(db, task_id=task.id)
    assert second is None


# --- API 端点 ---


@pytest.fixture
def suggestion_client(suggestion_db_engine, monkeypatch):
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
def sg_auth_headers(suggestion_client: TestClient) -> dict[str, str]:
    login = suggestion_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@requires_postgres
def test_suggestion_endpoint_202_and_enqueue_failure_503(
    suggestion_client, sg_auth_headers, monkeypatch
):
    from app.workers import enqueue as enqueue_module

    async def ok_enqueue(*, task_id: str) -> str:
        return f"suggestion:{task_id}"

    async def boom(*, task_id: str) -> str:
        raise RuntimeError("redis down")

    monkeypatch.setattr(enqueue_module, "enqueue_suggestion_job", ok_enqueue)
    # 建站 + run + finding via direct DB
    from app.db import get_session_factory

    session = get_session_factory()()
    finding = _finding(session)
    site_id = str(finding.site_id)
    finding_id = str(finding.id)
    session.commit()
    session.close()

    resp = suggestion_client.post(
        f"/api/v1/sites/{site_id}/diagnosis/findings/{finding_id}/suggestion",
        headers=sg_auth_headers,
        json={"task_type": "suggestion_brief"},
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["site_id"] == site_id
    assert body["generation_status"] == "pending"

    # 入队失败 → 503 + 行 failed（无任务终态）
    monkeypatch.setattr(enqueue_module, "enqueue_suggestion_job", boom)
    session2 = get_session_factory()()
    finding2 = _finding(session2)
    site_id2 = str(finding2.site_id)
    finding_id2 = str(finding2.id)
    session2.commit()
    session2.close()

    resp = suggestion_client.post(
        f"/api/v1/sites/{site_id2}/diagnosis/findings/{finding_id2}/suggestion",
        headers=sg_auth_headers,
        json={"task_type": "suggestion_brief"},
    )
    assert resp.status_code == 503
