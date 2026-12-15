"""Task 4: diagnosis ARQ job — lease + fencing + idempotency (matrix A1–A5)."""

from __future__ import annotations

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

ENCRYPT_KEY = "b" * 64
RULESET_VERSION = "ruleset-1.0.0"


@pytest.fixture(scope="module")
def diagnosis_db_engine():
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
def db(diagnosis_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = sessionmaker(bind=diagnosis_db_engine, autoflush=False, autocommit=False)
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

    site = Site(
        id=uuid.uuid4(),
        name="Diag Site",
        domain=f"diag-{uuid.uuid4().hex[:8]}.com",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["www.example.com"],
    )
    db.add(site)
    db.flush()
    return site


def _published_config(db: Session, site, *, version: int = 1):
    from app.models import DiagnosisRuleConfigVersion

    row = DiagnosisRuleConfigVersion(
        id=uuid.uuid4(),
        site_id=site.id,
        version=version,
        config_json={"rules": []},
        config_hash=f"cfg-{version}",
        status="published",
        published_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.flush()
    return row


def _queued_run(db: Session, site, config, **kwargs):
    from app.models import DiagnosisRun

    row = DiagnosisRun(
        id=uuid.uuid4(),
        site_id=site.id,
        status="queued",
        triggered_by="manual",
        config_version_id=config.id,
        ruleset_version=RULESET_VERSION,
        payload_version=1,
        **kwargs,
    )
    db.add(row)
    db.flush()
    return row


# --- A1 ---


@requires_postgres
def test_a1_concurrent_claim_only_one_lease(diagnosis_db_engine):
    """A1: 双 worker 同时领取同一 run → 仅一个获得有效 lease。"""
    from app.config import get_settings
    from app.db import reset_db_state
    from app.workers.tasks_diagnosis import claim_diagnosis_lease

    get_settings.cache_clear()
    reset_db_state()
    factory = sessionmaker(bind=diagnosis_db_engine, autoflush=False, autocommit=False)

    setup = factory()
    site = _site(setup)
    config = _published_config(setup, site)
    run = _queued_run(setup, site, config)
    setup.commit()
    run_id = run.id
    setup.close()

    barrier = threading.Barrier(2)
    results: list[uuid.UUID | None] = []
    lock = threading.Lock()

    def worker(owner: str) -> None:
        session = factory()
        try:
            barrier.wait(timeout=10)
            claimed = claim_diagnosis_lease(session, run_id=run_id, owner=owner)
            session.commit()
            with lock:
                results.append(None if claimed is None else claimed.lease_token)
        except BaseException:
            session.rollback()
            with lock:
                results.append(None)
            raise
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(worker, "w1"), pool.submit(worker, "w2")]
        for f in futs:
            f.result(timeout=30)

    tokens = [t for t in results if t is not None]
    assert len(tokens) == 1, f"expected exactly one lease winner, got {results!r}"

    verify = factory()
    from app.models import DiagnosisRun

    row = verify.get(DiagnosisRun, run_id)
    assert row is not None
    assert row.status == "running"
    assert row.lease_token == tokens[0]
    assert row.lease_owner in {"w1", "w2"}
    verify.close()


# --- A2 ---


@requires_postgres
def test_a2_expired_lease_reclaim_increments_attempt(db: Session):
    """A2: 租约过期后可重领；attempt_count+1 ≤ max_attempts。"""
    from app.workers.tasks_diagnosis import claim_diagnosis_lease

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config, max_attempts=3)
    t0 = datetime(2026, 12, 9, 10, 0, 0, tzinfo=timezone.utc)

    first = claim_diagnosis_lease(
        db, run_id=run.id, owner="w1", now=t0, lease_seconds=60
    )
    assert first is not None
    assert first.attempt_count == 0
    old_token = first.lease_token

    expired = t0 + timedelta(seconds=61)
    second = claim_diagnosis_lease(
        db, run_id=run.id, owner="w2", now=expired, lease_seconds=60
    )
    assert second is not None
    assert second.lease_owner == "w2"
    assert second.lease_token != old_token
    assert second.attempt_count == 1
    assert second.attempt_count <= second.max_attempts


# --- A3 ---


