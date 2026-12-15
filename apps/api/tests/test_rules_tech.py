"""Task 6: R1 tech-reachability rules — five crawl states, gates, coverage gap."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.services.diagnosis_engine import (
    DiagnosisEngine,
    compute_finding_identity_hash,
    evidence_refs_resolvable,
)


RULE_001 = "R1-TECH-001"
RULE_002 = "R1-TECH-002"
RULE_003 = "R1-TECH-003"

# Product five states (mapped_class) — hit + miss fixtures required.
FIVE_STATES = (
    "robots_blocked",
    "ssrf_blocked",
    "policy_skipped",
    "crawl_fetch_failed",
    "not_crawled",
)


def _run(site_id: uuid.UUID | None = None) -> Any:
    return SimpleNamespace(site_id=site_id or uuid.uuid4())


def _uid() -> str:
    return str(uuid.uuid4())


def _crawl_page(
    *,
    uid: str,
    status: str,
    error: str | None,
    http_status: int | None = None,
    crawl_url_id: str | None = None,
    url: str | None = None,
    fetched_at: str | None = "2026-12-01T00:00:00+00:00",
) -> dict[str, Any]:
    cid = crawl_url_id or str(uuid.uuid4())
    return {
        "id": cid,
        "crawl_url_id": cid,
        "url": url or f"https://www.example.com/p/{uid[:8]}",
        "url_identity_id": uid,
        "status": status,
        "error": error,
        "http_status": http_status,
        "fetched_at": fetched_at,
        "word_count": None,
        "h2_count": None,
    }


def _base_snapshot(
    *,
    site_id: uuid.UUID,
    pages: list[dict[str, Any]] | None = None,
    money_pages: list[dict[str, Any]] | None = None,
    page_aggregates: list[dict[str, Any]] | None = None,
    coverage: dict[str, Any] | None = None,
    availability: dict[str, Any] | None = None,
    lpv_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    pages = pages if pages is not None else []
    if money_pages is None:
        money_pages = [
            {
                "url_identity_id": p["url_identity_id"],
                "category": "product",
                "raw_url": p["url"],
            }
            for p in pages
        ]
    avail = {
        "lpv": {"available": True, "reason": None},
        "gsc": {"available": True, "reason": None},
        "crawl": {"available": True, "reason": None},
        "relations": {"available": True, "reason": None},
    }
    if availability:
        avail.update(availability)
    return {
        "site_id": str(site_id),
        "availability": avail,
        "crawl": {
            "available": avail["crawl"].get("available", True),
            "reason": avail["crawl"].get("reason"),
            "job_id": str(uuid.uuid4()),
            "pages": pages,
        },
        "money_pages": money_pages,
        "gsc": {
            "page_aggregates": page_aggregates
            if page_aggregates is not None
            else [
                {
                    "url_identity_id": m["url_identity_id"],
                    "clicks": 1,
                    "impressions": 100,
                    "daily": [{"date": "2026-12-01", "impressions": 100}],
                    "missing_row_dates": [],
                }
                for m in money_pages
                if m.get("url_identity_id")
            ],
        },
        "lpv": {
            "available": True,
            "rows": lpv_rows
            if lpv_rows is not None
            else [
                {
                    "url_identity_id": m["url_identity_id"],
                    "value": 10.0,
                    "rank": i,
                    "status": "rankable",
                }
                for i, m in enumerate(money_pages, start=1)
                if m.get("url_identity_id")
            ],
        },
        "coverage": coverage
        if coverage is not None
        else {
            "gsc_page": {
                "dataset": "gsc_page",
                "missing_dates": [],
                "days": [{"date": "2026-12-01", "status": "complete"}],
                "max_generation": 1,
            },
            "gsc_query": {
                "dataset": "gsc_query",
                "missing_dates": [],
                "days": [{"date": "2026-12-01", "status": "complete"}],
                "max_generation": 1,
            },
            "ga4_landing_event": {
                "dataset": "ga4_landing_event",
                "missing_dates": [],
                "days": [{"date": "2026-12-01", "status": "complete"}],
                "max_generation": 1,
            },
        },
    }


def _engine(config: dict[str, Any] | None = None) -> DiagnosisEngine:
    from app.services.rules_tech import r1_rules

    return DiagnosisEngine(rules=r1_rules(), config_json=config or {})


def _findings_for(rule_id: str, findings) -> list:
    return [f for f in findings if f.rule_id == rule_id]


# --- mapping helpers (hit rows for five states) ---


def _hit_row_for_state(state: str, uid: str) -> dict[str, Any] | None:
    """Return a crawl.pages row that should map to ``state`` (None for not_crawled)."""
    if state == "robots_blocked":
        return _crawl_page(uid=uid, status="skipped", error="robots")
    if state == "ssrf_blocked":
        return _crawl_page(
            uid=uid, status="failed", error="ssrf_blocked", http_status=None
        )
    if state == "policy_skipped":
        return _crawl_page(uid=uid, status="skipped", error="off_host")
    if state == "crawl_fetch_failed":
        return _crawl_page(uid=uid, status="failed", error="dns_error")
    if state == "not_crawled":
        return None
    raise AssertionError(state)


def _miss_row_for_state(state: str, uid: str) -> dict[str, Any]:
    """A row that must NOT emit the finding class for ``state``."""
    if state == "not_crawled":
        # Presence of any crawl_urls row → not R1-TECH-002.
        return _crawl_page(uid=uid, status="fetched", error=None, http_status=200)
    # Successful fetch → no R1-TECH-001 finding for that page.
    return _crawl_page(uid=uid, status="fetched", error=None, http_status=200)


# --- R1-TECH-001 five-state hit/miss ---


@pytest.mark.parametrize("state", [s for s in FIVE_STATES if s != "not_crawled"])
def test_r1_tech_001_hit_emits_mapped_class(state: str):
    from app.services.rules_tech import map_crawl_terminal

    site_id = uuid.uuid4()
    uid = _uid()
    page = _hit_row_for_state(state, uid)
    assert page is not None
    assert map_crawl_terminal(page["status"], page["error"]) == state

    snap = _base_snapshot(site_id=site_id, pages=[page])
    findings = _findings_for(RULE_001, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    f = findings[0]
    assert f.status == "open"
    assert f.evidence["mapped_class"] == state
    assert f.evidence["crawl_url_id"] == page["crawl_url_id"]
    assert f.evidence.get("error") == page["error"]
    assert "refs" in f.evidence
    assert evidence_refs_resolvable(snapshot=snap, evidence=f.evidence)
    expected = compute_finding_identity_hash(
        site_id=site_id,
        rule_id=RULE_001,
        subject=uid,
        scope=state,
    )
    assert f.finding_identity_hash == expected
    # Must not claim unreachable as a mapped_class.
    assert f.evidence["mapped_class"] != "unreachable"
    assert "不可达" not in (f.title + f.detail)


@pytest.mark.parametrize("state", [s for s in FIVE_STATES if s != "not_crawled"])
def test_r1_tech_001_miss_no_finding(state: str):
    site_id = uuid.uuid4()
    uid = _uid()
    page = _miss_row_for_state(state, uid)
    snap = _base_snapshot(site_id=site_id, pages=[page])
    findings = _findings_for(RULE_001, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert findings == []


def test_r1_tech_001_http_client_skipped_hit():
    site_id = uuid.uuid4()
    uid = _uid()
    page = _crawl_page(uid=uid, status="skipped", error="http_404", http_status=404)
    snap = _base_snapshot(site_id=site_id, pages=[page])
    findings = _findings_for(RULE_001, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    assert findings[0].evidence["mapped_class"] == "http_client_skipped"
    assert findings[0].evidence["crawl_url_id"] == page["crawl_url_id"]


def test_r1_tech_001_fetched_ok_is_not_finding():
    site_id = uuid.uuid4()
    uid = _uid()
    page = _crawl_page(uid=uid, status="fetched", error=None, http_status=200)
    snap = _base_snapshot(site_id=site_id, pages=[page])
    assert _findings_for(RULE_001, _engine().evaluate(run=_run(site_id), snapshot=snap)) == []


def test_r1_tech_001_policy_skipped_low_severity():
    site_id = uuid.uuid4()
    uid = _uid()
    page = _crawl_page(uid=uid, status="skipped", error="duplicate_normalized")
    snap = _base_snapshot(site_id=site_id, pages=[page])
    findings = _findings_for(RULE_001, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert findings[0].severity == "low"


def test_r1_tech_001_top10_lpv_is_high_severity():
    site_id = uuid.uuid4()
    uid = _uid()
    page = _crawl_page(uid=uid, status="failed", error="fetch_error")
    snap = _base_snapshot(
        site_id=site_id,
        pages=[page],
        lpv_rows=[
            {
                "url_identity_id": uid,
                "value": 99.0,
                "rank": 3,
                "status": "rankable",
            }
        ],
    )
    findings = _findings_for(RULE_001, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert findings[0].severity == "high"


# --- R1-TECH-002 never crawled (第五态) ---


def test_r1_tech_002_hit_gsc_with_no_crawl_row():
    site_id = uuid.uuid4()
    uid = _uid()
    money = [
        {
            "url_identity_id": uid,
            "category": "product",
            "raw_url": "https://www.example.com/money",
        }
    ]
    snap = _base_snapshot(
        site_id=site_id,
        pages=[],  # crawl job exists but no row for this money page
        money_pages=money,
        page_aggregates=[
            {
                "url_identity_id": uid,
                "clicks": 5,
                "impressions": 80,
                "daily": [{"date": "2026-12-01", "impressions": 80}],
                "missing_row_dates": [],
            }
        ],
    )
    # Crawl available (job exists) so rule is not blocked as crawl_no_data.
    snap["availability"]["crawl"] = {"available": True, "reason": None}
    snap["crawl"]["available"] = True

    findings = _findings_for(RULE_002, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    f = findings[0]
    assert f.status == "open"
    assert f.evidence["url_identity_id"] == uid
    assert f.evidence["impressions_28d"] == 80
    assert "不可达" not in (f.title + f.detail)
    assert "从未" in f.detail or "未" in f.detail


def test_r1_tech_002_miss_when_crawl_row_exists():
    site_id = uuid.uuid4()
    uid = _uid()
    page = _crawl_page(uid=uid, status="fetched", error=None, http_status=200)
    snap = _base_snapshot(
        site_id=site_id,
        pages=[page],
        page_aggregates=[
            {
                "url_identity_id": uid,
                "clicks": 5,
                "impressions": 80,
                "daily": [{"date": "2026-12-01", "impressions": 80}],
                "missing_row_dates": [],
            }
        ],
    )
    assert _findings_for(RULE_002, _engine().evaluate(run=_run(site_id), snapshot=snap)) == []


def test_no_crawl_data_is_not_unreachable_finding():
    """「无 crawl 数据」≠「页面不可达」：整规则 blocked，不得输出 crawl_fetch_failed/unreachable."""
    site_id = uuid.uuid4()
    uid = _uid()
    money = [
        {
            "url_identity_id": uid,
            "category": "product",
            "raw_url": "https://www.example.com/x",
        }
    ]
    snap = _base_snapshot(
        site_id=site_id,
        pages=[],
        money_pages=money,
        page_aggregates=[
            {
                "url_identity_id": uid,
                "clicks": 1,
                "impressions": 100,
                "daily": [],
                "missing_row_dates": [],
            }
        ],
        availability={
            "crawl": {"available": False, "reason": "crawl_no_data"},
            "gsc": {"available": True, "reason": None},
        },
    )
    snap["crawl"]["available"] = False
    snap["crawl"]["reason"] = "crawl_no_data"
    snap["crawl"]["job_id"] = None

    findings = list(_engine().evaluate(run=_run(site_id), snapshot=snap))
    open_findings = [f for f in findings if f.status == "open"]
    assert open_findings == []
    blocked = [f for f in findings if f.status == "blocked"]
    assert blocked
    assert all(f.blocked_reason == "crawl_no_data" for f in blocked if f.rule_id in (RULE_001, RULE_002))
    assert all(f.evidence.get("mapped_class") != "unreachable" for f in findings)


# --- R1-TECH-003 coverage gap ---


def test_r1_tech_003_hit_missing_dates():
    site_id = uuid.uuid4()
    snap = _base_snapshot(
        site_id=site_id,
        pages=[],
        money_pages=[],
        coverage={
            "gsc_page": {
                "dataset": "gsc_page",
                "missing_dates": ["2026-11-20", "2026-11-21"],
                "days": [{"date": "2026-11-22", "status": "complete"}],
                "max_generation": 2,
            },
            "gsc_query": {
                "dataset": "gsc_query",
                "missing_dates": [],
                "days": [{"date": "2026-11-22", "status": "complete"}],
                "max_generation": 1,
            },
        },
    )
    findings = _findings_for(RULE_003, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    f = findings[0]
    assert f.status == "open"
    assert f.evidence["dataset"] == "gsc_page"
    assert f.evidence["missing_dates"] == ["2026-11-20", "2026-11-21"]
    assert evidence_refs_resolvable(snapshot=snap, evidence=f.evidence)


def test_r1_tech_003_miss_within_tolerance():
    site_id = uuid.uuid4()
    snap = _base_snapshot(
        site_id=site_id,
        pages=[],
        money_pages=[],
        coverage={
            "gsc_page": {
                "dataset": "gsc_page",
                "missing_dates": [],
                "days": [{"date": "2026-11-22", "status": "complete"}],
                "max_generation": 1,
            }
        },
    )
    assert _findings_for(RULE_003, _engine().evaluate(run=_run(site_id), snapshot=snap)) == []


def test_r1_tech_003_empty_coverage_blocked():
    site_id = uuid.uuid4()
    snap = _base_snapshot(site_id=site_id, pages=[], money_pages=[], coverage={})
    findings = _findings_for(RULE_003, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert findings
    assert all(f.status == "blocked" for f in findings)


# --- gates / minimum_sample ---


def test_r1_data_quality_gate_crawl_blocks():
    site_id = uuid.uuid4()
    uid = _uid()
    page = _crawl_page(uid=uid, status="failed", error="dns_error")
    snap = _base_snapshot(
        site_id=site_id,
        pages=[page],
        availability={"crawl": {"available": False, "reason": "crawl_no_data"}},
    )
    findings = _findings_for(RULE_001, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert findings
    assert all(f.status == "blocked" for f in findings)
    assert all(f.blocked_reason == "crawl_no_data" for f in findings)


def test_r1_missing_availability_key_is_blocked_not_silent_pass():
    """data_quality_gate 对齐 availability.*; 缺键 → blocked（勿静默放行）."""
    site_id = uuid.uuid4()
    uid = _uid()
    page = _crawl_page(uid=uid, status="failed", error="dns_error")
    snap = _base_snapshot(site_id=site_id, pages=[page])
    del snap["availability"]["crawl"]

    findings = _findings_for(RULE_001, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert findings
    assert all(f.status == "blocked" for f in findings)
    assert all(f.status != "open" for f in findings)


def test_r1_tech_002_gsc_gate_blocks():
    site_id = uuid.uuid4()
    uid = _uid()
    snap = _base_snapshot(
        site_id=site_id,
        pages=[],
        money_pages=[
            {
                "url_identity_id": uid,
                "category": "product",
                "raw_url": "https://www.example.com/m",
            }
        ],
        page_aggregates=[
            {
                "url_identity_id": uid,
                "impressions": 100,
                "clicks": 1,
                "daily": [],
                "missing_row_dates": [],
            }
        ],
        availability={
            "gsc": {"available": False, "reason": "gsc_coverage"},
            "crawl": {"available": True, "reason": None},
        },
    )
    findings = _findings_for(RULE_002, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert findings
    assert all(f.status == "blocked" for f in findings)
    assert all(f.blocked_reason == "gsc_coverage" for f in findings)


def test_r1_minimum_sample_insufficient_data():
    site_id = uuid.uuid4()
    # Crawl available but zero money-page crawl candidates.
    snap = _base_snapshot(
        site_id=site_id,
        pages=[],
        money_pages=[],
        page_aggregates=[],
        coverage={
            "gsc_page": {
                "dataset": "gsc_page",
                "missing_dates": ["2026-11-01"],
                "days": [],
                "max_generation": None,
            }
        },
    )
    # Force R001 candidate_count path: no pages → insufficient for 001.
    findings = _findings_for(RULE_001, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert findings
    assert all(f.status == "insufficient_data" for f in findings)


def test_r1_tech_002_below_min_impressions_no_hit():
    site_id = uuid.uuid4()
    uid = _uid()
    snap = _base_snapshot(
        site_id=site_id,
        pages=[],
        money_pages=[
            {
                "url_identity_id": uid,
                "category": "product",
                "raw_url": "https://www.example.com/low",
            }
        ],
        page_aggregates=[
            {
                "url_identity_id": uid,
                "impressions": 10,  # default min=50
                "clicks": 0,
                "daily": [],
                "missing_row_dates": [],
            }
        ],
    )
    assert _findings_for(RULE_002, _engine().evaluate(run=_run(site_id), snapshot=snap)) == []


def test_r1_rules_registered_with_engine():
    from app.services.rules_tech import r1_rules, register_r1_rules

    rules = r1_rules()
    ids = {r.spec.rule_id for r in rules}
    assert ids == {RULE_001, RULE_002, RULE_003}
    registry: dict[str, Any] = {}
    register_r1_rules(registry)
    assert set(registry) == ids
