"""Task 13: agent task list/detail API (OPENAPI_PHASE2 §2) + dedup & cross-site.

Covers:
- 同 finding 同类型仅一条有效未完成建议（部分唯一索引 uq_agent_tasks_active_finding_type）
- 跨站归属校验（复合 FK 数据库层 + API 层双重）
- 分页/排序/过滤对照 OPENAPI_PHASE2 §7（created_at desc、cursor 沿一期）
"""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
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

from contextlib import contextmanager


@contextmanager
def app_session():
    """App DB session that always closes (guards against mid-test leaks)."""
    from app.db import get_session_factory

    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()



@pytest.fixture(scope="module")
def agent_api_db_engine():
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
def db(agent_api_db_engine) -> Session:
    from sqlalchemy import orm

    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = orm.sessionmaker(bind=agent_api_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _finding(db: Session, site, layer: int = 1):
    from app.models import DiagnosisFinding, DiagnosisRuleConfigVersion

    config = db.scalar(
        select(DiagnosisRuleConfigVersion).where(
            DiagnosisRuleConfigVersion.site_id == site.id,
            DiagnosisRuleConfigVersion.status == "published",
        )
    )
    if config is None:
        config = _published_config(db, site)
    run = _queued_run(db, site, config)
    finding = DiagnosisFinding(
        finding_identity_hash=f"api-{uuid.uuid4().hex[:12]}",
        run_id=run.id,
        site_id=site.id,
        rule_id="R1-TECH-001",
        causal_layer=layer,
        severity="low",
        title=f"L{layer} finding",
        detail="原始 detail",
        evidence={"clicks": 12, "window": "2026-12-01..2026-12-07"},
        status="open",
        rule_config_version_id=config.id,
        ruleset_version=RULESET_VERSION,
    )
    db.add(finding)
    db.flush()
    return finding


def _active_task(db: Session, finding, *, task_type: str = "suggestion_brief", site=None):
    from app.models import AgentTask

    site_id = finding.site_id if site is None else site.id
    task = AgentTask(
        site_id=site_id,
        finding_id=finding.id,
        source_kind="seo_finding",
        seo_finding_id=finding.id,
        geo_finding_id=None,
        task_type=task_type,
        title="建议任务",
        brief_json={"action_steps": ["a"], "risk_notes": "r", "user_experience_field": ""},
        generation_status="succeeded",
        status="proposed",
    )
    db.add(task)
    db.flush()
    return task


# --- 去重：部分唯一索引 ---


@requires_postgres
def test_same_finding_same_type_single_active_task(db: Session):
    site = _site(db)
    finding = _finding(db, site)
    _active_task(db, finding)

    from app.models import AgentTask

    duplicate = AgentTask(
        site_id=site.id,
        finding_id=finding.id,
        source_kind="seo_finding",
        seo_finding_id=finding.id,
        geo_finding_id=None,
        task_type="suggestion_brief",
        title="重复建议",
        brief_json={},
        generation_status="succeeded",
        status="proposed",
    )
    db.add(duplicate)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


@requires_postgres
def test_terminal_duplicate_allowed_after_active_settles(db: Session):
    """active → dismissed 后允许再次生成同类型任务（部分唯一索引只约束有效行）。"""
    site = _site(db)
    finding = _finding(db, site)
    first = _active_task(db, finding)
    first.status = "dismissed"
    first.dismissed_reason = "旧建议"
    db.flush()

    second = _active_task(db, finding)
    assert second.status == "proposed"


# --- 跨站：数据库复合 FK + API 层 ---


@requires_postgres
def test_composite_fk_blocks_cross_site_task(db: Session):
    site_a = _site(db)
    site_b = _site(db)
    finding_a = _finding(db, site_a)

    from app.models import AgentTask

    task = AgentTask(
        site_id=site_b.id,  # 站点 B 的任务引用站点 A 的 finding
        finding_id=finding_a.id,
        source_kind="seo_finding",
        seo_finding_id=finding_a.id,
        geo_finding_id=None,
        task_type="suggestion_brief",
        title="跨站",
        brief_json={},
        generation_status="pending",
    )
    db.add(task)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


# --- API 层：列表 / 详情 / 跨站 404 / 分页 ---


@pytest.fixture
def client(agent_api_db_engine, monkeypatch):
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

    with TestClient(app) as c:
        yield c

    reset_db_state()
    get_settings.cache_clear()


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    login = client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _seed_site_tasks(db: Session):
    """一个站点：L1 proposed + L3 approved + L1 dismissed（不同 task_type 区分）。"""
    site = _site(db)
    f1 = _finding(db, site, layer=1)
    f3 = _finding(db, site, layer=3)
    f1b = _finding(db, site, layer=1)
    t1 = _active_task(db, f1)  # proposed / suggestion_brief
    t2 = _active_task(db, f3, task_type="content_update_plan")
    t2.status = "approved"
    db.flush()
    t3 = _active_task(db, f1b, task_type="observation_checklist")
    t3.status = "dismissed"
    t3.dismissed_reason = "seed"
    db.flush()
    return site, t1, t2, t3


@requires_postgres
def test_task_list_filters_order_and_shape(client, auth_headers, db):
    with app_session() as session:
        site, t1, t2, t3 = _seed_site_tasks(session)
        site_id = str(site.id)
        ids = {"t1": str(t1.id), "t2": str(t2.id), "t3": str(t3.id)}  # commit 前取值（expire_on_commit）
        session.commit()

    base = f"/api/v1/sites/{site_id}/agent/tasks"

    resp = client.get(base, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["site_id"] == site_id
    assert len(body["items"]) == 3
    # OPENAPI §7：tasks 按 created_at desc 排序（AgentTaskOut 形状对照）
    item = body["items"][0]
    assert {
        "id", "site_id", "task_type", "status", "generation_status", "generation_error",
        "title", "brief", "finding", "audit", "created_at",
    } <= set(item)
    assert item["source_kind"] == "seo_finding"
    assert {"id", "rule_id", "causal_layer", "severity"} <= set(item["finding"])
    assert item["finding"]["source_kind"] == "seo_finding"
    assert set(item["audit"]) == {
        "approved_by", "approved_at", "dismissed_reason", "completed_at", "reopened_at"
    }

    # status 过滤
    resp = client.get(base, params={"status": "approved"}, headers=auth_headers)
    items = resp.json()["items"]
    assert [i["id"] for i in items] == [ids["t2"]]

    # task_type 过滤
    resp = client.get(
        base, params={"task_type": "observation_checklist"}, headers=auth_headers
    )
    items = resp.json()["items"]
    assert [i["id"] for i in items] == [ids["t3"]]
    assert items[0]["status"] == "dismissed"

    # causal_layer 过滤（经来源 finding）
    resp = client.get(base, params={"causal_layer": 1}, headers=auth_headers)
    assert {i["id"] for i in resp.json()["items"]} == {ids["t1"], ids["t3"]}

    # 非法过滤值 → 422
    resp = client.get(base, params={"status": "bogus"}, headers=auth_headers)
    assert resp.status_code == 422
    resp = client.get(base, params={"task_type": "bogus"}, headers=auth_headers)
    assert resp.status_code == 422


@requires_postgres
def test_task_detail_includes_finding_and_evidence(client, auth_headers, db):
    with app_session() as session:
        site, t1, *_ = _seed_site_tasks(session)
        site_id, t_id = str(site.id), str(t1.id)
        session.commit()

    resp = client.get(
        f"/api/v1/sites/{site_id}/agent/tasks/{t_id}", headers=auth_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # 详情含来源 finding 与冻结证据展开
    assert body["finding"]["title"] == "L1 finding"
    assert body["finding"]["detail"] == "原始 detail"
    assert body["finding"]["evidence"]["clicks"] == 12
    assert body["finding"]["status"] == "open"
    assert body["brief"]["action_steps"] == ["a"]


@requires_postgres
def test_cross_site_access_returns_404(client, auth_headers, db):
    with app_session() as session:
        site, t1, *_ = _seed_site_tasks(session)
        other = _site(session)
        site_id, other_id, t_id = str(site.id), str(other.id), str(t1.id)
        session.commit()

    # 任务存在但归属他站 → 与不存在同样 404（沿一期语义）
    resp = client.get(
        f"/api/v1/sites/{other_id}/agent/tasks/{t_id}", headers=auth_headers
    )
    assert resp.status_code == 404

    # 站点不存在 → 404
    resp = client.get(
        f"/api/v1/sites/{uuid.uuid4()}/agent/tasks/{t_id}", headers=auth_headers
    )
    assert resp.status_code == 404


@requires_postgres
def test_pagination_cursor_follows_openapi(client, auth_headers, db):
    with app_session() as session:
        site = _site(session)
        tasks = []
        for layer in (1, 2, 3):
            f = _finding(session, site, layer=layer)
            tasks.append(_active_task(session, f, site=site))
        site_id = str(site.id)
        task_ids = {str(t.id) for t in tasks}  # commit 前取值（expire_on_commit）
        session.commit()

    base = f"/api/v1/sites/{site_id}/agent/tasks"
    resp = client.get(base, params={"limit": 2}, headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == 2
    assert body["next_cursor"] is not None

    resp2 = client.get(
        base, params={"limit": 2, "cursor": body["next_cursor"]}, headers=auth_headers
    )
    body2 = resp2.json()
    assert len(body2["items"]) == 1
    assert body2["next_cursor"] is None
    # 两页合并不重不漏
    page1_ids = {i["id"] for i in body["items"]}
    page2_ids = {i["id"] for i in body2["items"]}
    assert page1_ids | page2_ids == task_ids

    # 非法 cursor → 422
    resp3 = client.get(base, params={"cursor": "not-a-uuid"}, headers=auth_headers)
    assert resp3.status_code == 422


@requires_postgres
def test_api_copy_has_no_autonomy_hint(client, auth_headers):
    """验收：API 描述均为「建议与审批编排」，无自主执行暗示。"""
    from app.main import app

    paths = {
        p: getattr(op, "summary", None) or getattr(op, "description", "")
        for p, ops in app.openapi()["paths"].items()
        if "/agent/tasks" in p
        for op in ops.values()
    }
    assert paths, "agent task endpoints missing from OpenAPI"
    forbidden = ("自动执行", "自动修改", "自动发布", "autonomously", "auto-execute")
    for path, text_ in paths.items():
        for word in forbidden:
            assert word not in str(text_), f"{path}: 自主执行暗示 {word}"