@requires_postgres
def test_a3_stale_token_write_is_fenced(db: Session):
    """A3: 租约过期后旧 worker 恢复写入 → 旧 lease_token 被 fencing 拒绝。"""
    from app.models import DiagnosisFinding
    from app.workers.tasks_diagnosis import (
        FindingSpec,
        claim_diagnosis_lease,
        finalize_diagnosis_run,
        persist_findings_fenced,
    )

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    t0 = datetime(2026, 12, 9, 11, 0, 0, tzinfo=timezone.utc)

    first = claim_diagnosis_lease(
        db, run_id=run.id, owner="old", now=t0, lease_seconds=30
    )
    assert first is not None
    stale_token = first.lease_token

    reclaimed = claim_diagnosis_lease(
        db,
        run_id=run.id,
        owner="new",
        now=t0 + timedelta(seconds=31),
        lease_seconds=30,
    )
    assert reclaimed is not None
    assert reclaimed.lease_token != stale_token

    spec = FindingSpec(
        finding_identity_hash="identity-a3",
        rule_id="GATE-TEST",
        causal_layer=1,
        severity="low",
        title="fenced",
        detail="should not persist",
        evidence={"k": 1},
        status="blocked",
        blocked_reason="lpv_stale",
    )
    write = persist_findings_fenced(
        db, run_id=run.id, lease_token=stale_token, findings=[spec]
    )
    assert write == "fenced"
    assert db.scalars(select(DiagnosisFinding)).all() == []

    fin = finalize_diagnosis_run(
        db,
        run_id=run.id,
        lease_token=stale_token,
        status="complete",
        now=t0 + timedelta(seconds=40),
    )
    assert fin == "fenced"
    db.refresh(run)
    assert run.status == "running"
    assert run.lease_owner == "new"


@requires_postgres
def test_findings_mid_write_lease_steal_rolls_back(db: Session, monkeypatch):
    """Findings flush 后丢租约 → savepoint rollback；不得留下 stale-token findings。"""
    from app.models import DiagnosisFinding
    from app.workers.tasks_diagnosis import (
        FindingSpec,
        claim_diagnosis_lease,
        persist_findings_fenced,
    )

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    t0 = datetime(2026, 12, 9, 11, 30, 0, tzinfo=timezone.utc)
    claimed = claim_diagnosis_lease(
        db, run_id=run.id, owner="w1", now=t0, lease_seconds=60
    )
    assert claimed is not None
    token = claimed.lease_token

    real_flush = db.flush
    stolen = {"done": False}

    def flush_then_steal(*args, **kwargs):
        real_flush(*args, **kwargs)
        if stolen["done"]:
            return
        stolen["done"] = True
        db.execute(
            text(
                "UPDATE diagnosis_runs"
                " SET lease_token = :t, lease_owner = 'thief'"
                " WHERE id = :id"
            ),
            {"t": uuid.uuid4(), "id": run.id},
        )
        real_flush()

    monkeypatch.setattr(db, "flush", flush_then_steal)

    spec = FindingSpec(
        finding_identity_hash="mid-write-1",
        rule_id="GATE-TEST",
        causal_layer=1,
        severity="low",
        title="should-roll-back",
        detail="d",
        evidence={"k": 1},
        status="open",
    )
    result = persist_findings_fenced(
        db, run_id=run.id, lease_token=token, findings=[spec]
    )
    assert result == "fenced"
    assert list(db.scalars(select(DiagnosisFinding)).all()) == []


# --- max_attempts / sweeper / backoff ---


@requires_postgres
def test_sweep_exhausted_attempts_marks_failed_not_stuck_running(db: Session):
    """max_attempts 耗尽后 sweeper 必须 failed，不得永久 running。"""
    from app.workers.tasks_diagnosis import (
        claim_diagnosis_lease,
        sweep_diagnosis_leases,
    )

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config, max_attempts=2)
    t0 = datetime(2026, 12, 9, 15, 0, 0, tzinfo=timezone.utc)
    claimed = claim_diagnosis_lease(
        db, run_id=run.id, owner="w1", now=t0, lease_seconds=30
    )
    assert claimed is not None
    # Simulate attempts already at max while lease expired.
    run.attempt_count = 2
    run.lease_until = t0 + timedelta(seconds=30)
    db.flush()

    stats = sweep_diagnosis_leases(db, now=t0 + timedelta(seconds=90))
    assert stats["failed"] >= 1
    db.refresh(run)
    assert run.status == "failed"
    assert run.last_error == "max_attempts_exceeded"
    assert run.lease_token is None
    assert run.completed_at is not None


