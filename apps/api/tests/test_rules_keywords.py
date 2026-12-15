"""Task 7: R2 keyword cannibalization / CTR / opportunity rules."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.services.diagnosis_engine import (
    DiagnosisEngine,
    compute_finding_identity_hash,
    evidence_refs_resolvable,
)
from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

RULE_CANNIB = "R2-CANNIB-001"
RULE_CTR = "R2-CTR-001"
RULE_OPPORT = "R2-OPPORT-001"

ENCRYPT_KEY = "b" * 64
RULESET_VERSION = "ruleset-1.0.0"


def _run(site_id: uuid.UUID | None = None) -> Any:
    return SimpleNamespace(site_id=site_id or uuid.uuid4())


def _uid() -> str:
    return str(uuid.uuid4())


def _qp(
    *,
    query: str,
    uid: str,
    clicks: int,
    impressions: int,
    avg_position: float | str | None,
) -> dict[str, Any]:
    return {
        "query": query,
        "url_identity_id": uid,
        "clicks": clicks,
        "impressions": impressions,
        "avg_position": str(avg_position) if avg_position is not None else None,
        "days_present": 7,
    }


def _base_snapshot(
    *,
    site_id: uuid.UUID,
    query_page_aggregates: list[dict[str, Any]] | None = None,
    baseline_query_page: list[dict[str, Any]] | None = None,
    brand_name: str | None = "bebcare",
    brand_terms: list[str] | None = None,
    money_pages: list[dict[str, Any]] | None = None,
    lpv_rows: list[dict[str, Any]] | None = None,
    availability: dict[str, Any] | None = None,
    window: dict[str, Any] | None = None,
    baseline_window: dict[str, Any] | None = None,
) -> dict[str, Any]:
    qp = query_page_aggregates if query_page_aggregates is not None else []
    base_qp = baseline_query_page if baseline_query_page is not None else []
    terms = brand_terms if brand_terms is not None else ([brand_name] if brand_name else [])
    avail = {
        "lpv": {"available": True, "reason": None},
        "gsc": {"available": True, "reason": None},
        "baseline": {"available": True, "reason": None},
        "crawl": {"available": True, "reason": None},
        "relations": {"available": True, "reason": None},
    }
    if availability:
        avail.update(availability)
    win = window or {"start": "2026-10-24", "end": "2026-11-20", "days": 28}
    bwin = baseline_window or {"start": "2026-08-01", "end": "2026-10-23", "days": 84}
    return {
        "site_id": str(site_id),
        "diagnosis_rule_config_version": 1,
        "ruleset_version": RULESET_VERSION,
        "availability": avail,
        "brand": {"brand_name": brand_name, "brand_terms": terms},
        "money_pages": money_pages if money_pages is not None else [],
        "lpv": {"available": True, "rows": lpv_rows if lpv_rows is not None else []},
        "gsc": {
            "page_aggregates": [],
            "query_aggregates": [],
            "query_page_aggregates": qp,
            "window": win,
            "baseline": {
                "page_aggregates": [],
                "query_aggregates": [],
                "query_page_aggregates": base_qp,
                "window": bwin,
            },
        },
        "coverage": {
            "gsc_query_page": {
                "dataset": "gsc_query_page",
                "missing_dates": [],
                "days": [{"date": "2026-11-20", "status": "complete"}],
                "max_generation": 1,
            },
            "baseline": {
                "gsc_query_page": {
                    "dataset": "gsc_query_page",
                    "missing_dates": [],
                    "days": [{"date": "2026-10-23", "status": "complete"}],
                    "max_generation": 1,
                }
            },
        },
    }


def _engine(config: dict[str, Any] | None = None) -> DiagnosisEngine:
    from app.services.rules_keywords import r2_rules

    return DiagnosisEngine(rules=r2_rules(), config_json=config or {})


def _findings_for(rule_id: str, findings) -> list:
    return [f for f in findings if f.rule_id == rule_id]


def _open_for(rule_id: str, findings) -> list:
    return [f for f in _findings_for(rule_id, findings) if f.status == "open"]


# --- R2-CANNIB-001 ---


def test_r2_cannib_hit_multi_url_competition():
    site_id = uuid.uuid4()
    u1, u2 = _uid(), _uid()
    snap = _base_snapshot(
        site_id=site_id,
        query_page_aggregates=[
            _qp(query="Baby Formula", uid=u1, clicks=10, impressions=100, avg_position=4.0),
            _qp(query="  baby formula ", uid=u2, clicks=5, impressions=80, avg_position=8.0),
        ],
        money_pages=[
            {"url_identity_id": u1, "category": "product", "raw_url": "https://ex.com/a"},
        ],
        lpv_rows=[
            {"url_identity_id": u1, "value": 50.0, "rank": 3, "status": "rankable"},
        ],
    )
    findings = _open_for(RULE_CANNIB, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "high"  # Top10 money page in competition set
    assert f.evidence["query"] == "baby formula"
    assert len(f.evidence["urls"]) == 2
    assert evidence_refs_resolvable(snapshot=snap, evidence=f.evidence)
    expected = compute_finding_identity_hash(
        site_id=site_id,
        rule_id=RULE_CANNIB,
        subject="baby formula",
        scope="query",
    )
    assert f.finding_identity_hash == expected


def test_r2_cannib_miss_single_url_or_below_threshold():
    site_id = uuid.uuid4()
    u1, u2 = _uid(), _uid()
    snap = _base_snapshot(
        site_id=site_id,
        query_page_aggregates=[
            _qp(query="organic milk", uid=u1, clicks=10, impressions=100, avg_position=5.0),
            # second URL below min_url_impressions (30) / min_url_clicks (3)
            _qp(query="organic milk", uid=u2, clicks=1, impressions=10, avg_position=12.0),
        ],
    )
    assert _open_for(RULE_CANNIB, _engine().evaluate(run=_run(site_id), snapshot=snap)) == []


# --- R2-CTR-001 ---


def test_r2_ctr_hit_below_own_baseline():
    site_id = uuid.uuid4()
    uid = _uid()
    # primary CTR = 5/200 = 0.025; baseline = 40/200 = 0.2; 0.025 < 0.2 * 0.5
    snap = _base_snapshot(
        site_id=site_id,
        query_page_aggregates=[
            _qp(query="best stroller", uid=uid, clicks=5, impressions=200, avg_position=3.0),
        ],
        baseline_query_page=[
            _qp(query="best stroller", uid=uid, clicks=40, impressions=200, avg_position=3.0),
        ],
    )
    findings = _open_for(RULE_CTR, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    f = findings[0]
    assert f.status == "open"
    assert f.evidence["is_brand"] is False
    assert f.evidence["url_identity_id"] == uid
    assert f.evidence["baseline_ctr"] == pytest.approx(0.2)
    assert "industry" not in (f.title + f.detail).lower()
    assert "行业" not in (f.title + f.detail)
    assert evidence_refs_resolvable(snapshot=snap, evidence=f.evidence)


def test_r2_ctr_miss_at_or_above_baseline_band():
    site_id = uuid.uuid4()
    uid = _uid()
    # CTR = 20/200 = 0.1; baseline 0.2; 0.1 >= 0.2 * 0.5 → miss
    snap = _base_snapshot(
        site_id=site_id,
        query_page_aggregates=[
            _qp(query="best stroller", uid=uid, clicks=20, impressions=200, avg_position=3.0),
        ],
        baseline_query_page=[
            _qp(query="best stroller", uid=uid, clicks=40, impressions=200, avg_position=3.0),
        ],
    )
    assert _open_for(RULE_CTR, _engine().evaluate(run=_run(site_id), snapshot=snap)) == []


def test_r2_ctr_never_uses_industry_mean_field():
    """Guard: evidence must only carry own baseline_ctr — no industry_* keys."""
    site_id = uuid.uuid4()
    uid = _uid()
    snap = _base_snapshot(
        site_id=site_id,
        query_page_aggregates=[
            _qp(query="car seat", uid=uid, clicks=2, impressions=150, avg_position=2.0),
        ],
        baseline_query_page=[
            _qp(query="car seat", uid=uid, clicks=50, impressions=150, avg_position=2.0),
        ],
    )
    findings = _open_for(RULE_CTR, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert findings
    ev = findings[0].evidence
    assert "baseline_ctr" in ev
    assert not any(k.startswith("industry") for k in ev)


# --- brand filter ---


def test_r2_brand_filter_removes_brand_queries():
    site_id = uuid.uuid4()
    uid = _uid()
    # Would hit CTR/OPPORT if not brand-filtered.
    snap = _base_snapshot(
        site_id=site_id,
        brand_name="bebcare",
        brand_terms=["bebcare"],
        query_page_aggregates=[
            _qp(
                query="bebcare baby formula",
                uid=uid,
                clicks=2,
                impressions=250,
                avg_position=15.0,
            ),
        ],
        baseline_query_page=[
            _qp(
                query="bebcare baby formula",
                uid=uid,
                clicks=50,
                impressions=250,
                avg_position=15.0,
            ),
        ],
    )
    out = list(_engine().evaluate(run=_run(site_id), snapshot=snap))
    assert _open_for(RULE_CTR, out) == []
    assert _open_for(RULE_OPPORT, out) == []


def test_r2_brand_terms_missing_blocked():
    site_id = uuid.uuid4()
    uid = _uid()
    snap = _base_snapshot(
        site_id=site_id,
        brand_name=None,
        brand_terms=[],
        query_page_aggregates=[
            _qp(query="best stroller", uid=uid, clicks=5, impressions=200, avg_position=15.0),
        ],
        baseline_query_page=[
            _qp(query="best stroller", uid=uid, clicks=40, impressions=200, avg_position=15.0),
        ],
    )
    # No brand_terms in config either.
    out = list(_engine(config={}).evaluate(run=_run(site_id), snapshot=snap))
    ctr = _findings_for(RULE_CTR, out)
    opport = _findings_for(RULE_OPPORT, out)
    assert ctr and all(f.status == "blocked" for f in ctr)
    assert all(f.blocked_reason == "brand_terms_missing" for f in ctr)
    assert opport and all(f.status == "blocked" for f in opport)
    assert all(f.blocked_reason == "brand_terms_missing" for f in opport)
    # Cannibalization does not require brand filter.
    assert not any(
        f.status == "blocked" and f.blocked_reason == "brand_terms_missing"
        for f in _findings_for(RULE_CANNIB, out)
    )


def test_r2_brand_terms_from_config_alone_allows_execution():
    site_id = uuid.uuid4()
    uid = _uid()
    snap = _base_snapshot(
        site_id=site_id,
        brand_name=None,
        brand_terms=[],
        query_page_aggregates=[
            _qp(query="best stroller", uid=uid, clicks=5, impressions=200, avg_position=3.0),
        ],
        baseline_query_page=[
            _qp(query="best stroller", uid=uid, clicks=40, impressions=200, avg_position=3.0),
        ],
    )
    cfg = {
        "brand_terms_extra": ["acmebrand"],
        "rules": {RULE_CTR: {"enabled": True, "brand_terms": []}},
    }
    findings = _open_for(
        RULE_CTR, _engine(config=cfg).evaluate(run=_run(site_id), snapshot=snap)
    )
    assert len(findings) == 1


# --- R2-OPPORT-001 ---


def test_r2_opport_hit_rank_11_20():
    site_id = uuid.uuid4()
    uid = _uid()
    snap = _base_snapshot(
        site_id=site_id,
        query_page_aggregates=[
            _qp(query="travel system", uid=uid, clicks=10, impressions=250, avg_position=14.5),
        ],
    )
    findings = _open_for(RULE_OPPORT, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "medium"
    assert float(f.evidence["avg_position"]) == pytest.approx(14.5)
    assert f.evidence["impressions"] == 250
    assert evidence_refs_resolvable(snapshot=snap, evidence=f.evidence)


def test_r2_opport_miss_outside_band_or_low_impressions():
    site_id = uuid.uuid4()
    uid_top, uid_low = _uid(), _uid()
    snap = _base_snapshot(
        site_id=site_id,
        query_page_aggregates=[
            _qp(query="travel system", uid=uid_top, clicks=10, impressions=250, avg_position=5.0),
            _qp(query="crib mattress", uid=uid_low, clicks=2, impressions=50, avg_position=15.0),
        ],
    )
    assert _open_for(RULE_OPPORT, _engine().evaluate(run=_run(site_id), snapshot=snap)) == []


# --- threshold config change + DB version recording ---


def test_r2_threshold_config_change_alters_outcomes():
    site_id = uuid.uuid4()
    uid = _uid()
    snap = _base_snapshot(
        site_id=site_id,
        query_page_aggregates=[
            _qp(query="travel system", uid=uid, clicks=10, impressions=250, avg_position=14.5),
        ],
    )
    hit = _open_for(RULE_OPPORT, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(hit) == 1

    strict = {
        "rules": {
            RULE_OPPORT: {
                "enabled": True,
                "thresholds": {"min_impressions": 500},
            }
        }
    }
    miss = _open_for(
        RULE_OPPORT, _engine(config=strict).evaluate(run=_run(site_id), snapshot=snap)
    )
    assert miss == []


@pytest.fixture(scope="module")
def keywords_db_engine():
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
def db(keywords_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = sessionmaker(bind=keywords_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


@requires_postgres
def test_r2_threshold_change_recorded_on_run_config_version(db: Session):
    """改 thresholds → findings 变化；新 config version 被 run 记录。"""
    from app.models import DiagnosisRuleConfigVersion, DiagnosisRun, Site

    site = Site(
        id=uuid.uuid4(),
        name="R2 Site",
        domain=f"r2-{uuid.uuid4().hex[:8]}.com",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["www.example.com"],
    )
    db.add(site)
    db.flush()

    uid = _uid()
    snap = _base_snapshot(
        site_id=site.id,
        query_page_aggregates=[
            _qp(query="travel system", uid=uid, clicks=10, impressions=250, avg_position=14.5),
        ],
    )

    cfg_v1 = DiagnosisRuleConfigVersion(
        id=uuid.uuid4(),
        site_id=site.id,
        version=1,
        config_json={
            "rules": {
                RULE_OPPORT: {"enabled": True, "thresholds": {"min_impressions": 200}}
            },
            "windows": {"primary_days": 28},
        },
        config_hash="r2-cfg-1",
        status="published",
        published_at=datetime.now(timezone.utc),
    )
    db.add(cfg_v1)
    db.flush()

    run_v1 = DiagnosisRun(
        id=uuid.uuid4(),
        site_id=site.id,
        status="queued",
        triggered_by="manual",
        config_version_id=cfg_v1.id,
        ruleset_version=RULESET_VERSION,
        payload_version=1,
    )
    db.add(run_v1)
    db.flush()

    hit = _open_for(
        RULE_OPPORT,
        _engine(config=cfg_v1.config_json).evaluate(run=run_v1, snapshot=snap),
    )
    assert len(hit) == 1
    assert run_v1.config_version_id == cfg_v1.id

    # Supersede v1 and publish stricter v2.
    cfg_v1.status = "superseded"
    cfg_v2 = DiagnosisRuleConfigVersion(
        id=uuid.uuid4(),
        site_id=site.id,
        version=2,
        config_json={
            "rules": {
                RULE_OPPORT: {"enabled": True, "thresholds": {"min_impressions": 500}}
            },
            "windows": {"primary_days": 28},
        },
        config_hash="r2-cfg-2",
        status="published",
        published_at=datetime.now(timezone.utc),
    )
    db.add(cfg_v2)
    db.flush()

    run_v2 = DiagnosisRun(
        id=uuid.uuid4(),
        site_id=site.id,
        status="queued",
        triggered_by="manual",
        config_version_id=cfg_v2.id,
        ruleset_version=RULESET_VERSION,
        payload_version=1,
    )
    db.add(run_v2)
    db.flush()

    miss = _open_for(
        RULE_OPPORT,
        _engine(config=cfg_v2.config_json).evaluate(run=run_v2, snapshot=snap),
    )
    assert miss == []
    assert run_v2.config_version_id == cfg_v2.id
    db.refresh(cfg_v2)
    assert cfg_v2.version == 2
    # Snapshot / run pin the published config version number used for the run.
    snap_v2 = dict(snap)
    snap_v2["diagnosis_rule_config_version"] = cfg_v2.version
    assert snap_v2["diagnosis_rule_config_version"] == 2


def test_r2_rules_registered():
    from app.services.rules_keywords import r2_rules, register_r2_rules

    rules = r2_rules()
    ids = {r.spec.rule_id for r in rules}
    assert ids == {RULE_CANNIB, RULE_CTR, RULE_OPPORT}
    registry: dict[str, Any] = {}
    register_r2_rules(registry)
    assert set(registry) == ids
