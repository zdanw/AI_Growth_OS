"""OPENAPI_PHASE2 §1 diagnosis run endpoints: trigger/list/detail + finding actions.

- POST /diagnosis/runs：201 queued；重复触发 409 diagnosis_running；无发布配置 422；
  入队失败 → run failed(enqueue_failed) + 503
- GET /diagnosis/runs：created_at desc + finding_counts；cursor 分页
- GET /diagnosis/runs/{id}：findings + evidence_readonly（不回原始 snapshot_json）；跨站 404
- POST findings/{id}/acknowledge|dismiss：run 非终态 409；跨站 404
"""

from __future__ import annotations

import os
import uuid
from contextlib import contextmanager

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


@contextmanager
def app_session():
    """App DB session that always closes（失败中断也不留持锁连接）。"""
    from app.db import get_session_factory

    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="module")
def diag_api_db_engine():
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
def db(diag_api_db_engine) -> Session:
    from sqlalchemy import orm

    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = orm.sessionmaker(bind=diag_api_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


@pytest.fixture
def client(diag_api_db_engine, monkeypatch):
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


@pytest.fixture
def fake_enqueue(monkeypatch):
    """拦截 ARQ 入队（测试内不真正写 Redis 队列）。"""
    from app.workers import enqueue as enqueue_mod

    calls: list[str] = []

    async def _fake(*, run_id: str) -> str:
        calls.append(run_id)
        return f"diagnosis:{run_id}"

    monkeypatch.setattr(enqueue_mod, "enqueue_diagnosis_job", _fake, raising=True)
    return calls


def _seed_run_with_findings(db: Session, *, status: str = "complete", n_findings: int = 2):
    from app.models import DiagnosisFinding, DiagnosisRun

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    run.status = status
    db.flush()
    for i in range(n_findings):
        db.add(
            DiagnosisFinding(
                finding_identity_hash=f"da-{run.id.hex[:8]}-{i}",
                run_id=run.id,
                site_id=site.id,
                rule_id=f"R1-TECH-{i:03d}",
                causal_layer=1 + i,
                severity="medium",
                title=f"finding {i}",
                detail="d",
                evidence={"k": i},
                status="open",
                rule_config_version_id=config.id,
                ruleset_version=RULESET_VERSION,
            )
        )
    db.flush()
    return site, run


# --- POST /diagnosis/runs ---


@requires_postgres
def test_trigger_run_201_then_409(client, auth_headers, fake_enqueue):
    with app_session() as session:
        site = _site(session)
        _published_config(session, site)
        site_id = str(site.id)
        session.commit()

    resp = client.post(f"/api/v1/sites/{site_id}/diagnosis/runs", headers=auth_headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["site_id"] == site_id
    assert body["status"] == "queued"
    assert fake_enqueue == [body["run_id"]]

    # 同站非终态 run 存在 → 409 diagnosis_running
    resp2 = client.post(f"/api/v1/sites/{site_id}/diagnosis/runs", headers=auth_headers)
    assert resp2.status_code == 409
    assert resp2.json()["error"]["code"] == "diagnosis_running"


@requires_postgres
def test_trigger_run_422_without_published_config(client, auth_headers, fake_enqueue):
    with app_session() as session:
        site = _site(session)
        site_id = str(site.id)
        session.commit()

    resp = client.post(f"/api/v1/sites/{site_id}/diagnosis/runs", headers=auth_headers)
    assert resp.status_code == 422


@requires_postgres
def test_trigger_run_enqueue_failure_marks_failed_and_503(client, auth_headers, monkeypatch):
    from app.workers import enqueue as enqueue_mod

    async def _boom(*, run_id: str) -> str:
        raise RuntimeError("redis down")

    monkeypatch.setattr(enqueue_mod, "enqueue_diagnosis_job", _boom, raising=True)

    with app_session() as session:
        site = _site(session)
        _published_config(session, site)
        site_id = str(site.id)
        site_uuid = site.id  # commit 前取值（expire_on_commit）
        session.commit()

    resp = client.post(f"/api/v1/sites/{site_id}/diagnosis/runs", headers=auth_headers)
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "llm_unavailable"

    with app_session() as session:
        from app.models import DiagnosisRun

        rows = list(
            session.scalars(select(DiagnosisRun).where(DiagnosisRun.site_id == site_uuid)).all()
        )
    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert rows[0].last_error == "enqueue_failed"


# --- GET /diagnosis/runs 列表 ---


@requires_postgres
def test_list_runs_counts_and_order(client, auth_headers):
    with app_session() as session:
        site, run = _seed_run_with_findings(session, n_findings=3)
        site_id, run_id = str(site.id), str(run.id)
        session.commit()

    resp = client.get(f"/api/v1/sites/{site_id}/diagnosis/runs", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["site_id"] == site_id
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert set(item) == {
        "id", "site_id", "status", "created_at", "completed_at",
        "ruleset_version", "config_version", "finding_counts",
    }
    assert item["finding_counts"] == {"open": 3}
    assert item["id"] == run_id


@requires_postgres
def test_list_runs_cross_site_404(client, auth_headers):
    resp = client.get(
        f"/api/v1/sites/{uuid.uuid4()}/diagnosis/runs", headers=auth_headers
    )
    assert resp.status_code == 404


# --- GET /diagnosis/runs/{id} 详情 ---


@requires_postgres
def test_run_detail_includes_findings_and_evidence_readonly(client, auth_headers):
    with app_session() as session:
        site, run = _seed_run_with_findings(session, n_findings=2)
        run.evidence_snapshot_json = {
            "versions": {"ruleset_version": RULESET_VERSION, "config_version": 1},
            "input_fingerprint": "fp-1",
        }
        run.input_fingerprint = "fp-1"
        site_id, run_id = str(site.id), str(run.id)
        session.commit()

    resp = client.get(
        f"/api/v1/sites/{site_id}/diagnosis/runs/{run_id}", headers=auth_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == run_id
    assert body["status"] == "complete"
    assert body["evidence_readonly"]["fingerprint"] == "fp-1"
    assert body["evidence_readonly"]["versions"]["ruleset_version"] == RULESET_VERSION
    # 证据只读视图：不回原始 snapshot_json
    assert "evidence_snapshot_json" not in body
    # findings 按因果链层排序
    assert [f["causal_layer"] for f in body["findings"]] == [1, 2]
    finding = body["findings"][0]
    assert set(finding) == {
        "id", "rule_id", "causal_layer", "severity", "title", "detail",
        "evidence", "status", "blocked_reason", "rule_disabled",
    }


@requires_postgres
def test_run_detail_cross_site_404(client, auth_headers):
    with app_session() as session:
        site, run = _seed_run_with_findings(session)
        other = _site(session)
        site_id, other_id, run_id = str(site.id), str(other.id), str(run.id)
        session.commit()

    resp = client.get(
        f"/api/v1/sites/{other_id}/diagnosis/runs/{run_id}", headers=auth_headers
    )
    assert resp.status_code == 404


# --- finding acknowledge / dismiss ---


@requires_postgres
def test_finding_acknowledge_dismiss_flow(client, auth_headers):
    with app_session() as session:
        site, run = _seed_run_with_findings(session)
        site_id = str(site.id)
        from app.models import DiagnosisFinding

        f_id = str(
            session.scalar(
                select(DiagnosisFinding.id).where(DiagnosisFinding.run_id == run.id)
            )
        )
        session.commit()

    base = f"/api/v1/sites/{site_id}/diagnosis/findings/{f_id}"
    resp = client.post(f"{base}/acknowledge", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"site_id": site_id, "finding_id": f_id, "status": "acknowledged"}

    # acknowledged → dismissed 合法
    resp = client.post(f"{base}/dismiss", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "dismissed"

    # dismissed → acknowledge 非法 409
    resp = client.post(f"{base}/acknowledge", headers=auth_headers)
    assert resp.status_code == 409


@requires_postgres
def test_finding_action_409_when_run_not_terminal(client, auth_headers):
    with app_session() as session:
        site, run = _seed_run_with_findings(session, status="queued")
        site_id = str(site.id)
        from app.models import DiagnosisFinding

        f_id = str(session.scalar(select(DiagnosisFinding.id).where(DiagnosisFinding.run_id == run.id)))
        session.commit()

    resp = client.post(
        f"/api/v1/sites/{site_id}/diagnosis/findings/{f_id}/acknowledge",
        headers=auth_headers,
    )
    assert resp.status_code == 409


@requires_postgres
def test_finding_action_cross_site_404(client, auth_headers):
    with app_session() as session:
        site, run = _seed_run_with_findings(session)
        other = _site(session)
        site_id, other_id = str(site.id), str(other.id)
        from app.models import DiagnosisFinding

        f_id = str(session.scalar(select(DiagnosisFinding.id).where(DiagnosisFinding.run_id == run.id)))
        session.commit()

    resp = client.post(
        f"/api/v1/sites/{other_id}/diagnosis/findings/{f_id}/acknowledge",
        headers=auth_headers,
    )
    assert resp.status_code == 404


# --- OPENAPI §5: 规则配置版本 ---

VALID_CONFIG = {
    "rules": {
        "R2-CTR-001": {
            "enabled": True,
            "thresholds": {"min_impressions": 100, "baseline_coefficient": 0.5},
        },
        "R3-LINK-001": {"enabled": False},
    },
    "brand_terms_extra": ["bebcare", "beb care"],
    "windows": {"primary_days": 28},
}


def _create_config(client, headers, site_id, config_json=VALID_CONFIG):
    return client.post(
        f"/api/v1/sites/{site_id}/diagnosis/rule-configs",
        headers=headers,
        json={"config_json": config_json},
    )


@requires_postgres
def test_rule_config_create_list_publish_flow(client, auth_headers):
    with app_session() as session:
        site = _site(session)
        site_id = str(site.id)
        session.commit()

    resp = _create_config(client, auth_headers, site_id)
    assert resp.status_code == 201, resp.text
    v1 = resp.json()
    assert v1["site_id"] == site_id
    assert v1["version"] == 1
    assert v1["status"] == "draft"
    assert len(v1["config_hash"]) == 64

    # 空配置也合法（全部规则默认启用）
    resp = _create_config(client, auth_headers, site_id, {})
    assert resp.status_code == 201, resp.text
    assert resp.json()["version"] == 2

    resp = client.get(f"/api/v1/sites/{site_id}/diagnosis/rule-configs", headers=auth_headers)
    assert resp.status_code == 200
    listing = resp.json()
    assert listing["site_id"] == site_id
    assert listing["published_version"] is None
    assert [item["version"] for item in listing["items"]] == [2, 1]  # version desc
    assert set(listing["items"][0]) == {
        "id", "site_id", "version", "status", "config_hash", "published_at", "created_at",
    }

    v2_id = listing["items"][0]["id"]
    resp = client.post(
        f"/api/v1/sites/{site_id}/diagnosis/rule-configs/{v2_id}/publish",
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    published = resp.json()
    assert published["status"] == "published"
    assert published["version"] == 2
    assert published["published_at"] is not None

    resp = client.get(f"/api/v1/sites/{site_id}/diagnosis/rule-configs", headers=auth_headers)
    assert resp.json()["published_version"] == 2

    resp = client.get(
        f"/api/v1/sites/{site_id}/diagnosis/rule-configs/{v2_id}", headers=auth_headers
    )
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["config_json"] == {}
    assert detail["status"] == "published"


@requires_postgres
def test_rule_config_publish_supersedes_old_published(client, auth_headers):
    with app_session() as session:
        site = _site(session)
        site_id = str(site.id)
        site_uuid = site.id  # commit 前取值（expire_on_commit）
        session.commit()

    v1_id = _create_config(client, auth_headers, site_id).json()["id"]
    resp = client.post(
        f"/api/v1/sites/{site_id}/diagnosis/rule-configs/{v1_id}/publish",
        headers=auth_headers,
    )
    assert resp.status_code == 200

    v2_id = _create_config(client, auth_headers, site_id).json()["id"]
    resp = client.post(
        f"/api/v1/sites/{site_id}/diagnosis/rule-configs/{v2_id}/publish",
        headers=auth_headers,
    )
    assert resp.status_code == 200

    from app.models import DiagnosisRuleConfigVersion

    with app_session() as session:
        rows = {
            row.version: row.status
            for row in session.scalars(
                select(DiagnosisRuleConfigVersion).where(
                    DiagnosisRuleConfigVersion.site_id == site_uuid
                )
            ).all()
        }
    assert rows == {1: "superseded", 2: "published"}


@requires_postgres
def test_rule_config_publish_422_when_not_draft(client, auth_headers):
    with app_session() as session:
        site = _site(session)
        site_id = str(site.id)
        session.commit()

    v1_id = _create_config(client, auth_headers, site_id).json()["id"]
    client.post(f"/api/v1/sites/{site_id}/diagnosis/rule-configs/{v1_id}/publish", headers=auth_headers)

    # 已发布 → 再发布 422
    resp = client.post(
        f"/api/v1/sites/{site_id}/diagnosis/rule-configs/{v1_id}/publish",
        headers=auth_headers,
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_state_transition"

    # 草稿 v2 → 发布 → 旧 published 变 superseded → 再发布（superseded）422
    v2_id = _create_config(client, auth_headers, site_id).json()["id"]
    client.post(f"/api/v1/sites/{site_id}/diagnosis/rule-configs/{v2_id}/publish", headers=auth_headers)
    resp = client.post(
        f"/api/v1/sites/{site_id}/diagnosis/rule-configs/{v1_id}/publish",
        headers=auth_headers,
    )
    assert resp.status_code == 422


@requires_postgres
def test_rule_config_create_422_invalid_schema(client, auth_headers):
    with app_session() as session:
        site = _site(session)
        site_id = str(site.id)
        site_uuid = site.id  # commit 前取值（expire_on_commit）
        session.commit()

    # 未知顶层键
    resp = _create_config(client, auth_headers, site_id, {"foo": 1})
    assert resp.status_code == 422

    # 未知 rule_id
    resp = _create_config(client, auth_headers, site_id, {"rules": {"R9-NOPE-001": {}}})
    assert resp.status_code == 422

    # thresholds 非标量
    resp = _create_config(
        client, auth_headers, site_id,
        {"rules": {"R2-CTR-001": {"thresholds": {"min_impressions": ["bad"]}}}},
    )
    assert resp.status_code == 422

    # enabled 非布尔
    resp = _create_config(
        client, auth_headers, site_id, {"rules": {"R3-LINK-001": {"enabled": "yes"}}}
    )
    assert resp.status_code == 422

    # brand_terms_extra 非字符串列表
    resp = _create_config(client, auth_headers, site_id, {"brand_terms_extra": [1, 2]})
    assert resp.status_code == 422

    with app_session() as session:
        from app.models import DiagnosisRuleConfigVersion

        n = len(
            list(
                session.scalars(
                    select(DiagnosisRuleConfigVersion).where(
                        DiagnosisRuleConfigVersion.site_id == site_uuid
                    )
                ).all()
            )
        )
    assert n == 0  # 校验失败不落库


@requires_postgres
def test_rule_config_cross_site_404(client, auth_headers):
    with app_session() as session:
        site = _site(session)
        other = _site(session)
        site_id, other_id = str(site.id), str(other.id)
        session.commit()

    config_id = _create_config(client, auth_headers, site_id).json()["id"]

    resp = client.get(
        f"/api/v1/sites/{other_id}/diagnosis/rule-configs/{config_id}", headers=auth_headers
    )
    assert resp.status_code == 404

    resp = client.post(
        f"/api/v1/sites/{other_id}/diagnosis/rule-configs/{config_id}/publish",
        headers=auth_headers,
    )
    assert resp.status_code == 404

    resp = client.get(
        f"/api/v1/sites/{uuid.uuid4()}/diagnosis/rule-configs", headers=auth_headers
    )
    assert resp.status_code == 404