@requires_postgres
def test_sweep_recoverable_writes_next_attempt_at_backoff(db: Session):
    """可恢复过期租约 → queued + next_attempt_at 指数退避（对齐 value worker）。"""
    from app.workers.tasks_diagnosis import (
        backoff_seconds,
        claim_diagnosis_lease,
        sweep_diagnosis_leases,
    )

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config, max_attempts=3)
    t0 = datetime(2026, 12, 9, 16, 0, 0, tzinfo=timezone.utc)
    claimed = claim_diagnosis_lease(
        db, run_id=run.id, owner="w1", now=t0, lease_seconds=30
    )
    assert claimed is not None
    assert claimed.attempt_count == 0

    sweep_at = t0 + timedelta(seconds=90)
    stats = sweep_diagnosis_leases(db, now=sweep_at)
    assert stats["requeued"] >= 1
    db.refresh(run)
    assert run.status == "queued"
    assert run.attempt_count == 1
    assert run.lease_token is None
    assert run.lease_owner is None
    assert run.next_attempt_at == sweep_at + timedelta(
        seconds=backoff_seconds(1)
    )
    # Claim must respect backoff window.
    assert (
        claim_diagnosis_lease(
            db, run_id=run.id, owner="w2", now=sweep_at, lease_seconds=30
        )
        is None
    )
    ready = claim_diagnosis_lease(
        db,
        run_id=run.id,
        owner="w2",
        now=run.next_attempt_at,
        lease_seconds=30,
    )
    assert ready is not None


# --- A4 ---


@requires_postgres
def test_a4_duplicate_site_run_raises_diagnosis_running(db: Session):
    """A4: 同站未终态 run → 409 diagnosis_running。"""
    from app.workers.tasks_diagnosis import (
        DiagnosisRunningError,
        create_diagnosis_run,
    )

    site = _site(db)
    config = _published_config(db, site)
    _queued_run(db, site, config)

    with pytest.raises(DiagnosisRunningError) as exc:
        create_diagnosis_run(
            db,
            site_id=site.id,
            config_version_id=config.id,
            ruleset_version=RULESET_VERSION,
        )
    assert exc.value.code == "diagnosis_running"


@requires_postgres
def test_a4_claim_is_idempotent_while_lease_held(db: Session):
    """A4: 有效租约期间再次领取 → 失败（队列领取幂等，不重领）。"""
    from app.workers.tasks_diagnosis import claim_diagnosis_lease

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    t0 = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)

    first = claim_diagnosis_lease(
        db, run_id=run.id, owner="w1", now=t0, lease_seconds=120
    )
    assert first is not None
    second = claim_diagnosis_lease(
        db, run_id=run.id, owner="w2", now=t0 + timedelta(seconds=5), lease_seconds=120
    )
    assert second is None
    db.refresh(run)
    assert run.lease_owner == "w1"


# --- A5 ---


@requires_postgres
def test_a5_enqueue_failure_marks_run_failed(db: Session):
    """A5: PG 提交成功但 Redis 入队失败 → run failed(enqueue_failed)；无永久 queued 僵尸。"""
    from app.models import DiagnosisRun
    from app.workers.tasks_diagnosis import create_and_queue_diagnosis_run

    site = _site(db)
    config = _published_config(db, site)

    def boom(_run_id: str) -> str:
        raise RuntimeError("redis down")

    with pytest.raises(RuntimeError, match="redis down"):
        create_and_queue_diagnosis_run(
            db,
            site_id=site.id,
            config_version_id=config.id,
            ruleset_version=RULESET_VERSION,
            enqueue=boom,
        )

    rows = list(db.scalars(select(DiagnosisRun).where(DiagnosisRun.site_id == site.id)))
    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert rows[0].last_error == "enqueue_failed"
    assert rows[0].completed_at is not None


