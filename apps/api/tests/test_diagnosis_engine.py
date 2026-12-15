"""Task 5: diagnosis rule engine framework — A6, supersede, gates, causal_layer, evidence refs."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import Any, Sequence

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
        name="Engine Site",
        domain=f"engine-{uuid.uuid4().hex[:8]}.com",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["www.example.com"],
    )
    db.add(site)
    db.flush()
    return site


def _published_config(db: Session, site, *, version: int = 1, config_json=None):
    from app.models import DiagnosisRuleConfigVersion

    row = DiagnosisRuleConfigVersion(
        id=uuid.uuid4(),
        site_id=site.id,
        version=version,
        config_json=config_json
        or {
            "rules": {
                "FAKE-OK-001": {"enabled": True},
                "FAKE-BOOM-001": {"enabled": True},
                "FAKE-SAMPLE-001": {"enabled": True},
                "FAKE-GATE-001": {"enabled": True},
                "FAKE-EVID-001": {"enabled": True},
            },
            "windows": {"primary_days": 28},
        },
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


def _minimal_snapshot(*, site_id: uuid.UUID, pages: list[dict[str, Any]] | None = None):
    pages = pages if pages is not None else [
        {
            "url": "https://www.example.com/a",
            "url_identity_id": str(uuid.uuid4()),
            "status": "fetched",
            "error": None,
            "http_status": 200,
            "word_count": None,
            "h2_count": None,
            "fetched_at": "2026-12-01T00:00:00+00:00",
        },
        {
            "url": "https://www.example.com/b",
            "url_identity_id": str(uuid.uuid4()),
            "status": "fetched",
            "error": None,
            "http_status": 200,
            "word_count": None,
            "h2_count": None,
            "fetched_at": "2026-12-01T00:00:00+00:00",
        },
    ]
    return {
        "site_id": str(site_id),
        "page_value_snapshot_id": None,
        "input_manifest": {"site_id": str(site_id)},
        "input_fingerprint": "fp-engine-test",
        "availability": {
            "lpv": {"available": True, "reason": None},
            "gsc": {"available": True, "reason": None},
            "crawl": {"available": True, "reason": None},
            "relations": {"available": True, "reason": None},
        },
        "crawl": {
            "available": True,
            "reason": None,
            "job_id": str(uuid.uuid4()),
            "pages": pages,
        },
        "lpv": {
            "available": True,
            "rows": [
                {
                    "url_identity_id": pages[0]["url_identity_id"],
                    "value": 10.0,
                    "rank": 1,
                    "status": "rankable",
                }
            ],
        },
        "ruleset_version": RULESET_VERSION,
        "diagnosis_rule_config_version": 1,
    }


# --- fake rules (test-only; NOT R1/R2/R3) ---


def _fake_rules():
    """Importable after GREEN; for RED this import fails → expected."""
    from app.services.rules_base import DiagnosisRule, RuleSpec, RuleContext
    from app.workers.tasks_diagnosis import FindingSpec
    from app.services.diagnosis_engine import compute_finding_identity_hash

    class FakeOkRule(DiagnosisRule):
        spec = RuleSpec(
            rule_id="FAKE-OK-001",
            causal_layer=1,
            required_sources=("crawl",),
            input_fields=("crawl.pages.status",),
            query_semantics="emit one open finding for first crawl page",
            time_window="latest_crawl",
            threshold={},
            threshold_config=("enabled",),
            minimum_sample=1,
            data_quality_gate="crawl",
            severity="medium",
            evidence_schema={"refs": ["crawl.pages"], "page_url": "str"},
            finding_identity="site + FAKE-OK-001 + page",
            suggestion_template="页面 {url} 可能存在风险信号：请人工确认。",
            limitations="测试假规则，无法判断真实业务原因。",
        )

        def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
            pages = list((ctx.snapshot.get("crawl") or {}).get("pages") or [])
            if len(pages) < self.spec.minimum_sample:
                return []
            page = pages[0]
            subject = page["url_identity_id"] or page["url"]
            return [
                FindingSpec(
                    finding_identity_hash=compute_finding_identity_hash(
                        site_id=ctx.run.site_id,
                        rule_id=self.spec.rule_id,
                        subject=str(subject),
                        scope="page",
                    ),
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity="medium",
                    title="风险信号：测试页可达性",
                    detail="可能存在的问题：测试假规则命中。",
                    evidence={
                        "refs": ["crawl.pages"],
                        "page_url": page["url"],
                        "status": page["status"],
                    },
                    status="open",
                )
            ]

    class FakeBoomRule(DiagnosisRule):
        spec = RuleSpec(
            rule_id="FAKE-BOOM-001",
            causal_layer=2,
            required_sources=("crawl",),
            input_fields=("crawl.pages",),
            query_semantics="always raise",
            time_window="n/a",
            threshold={},
            threshold_config=("enabled",),
            minimum_sample=1,
            data_quality_gate=None,
            severity="low",
            evidence_schema={},
            finding_identity="site + FAKE-BOOM-001",
            suggestion_template="n/a",
            limitations="故意抛错以验证 A6。",
        )

        def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
            raise RuntimeError("boom: intentional fake rule failure")

    class FakeSampleRule(DiagnosisRule):
        spec = RuleSpec(
            rule_id="FAKE-SAMPLE-001",
            causal_layer=3,
            required_sources=("crawl",),
            input_fields=("crawl.pages",),
            query_semantics="require many crawl pages",
            time_window="latest_crawl",
            threshold={},
            threshold_config=("enabled",),
            minimum_sample=5,
            data_quality_gate="crawl",
            severity="medium",
            evidence_schema={"refs": ["crawl.pages"], "sample_size": "int"},
            finding_identity="site + FAKE-SAMPLE-001 + scope",
            suggestion_template="样本量不足，暂不输出风险结论。",
            limitations="样本不足时不得当作误报 open。",
        )

        def candidate_count(self, ctx: RuleContext) -> int:
            return len(list((ctx.snapshot.get("crawl") or {}).get("pages") or []))

        def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
            pages = list((ctx.snapshot.get("crawl") or {}).get("pages") or [])
            # Framework should short-circuit before this when sample < minimum.
            assert len(pages) >= self.spec.minimum_sample
            return [
                FindingSpec(
                    finding_identity_hash=compute_finding_identity_hash(
                        site_id=ctx.run.site_id,
                        rule_id=self.spec.rule_id,
                        subject="all",
                        scope="site",
                    ),
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity="medium",
                    title="风险信号：样本充足",
                    detail="假规则在样本充足时不应在本测试触发。",
                    evidence={"refs": ["crawl.pages"], "sample_size": len(pages)},
                    status="open",
                )
            ]

    class FakeGateRule(DiagnosisRule):
        spec = RuleSpec(
            rule_id="FAKE-GATE-001",
            causal_layer=1,
            required_sources=("gsc",),
            input_fields=("availability.gsc",),
            query_semantics="blocked when gsc unavailable",
            time_window="28d",
            threshold={},
            threshold_config=("enabled",),
            minimum_sample=1,
            data_quality_gate="gsc",
            severity="medium",
            evidence_schema={"refs": ["availability.gsc"]},
            finding_identity="site + FAKE-GATE-001 + gate",
            suggestion_template="数据门禁未通过。",
            limitations="门禁失败不得输出 open 误报。",
        )

        def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
            # Only reached when data_quality_gate already passed.
            return []

    class FakeEvidenceRule(DiagnosisRule):
        spec = RuleSpec(
            rule_id="FAKE-EVID-001",
            causal_layer=4,
            required_sources=("lpv", "crawl"),
            input_fields=("lpv.rows", "crawl.pages"),
            query_semantics="emit finding with snapshot-locatable refs",
            time_window="latest",
            threshold={},
            threshold_config=("enabled",),
            minimum_sample=1,
            data_quality_gate=None,
            severity="low",
            evidence_schema={
                "refs": ["lpv.rows", "crawl.pages"],
                "url_identity_id": "str",
            },
            finding_identity="site + FAKE-EVID-001 + page",
            suggestion_template="请核对证据引用。",
            limitations="仅验证证据可从冻结快照复算。",
        )

        def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
            rows = list((ctx.snapshot.get("lpv") or {}).get("rows") or [])
            assert rows
            uid = rows[0]["url_identity_id"]
            return [
                FindingSpec(
                    finding_identity_hash=compute_finding_identity_hash(
                        site_id=ctx.run.site_id,
                        rule_id=self.spec.rule_id,
                        subject=str(uid),
                        scope="page",
                    ),
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity="low",
                    title="风险信号：证据引用测试",
                    detail="可能存在的问题：仅用于结构断言。",
                    evidence={
                        "refs": ["lpv.rows", "crawl.pages"],
                        "url_identity_id": uid,
                    },
                    status="open",
                )
            ]

    return [
        FakeOkRule(),
        FakeBoomRule(),
        FakeSampleRule(),
        FakeGateRule(),
        FakeEvidenceRule(),
    ]


# --- A6 ---


@requires_postgres
def test_a6_rule_exception_does_not_fail_whole_run(db: Session):
    """A6: 规则抛异常 → 该规则缺失 + last_error；整 run 仍 complete。"""
    from app.models import DiagnosisFinding
    from app.services.diagnosis_engine import DiagnosisEngine
    from app.workers.tasks_diagnosis import (
        claim_diagnosis_lease,
        run_diagnosis_job,
    )

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    snapshot = _minimal_snapshot(site_id=site.id)

    engine = DiagnosisEngine(rules=_fake_rules(), config_json=config.config_json)
    t0 = datetime(2026, 12, 9, 14, 0, 0, tzinfo=timezone.utc)
    claimed = claim_diagnosis_lease(db, run_id=run.id, owner="w1", now=t0)
    assert claimed is not None

    result = run_diagnosis_job(
        db,
        run_id=run.id,
        owner="w1",
        lease_token=claimed.lease_token,
        rule_engine=engine,
        evidence_snapshot=snapshot,
        now=t0,
    )
    assert result["status"] == "complete"
    db.refresh(run)
    assert run.status == "complete"
    assert run.last_error is not None
    assert "FAKE-BOOM-001" in run.last_error

    findings = list(
        db.scalars(select(DiagnosisFinding).where(DiagnosisFinding.run_id == run.id))
    )
    rule_ids = {f.rule_id for f in findings}
    assert "FAKE-BOOM-001" not in rule_ids
    assert "FAKE-OK-001" in rule_ids


# --- supersede ---


@requires_postgres
def test_rerun_supersedes_old_open_findings_by_identity(db: Session):
    """重跑：同 finding_identity 的旧 open → superseded，并由新 run 承接。"""
    from app.models import DiagnosisFinding
    from app.services.diagnosis_engine import (
        DiagnosisEngine,
        persist_engine_findings,
    )
    from app.workers.tasks_diagnosis import FindingSpec

    site = _site(db)
    config = _published_config(db, site)
    run1 = _queued_run(db, site, config)
    run1.status = "complete"
    db.flush()

    engine = DiagnosisEngine(
        rules=[r for r in _fake_rules() if r.spec.rule_id == "FAKE-OK-001"],
        config_json=config.config_json,
    )
    snap = _minimal_snapshot(site_id=site.id)
    findings1 = list(engine.evaluate(run=run1, snapshot=snap))
    assert findings1
    persist_engine_findings(db, run=run1, findings=findings1)
    db.flush()

    old = db.scalar(
        select(DiagnosisFinding).where(DiagnosisFinding.run_id == run1.id)
    )
    assert old is not None
    assert old.status == "open"
    identity = old.finding_identity_hash

    run2 = _queued_run(db, site, config)
    run2.status = "complete"
    db.flush()
    findings2 = list(engine.evaluate(run=run2, snapshot=snap))
    persist_engine_findings(db, run=run2, findings=findings2)
    db.flush()

    db.refresh(old)
    assert old.status == "superseded"
    assert old.superseded_by_run_id == run2.id

    new = db.scalar(
        select(DiagnosisFinding).where(
            DiagnosisFinding.run_id == run2.id,
            DiagnosisFinding.finding_identity_hash == identity,
        )
    )
    assert new is not None
    assert new.status == "open"


# --- gates ---


@requires_postgres
def test_minimum_sample_yields_insufficient_data_not_false_positive(db: Session):
    """candidate < minimum_sample → insufficient_data（非 open 误报）。"""
    from app.services.diagnosis_engine import DiagnosisEngine

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    # only 2 pages; FakeSampleRule.minimum_sample = 5
    snap = _minimal_snapshot(site_id=site.id)

    engine = DiagnosisEngine(
        rules=[r for r in _fake_rules() if r.spec.rule_id == "FAKE-SAMPLE-001"],
        config_json=config.config_json,
    )
    findings = list(engine.evaluate(run=run, snapshot=snap))
    assert findings, "expected insufficient_data finding"
    assert all(f.status == "insufficient_data" for f in findings)
    assert all(f.rule_id == "FAKE-SAMPLE-001" for f in findings)
    assert all(f.status != "open" for f in findings)


@requires_postgres
def test_data_quality_gate_yields_blocked_not_false_positive(db: Session):
    """data_quality_gate 失败 → blocked（非 open 误报）。"""
    from app.services.diagnosis_engine import DiagnosisEngine

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    snap = _minimal_snapshot(site_id=site.id)
    snap["availability"]["gsc"] = {"available": False, "reason": "gsc_coverage"}

    engine = DiagnosisEngine(
        rules=[r for r in _fake_rules() if r.spec.rule_id == "FAKE-GATE-001"],
        config_json=config.config_json,
    )
    findings = list(engine.evaluate(run=run, snapshot=snap))
    assert findings
    assert all(f.status == "blocked" for f in findings)
    assert all(f.blocked_reason == "gsc_coverage" for f in findings)
    assert all(f.status != "open" for f in findings)


# --- causal_layer ---


@requires_postgres
def test_causal_layer_required_and_valid(db: Session):
    """findings.causal_layer 必填且 ∈ [1,6]；非法层拒绝。"""
    from app.services.rules_base import DiagnosisRule, RuleSpec, RuleContext, RuleSpecError
    from app.services.diagnosis_engine import DiagnosisEngine
    from app.workers.tasks_diagnosis import FindingSpec

    with pytest.raises(RuleSpecError):
        RuleSpec(
            rule_id="FAKE-BAD-LAYER",
            causal_layer=7,
            required_sources=(),
            input_fields=(),
            query_semantics="bad",
            time_window="n/a",
            threshold={},
            threshold_config=(),
            minimum_sample=1,
            data_quality_gate=None,
            severity="low",
            evidence_schema={},
            finding_identity="x",
            suggestion_template="x",
            limitations="x",
        )

    class BadLayerAtRuntime(DiagnosisRule):
        spec = RuleSpec(
            rule_id="FAKE-BAD-RUNTIME",
            causal_layer=2,
            required_sources=(),
            input_fields=(),
            query_semantics="emits illegal layer",
            time_window="n/a",
            threshold={},
            threshold_config=("enabled",),
            minimum_sample=1,
            data_quality_gate=None,
            severity="low",
            evidence_schema={},
            finding_identity="x",
            suggestion_template="x",
            limitations="x",
        )

        def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
            return [
                FindingSpec(
                    finding_identity_hash="abc",
                    rule_id=self.spec.rule_id,
                    causal_layer=0,
                    severity="low",
                    title="bad",
                    detail="bad",
                    evidence={},
                    status="open",
                )
            ]

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    engine = DiagnosisEngine(rules=[BadLayerAtRuntime()], config_json=config.config_json)
    with pytest.raises(ValueError, match="causal_layer"):
        list(engine.evaluate(run=run, snapshot=_minimal_snapshot(site_id=site.id)))


# --- evidence refs ---


@requires_postgres
def test_evidence_refs_recomputable_from_frozen_snapshot(db: Session):
    """finding.evidence.refs 必须能在冻结快照中定位（结构可复算）。"""
    from app.services.diagnosis_engine import (
        DiagnosisEngine,
        evidence_refs_resolvable,
        persist_engine_findings,
    )

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    snap = _minimal_snapshot(site_id=site.id)

    engine = DiagnosisEngine(
        rules=[r for r in _fake_rules() if r.spec.rule_id == "FAKE-EVID-001"],
        config_json=config.config_json,
    )
    findings = list(engine.evaluate(run=run, snapshot=snap))
    assert findings
    for f in findings:
        assert evidence_refs_resolvable(snapshot=snap, evidence=f.evidence)
        # url_identity_id appears in snapshot LPV rows
        uid = f.evidence["url_identity_id"]
        lpv_ids = {
            r["url_identity_id"] for r in (snap.get("lpv") or {}).get("rows") or []
        }
        assert uid in lpv_ids

    persist_engine_findings(db, run=run, findings=findings)
    db.flush()


@requires_postgres
def test_b4_unresolvable_evidence_refs_reject_write(db: Session):
    """B4: 证据无法在快照定位 → findings 写入失败。"""
    from app.services.diagnosis_engine import (
        EvidenceRefError,
        persist_engine_findings,
    )
    from app.workers.tasks_diagnosis import FindingSpec

    site = _site(db)
    config = _published_config(db, site)
    run = _queued_run(db, site, config)
    snap = _minimal_snapshot(site_id=site.id)
    run.evidence_snapshot_json = snap
    db.flush()

    bad = FindingSpec(
        finding_identity_hash="deadbeef",
        rule_id="FAKE-EVID-001",
        causal_layer=4,
        severity="low",
        title="bad refs",
        detail="bad",
        evidence={"refs": ["does.not.exist"], "url_identity_id": "missing"},
        status="open",
    )
    with pytest.raises(EvidenceRefError):
        persist_engine_findings(db, run=run, findings=[bad], snapshot=snap)
