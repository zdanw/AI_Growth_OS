"""Task 14: Manager orchestration (AGENT_TASK_CONTRACT §7 — decoupled from diagnosis).

- run complete → 独立编排：open findings 按因果链排序、finding_identity 去重合并
- 产出任务清单草稿：全部 proposed，禁止直接 approved
- 幂等：同 run_id 同批次仅产出一次清单（审计指纹账）；失败独立重试且不影响 run 终态
- 编排触发/失败/重试均有审计事件
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available
from tests.test_diagnosis_job import RULESET_VERSION, _published_config, _queued_run, _site

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

ENCRYPT_KEY = "b" * 64


@pytest.fixture(scope="module")
def orchestrator_db_engine():
    from alembic import command
    from alembic.config import Config

    from app.config import get_settings

    os.environ["DATABASE_URL"] = DATABASE_URL
    get_settings.cache_clear()

    eng = create_engine(DATABASE_URL, pool_pre_ping=True)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS citext'))
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto"'))

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
    command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture
def db(orchestrator_db_engine) -> Session:
    from sqlalchemy import orm

    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = orm.sessionmaker(bind=orchestrator_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _completed_run(db: Session, site=None):
    from app.models import DiagnosisRun

    if site is None:
        site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    return site, config, run


def _finding(
    db: Session,
    run,
    config,
    *,
    layer: int,
    severity: str = "medium",
    status: str = "open",
    identity: str | None = None,
    rule_id: str = "R1-TECH-001",
):
    from app.models import DiagnosisFinding

    finding = DiagnosisFinding(
        finding_identity_hash=identity or f"orch-{uuid.uuid4().hex[:12]}",
        run_id=run.id,
        site_id=run.site_id,
        rule_id=rule_id,
        causal_layer=layer,
        severity=severity,
        title=f"L{layer} {rule_id}",
        detail=f"detail for {rule_id} L{layer}",
        evidence={"src": "fixture"},
        status=status,
        blocked_reason="lpv_stale" if status == "blocked" else None,
        rule_config_version_id=config.id,
        ruleset_version=RULESET_VERSION,
    )
    db.add(finding)
    db.flush()
    return finding


def _audit_payloads(db: Session, action: str, run_id: uuid.UUID | None = None) -> list[dict]:
    from app.models import AuditEvent

    rows = list(db.scalars(select(AuditEvent).where(AuditEvent.action == action)).all())
    payloads = [r.payload for r in rows]
    if run_id is not None:
        payloads = [p for p in payloads if p.get("run_id") == str(run_id)]
    return payloads


def _tasks_for_run(db: Session, run):
    from sqlalchemy import orm

    from app.models import AgentTask, DiagnosisFinding

    return list(
        db.scalars(
            select(AgentTask)
            .join(DiagnosisFinding, DiagnosisFinding.id == AgentTask.finding_id)
            .where(DiagnosisFinding.run_id == run.id)
            .order_by(AgentTask.created_at, AgentTask.id)
        ).unique().all()
    )


def _real_rule_id() -> str:
    from app.services.rules_tech import r1_rules

    return r1_rules()[0].spec.rule_id


# --- 主路径：有序 / 去重 / 仅 proposed ---


@requires_postgres
def test_orchestration_ordered_deduped_and_proposed(db: Session):
    from app.services import agent_orchestrator

    site, config, run = _completed_run(db)
    run.status = "complete"
    db.flush()

    real_rule = _real_rule_id()
    # 层内 severity 排序：L3 high 与 L3 low 各一条（identity 不同 → 各产出一条）
    f_l1 = _finding(db, run, config, layer=1, severity="medium", rule_id=real_rule)
    _finding(db, run, config, layer=3, severity="low", rule_id=real_rule)
    _finding(db, run, config, layer=3, severity="high", rule_id=real_rule)
    f_l2 = _finding(db, run, config, layer=2, severity="low", rule_id=real_rule)
    _finding(db, run, config, layer=4, severity="high", status="blocked")       # 不产建议
    _finding(db, run, config, layer=5, severity="high", status="insufficient_data")  # 不产建议
    db.commit()  # 服务内部可能 rollback，种子先行落库

    result = agent_orchestrator.run_manager_orchestration(db, run_id=run.id)
    assert result["status"] == "complete", result

    tasks = _tasks_for_run(db, run)
    assert result["task_count"] == 4
    assert result["skipped_existing"] == 0

    batch = _audit_payloads(db, "agent.orchestration_batch", run_id=run.id)
    assert len(batch) == 1
    # 因果链有序：层 asc；层内 high 优先于 low
    assert batch[0]["ordered_layers"] == [1, 2, 3, 3]
    assert batch[0]["run_id"] == str(run.id)
    assert batch[0]["batch_fingerprint"]
    assert len(_audit_payloads(db, "agent.orchestration_triggered", run_id=run.id)) == 1

    # 全部 proposed 待人工批准；禁止跳过审批
    assert all(t.status == "proposed" for t in tasks)
    assert all(t.generation_status == "succeeded" for t in tasks)

    # 每条 open finding 至多一条任务（无重复）
    assert len({t.finding_id for t in tasks}) == len(tasks)

    # 真实规则模板草稿：action_steps 来自 suggestion_template（零 LLM、零编造）
    by_title = {t.title: t for t in tasks}
    from app.services.rules_tech import r1_rules

    spec = next(r.spec for r in r1_rules() if r.spec.rule_id == real_rule)
    brief = by_title[f_l1.title].brief_json
    assert brief["action_steps"] == [spec.suggestion_template]
    assert brief["risk_notes"] == spec.limitations
    assert brief["user_experience_field"] == ""
    assert brief["evidence"]["rule_id"] == real_rule  # 证据服务端自动填充


def test_dedup_by_identity_merges_cross_rule():
    """§7 去重合并为纯函数：同 identity 的跨规则 findings 只保留优先级最高的一条。"""
    from app.services.agent_orchestrator import dedup_by_identity

    class F:
        def __init__(self, identity: str, label: str):
            self.finding_identity_hash = identity
            self.label = label

    ordered = [F("same-page-problem", "rule-A-high"), F("same-page-problem", "rule-B"), F("other", "C")]
    merged = dedup_by_identity(ordered)  # type: ignore[arg-type]
    assert [f.label for f in merged] == ["rule-A-high", "C"]


@requires_postgres
def test_manual_entry_finding_is_skipped_not_overwritten(db: Session):
    from app.models import AgentTask
    from app.services import agent_orchestrator

    site, config, run = _completed_run(db)
    run.status = "complete"
    db.flush()

    manual_finding = _finding(db, run, config, layer=1, severity="high")
    fresh_finding = _finding(db, run, config, layer=2, severity="low")

    # 人工单条入口已生成（generation 进行中）→ 编排跳过，不覆盖不重复（§7.1）
    manual = AgentTask(
        site_id=site.id,
        finding_id=manual_finding.id,
        source_kind="seo_finding",
        seo_finding_id=manual_finding.id,
        geo_finding_id=None,
        task_type="suggestion_brief",
        title="人工入口任务",
        brief_json={},
        generation_status="pending",
    )
    db.add(manual)
    db.flush()
    db.commit()  # 种子先行落库

    result = agent_orchestrator.run_manager_orchestration(db, run_id=run.id)
    assert result["status"] == "complete"
    assert result["skipped_existing"] == 1
    assert result["task_count"] == 1

    db.expire_all()
    db.refresh(manual)
    assert manual.generation_status == "pending"  # 未被重置
    tasks = _tasks_for_run(db, run)
    assert len(tasks) == 2
    assert {t.task_type for t in tasks} == {"suggestion_brief"}


# --- 幂等与重试 ---


@requires_postgres
def test_orchestration_idempotent_per_run(db: Session):
    from app.services import agent_orchestrator

    _, config, run = _completed_run(db)
    run.status = "complete"
    db.flush()
    _finding(db, run, config, layer=1)
    db.commit()

    first = agent_orchestrator.run_manager_orchestration(db, run_id=run.id)
    assert first["status"] == "complete"

    second = agent_orchestrator.run_manager_orchestration(db, run_id=run.id)
    assert second["status"] == "already_batched"

    tasks = _tasks_for_run(db, run)
    assert len(tasks) == 1  # 未重复产出
    assert len(_audit_payloads(db, "agent.orchestration_batch", run_id=run.id)) == 1


@requires_postgres
def test_orchestration_failure_retry_audits_and_run_untouched(db: Session, monkeypatch):
    from app.services import agent_orchestrator

    _, config, run = _completed_run(db)
    run.status = "complete"
    db.flush()
    _finding(db, run, config, layer=1)
    db.commit()  # 种子先行落库（服务失败路径会 rollback）

    def boom():
        raise RuntimeError("registry exploded")

    monkeypatch.setattr(agent_orchestrator, "_rule_registry", boom)
    failed = agent_orchestrator.run_manager_orchestration(db, run_id=run.id)
    assert failed["status"] == "failed"
    assert failed["error"] == "RuntimeError"

    # 失败审计存在；run 终态不受影响（仍是 complete）
    failed_payloads = _audit_payloads(db, "agent.orchestration_failed", run_id=run.id)
    assert len(failed_payloads) == 1
    assert failed_payloads[0]["run_id"] == str(run.id)
    db.expire_all()
    from app.models import DiagnosisRun

    assert db.get(DiagnosisRun, run.id).status == "complete"
    assert _tasks_for_run(db, run) == []  # 失败不落半批任务

    # 独立重试（解 patch）→ 成功产出清单 + 批次审计；失败审计保留
    monkeypatch.undo()
    retried = agent_orchestrator.run_manager_orchestration(db, run_id=run.id)
    assert retried["status"] == "complete"
    assert len(_tasks_for_run(db, run)) == 1
    assert len(_audit_payloads(db, "agent.orchestration_batch", run_id=run.id)) == 1
    assert len(_audit_payloads(db, "agent.orchestration_failed", run_id=run.id)) == 1


# --- 触发条件 ---


@requires_postgres
def test_orchestration_skipped_when_run_not_complete(db: Session):
    from app.services import agent_orchestrator

    _, config, run = _completed_run(db)  # status=queued
    _finding(db, run, config, layer=1)

    result = agent_orchestrator.run_manager_orchestration(db, run_id=run.id)
    assert result == {"status": "skipped", "reason": "run_not_complete", "run_id": str(run.id)}
    assert _tasks_for_run(db, run) == []


@requires_postgres
def test_orchestration_missing_run(db: Session):
    from app.services import agent_orchestrator

    result = agent_orchestrator.run_manager_orchestration(db, run_id=uuid.uuid4())
    assert result["status"] == "missing_run"