# --- Acceptance: data gate / LPV stale ---


class _InjectedEngine:
    def __init__(self, findings: list[Any]) -> None:
        self._findings = findings

    def evaluate(self, *, run, snapshot):  # noqa: ANN001
        return list(self._findings)


@requires_postgres
def test_acceptance_data_gate_completes_with_blocked_or_insufficient(db: Session):
    """验收：数据门禁不满足 → complete + blocked/insufficient_data（非 failed）。"""
    from app.models import DiagnosisFinding
    from app.workers.tasks_diagnosis import (
        FindingSpec,
        claim_diagnosis_lease,
        run_diagnosis_job,
    )

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    t0 = datetime(2026, 12, 9, 13, 0, 0, tzinfo=timezone.utc)
    claimed = claim_diagnosis_lease(db, run_id=run.id, owner="w1", now=t0)
    assert claimed is not None

    engine = _InjectedEngine(
        [
            FindingSpec(
                finding_identity_hash="gate-insufficient",
                rule_id="GATE-DATA",
                causal_layer=1,
                severity="medium",
                title="insufficient",
                detail="no samples",
                evidence={"source": "gsc"},
                status="insufficient_data",
            ),
            FindingSpec(
                finding_identity_hash="gate-blocked",
                rule_id="GATE-DATA",
                causal_layer=2,
                severity="medium",
                title="blocked",
                detail="stale",
                evidence={"source": "lpv"},
                status="blocked",
                blocked_reason="lpv_stale",
            ),
        ]
    )

    result = run_diagnosis_job(
        db,
        run_id=run.id,
        owner="w1",
        lease_token=claimed.lease_token,
        rule_engine=engine,
        evidence_snapshot={
            "availability": {"lpv": {"available": False, "reason": "lpv_stale"}},
            "input_fingerprint": "fp-gate",
            "page_value_snapshot_id": None,
        },
        now=t0,
    )
    assert result["status"] == "complete"
    db.refresh(run)
    assert run.status == "complete"
    assert run.evidence_snapshot_json is not None

    findings = list(
        db.scalars(select(DiagnosisFinding).where(DiagnosisFinding.run_id == run.id))
    )
    assert {f.status for f in findings} == {"blocked", "insufficient_data"}
    assert all(f.status != "failed" for f in findings)


@requires_postgres
def test_acceptance_lpv_stale_uses_stub_gate_not_whole_run_fail(db: Session):
    """LPV head stale → stub 产出 blocked(lpv_stale)；run complete（分级门禁）。"""
    from app.models import DiagnosisFinding, SiteValueHead
    from app.workers.tasks_diagnosis import (
        StubRuleEngine,
        claim_diagnosis_lease,
        run_diagnosis_job,
    )
    from tests.test_evidence_builder import (
        CHANNEL,
        DATA_THROUGH,
        WINDOW_DAYS,
        _seed_site_graph,
    )

    ctx = _seed_site_graph(db)
    site = ctx["site"]
    head = db.get(SiteValueHead, (site.id, CHANNEL, WINDOW_DAYS))
    assert head is not None
    head.is_stale = True
    head.stale_reason = "inputs_changed"
    db.flush()

    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    t0 = datetime(2026, 12, 9, 14, 0, 0, tzinfo=timezone.utc)
    claimed = claim_diagnosis_lease(db, run_id=run.id, owner="w1", now=t0)
    assert claimed is not None

    result = run_diagnosis_job(
        db,
        run_id=run.id,
        owner="w1",
        lease_token=claimed.lease_token,
        rule_engine=StubRuleEngine(),
        data_through_date=DATA_THROUGH,
        now=t0,
    )
    assert result["status"] == "complete"
    db.refresh(run)
    assert run.status == "complete"
    assert run.last_error is None

    findings = list(
        db.scalars(select(DiagnosisFinding).where(DiagnosisFinding.run_id == run.id))
    )
    assert findings, "expected at least one gate finding"
    assert any(
        f.status == "blocked" and f.blocked_reason == "lpv_stale" for f in findings
    )
    assert run.evidence_snapshot_json["availability"]["lpv"]["reason"] == "lpv_stale"
