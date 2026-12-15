"""Task 8: R3 content / inbound / rankable-drop rules + layer-6 placeholder."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

from app.services.diagnosis_engine import (
    DiagnosisEngine,
    compute_finding_identity_hash,
    evidence_refs_resolvable,
)

RULE_CONTENT = "R3-CONTENT-001"
RULE_LINK = "R3-LINK-001"
RULE_DROP = "R3-DROP-001"
RULE_EXT = "R4-LINK-EXT"

RULESET_VERSION = "ruleset-1.0.0"
GROUP_SIZE = 8


def _run(site_id: uuid.UUID | None = None) -> Any:
    return SimpleNamespace(site_id=site_id or uuid.uuid4())


def _uid() -> str:
    return str(uuid.uuid4())


def _crawl_page(
    *,
    uid: str,
    word_count: int | None,
    h2_count: int | None,
    url: str | None = None,
) -> dict[str, Any]:
    cid = str(uuid.uuid4())
    return {
        "id": cid,
        "crawl_url_id": cid,
        "url": url or f"https://www.example.com/p/{uid[:8]}",
        "url_identity_id": uid,
        "status": "fetched",
        "error": None,
        "http_status": 200,
        "fetched_at": "2026-12-01T00:00:00+00:00",
        "word_count": word_count,
        "h2_count": h2_count,
    }


def _lpv_row(
    uid: str,
    *,
    value: float,
    rank: int,
    status: str = "rankable",
) -> dict[str, Any]:
    return {
        "url_identity_id": uid,
        "value": value,
        "rank": rank,
        "status": status,
    }


def _base_snapshot(
    *,
    site_id: uuid.UUID,
    pages: list[dict[str, Any]] | None = None,
    money_pages: list[dict[str, Any]] | None = None,
    lpv_rows: list[dict[str, Any]] | None = None,
    prev_rows: list[dict[str, Any]] | None = None,
    prev_snapshot_id: str | None = None,
    inbound: list[dict[str, Any]] | None = None,
    relations_available: bool = True,
    relations_reason: str | None = None,
    url_relation_version: int | None = 1,
    coverage: dict[str, Any] | None = None,
    availability: dict[str, Any] | None = None,
    content_metrics_available: bool = True,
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
            if p.get("url_identity_id")
        ]
    avail = {
        "lpv": {"available": True, "reason": None},
        "gsc": {"available": True, "reason": None},
        "crawl": {"available": True, "reason": None},
        "relations": {
            "available": relations_available,
            "reason": relations_reason,
        },
        "content_metrics": {
            "available": content_metrics_available,
            "reason": None
            if content_metrics_available
            else "crawl_content_not_persisted_phase1",
        },
    }
    if availability:
        avail.update(availability)

    cov = coverage
    if cov is None:
        cov = {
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
            "gsc_query_page": {
                "dataset": "gsc_query_page",
                "missing_dates": [],
                "days": [{"date": "2026-12-01", "status": "complete"}],
                "max_generation": 1,
            },
        }

    prev_id = prev_snapshot_id
    if prev_rows is not None and prev_id is None:
        prev_id = str(uuid.uuid4())

    return {
        "site_id": str(site_id),
        "diagnosis_rule_config_version": 1,
        "ruleset_version": RULESET_VERSION,
        "availability": avail,
        "money_pages": money_pages,
        "crawl": {
            "available": avail["crawl"].get("available", True),
            "reason": avail["crawl"].get("reason"),
            "job_id": str(uuid.uuid4()),
            "pages": pages,
        },
        "lpv": {
            "available": True,
            "rows": lpv_rows if lpv_rows is not None else [],
            "prev_page_value_snapshot_id": prev_id,
            "prev_rows": prev_rows if prev_rows is not None else [],
            "excluded_partial_count": 0,
            "prev_excluded_partial_count": 0,
        },
        "relations": {
            "available": relations_available,
            "reason": relations_reason,
            "url_relation_version": url_relation_version,
            "url_relation_version_id": str(uuid.uuid4()) if relations_available else None,
            "inbound": inbound if inbound is not None else [],
            "inbound_relation_types": ["link"],
            "has_link_edges": bool(inbound),
        },
        "coverage": cov,
    }


def _engine(config: dict[str, Any] | None = None) -> DiagnosisEngine:
    from app.services.rules_content import r3_rules

    return DiagnosisEngine(rules=r3_rules(), config_json=config or {})


def _findings_for(rule_id: str, findings) -> list:
    return [f for f in findings if f.rule_id == rule_id]


def _open_for(rule_id: str, findings) -> list:
    return [f for f in _findings_for(rule_id, findings) if f.status == "open"]


def _product_group(
    *,
    thin_uid: str,
    thin_wc: int = 80,
    thin_h2: int = 0,
    thin_value: float = 90.0,
    thin_rank: int = 1,
    peer_wc: int = 1000,
    peer_h2: int = 5,
    peer_value: float = 20.0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Build one product-type group of size GROUP_SIZE with optional thin target."""
    peers = [_uid() for _ in range(GROUP_SIZE - 1)]
    uids = [thin_uid, *peers]
    pages = [
        _crawl_page(uid=thin_uid, word_count=thin_wc, h2_count=thin_h2),
        *[
            _crawl_page(uid=u, word_count=peer_wc, h2_count=peer_h2)
            for u in peers
        ],
    ]
    money = [
        {
            "url_identity_id": u,
            "category": "product",
            "raw_url": f"https://www.example.com/p/{u[:8]}",
        }
        for u in uids
    ]
    lpv = [
        _lpv_row(thin_uid, value=thin_value, rank=thin_rank),
        *[
            _lpv_row(u, value=peer_value, rank=i + 2)
            for i, u in enumerate(peers)
        ],
    ]
    return pages, money, lpv


# --- R3-CONTENT-001 ---


def test_r3_content_hit_thin_with_low_h2_and_high_lpv():
    site_id = uuid.uuid4()
    thin = _uid()
    pages, money, lpv = _product_group(thin_uid=thin)
    snap = _base_snapshot(
        site_id=site_id,
        pages=pages,
        money_pages=money,
        lpv_rows=lpv,
        content_metrics_available=True,
    )
    findings = _open_for(RULE_CONTENT, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "high"  # Top10 money page
    assert f.evidence["url_identity_id"] == thin
    assert f.evidence["word_count"] == 80
    assert f.evidence["h2_count"] == 0
    assert f.evidence["group_type"] == "product"
    assert evidence_refs_resolvable(snapshot=snap, evidence=f.evidence)
    expected = compute_finding_identity_hash(
        site_id=site_id,
        rule_id=RULE_CONTENT,
        subject=thin,
        scope="page",
    )
    assert f.finding_identity_hash == expected


def test_r3_content_miss_word_count_alone_or_healthy():
    site_id = uuid.uuid4()
    # Low word count but healthy H2 → joint gate misses.
    thin = _uid()
    pages, money, lpv = _product_group(thin_uid=thin, thin_h2=5)
    snap = _base_snapshot(
        site_id=site_id,
        pages=pages,
        money_pages=money,
        lpv_rows=lpv,
        content_metrics_available=True,
    )
    assert _open_for(RULE_CONTENT, _engine().evaluate(run=_run(site_id), snapshot=snap)) == []

    # Healthy word count + low H2 → still miss (not word-count-only).
    thin2 = _uid()
    pages2, money2, lpv2 = _product_group(
        thin_uid=thin2, thin_wc=1000, thin_h2=0
    )
    snap2 = _base_snapshot(
        site_id=site_id,
        pages=pages2,
        money_pages=money2,
        lpv_rows=lpv2,
        content_metrics_available=True,
    )
    assert _open_for(RULE_CONTENT, _engine().evaluate(run=_run(site_id), snapshot=snap2)) == []


def test_r3_content_metrics_unavailable_blocked_not_false_hit():
    """T2 parked: content_metrics.available=false → blocked/insufficient, never open hit."""
    site_id = uuid.uuid4()
    thin = _uid()
    pages, money, lpv = _product_group(thin_uid=thin)
    # Even if crawl pages carry word_count (test invents metrics), gate must block.
    snap = _base_snapshot(
        site_id=site_id,
        pages=pages,
        money_pages=money,
        lpv_rows=lpv,
        content_metrics_available=False,
    )
    all_f = _engine().evaluate(run=_run(site_id), snapshot=snap)
    content = _findings_for(RULE_CONTENT, all_f)
    assert _open_for(RULE_CONTENT, all_f) == []
    assert content
    assert all(f.status in {"blocked", "insufficient_data"} for f in content)
    assert any(
        f.status == "blocked"
        and (f.blocked_reason or "").startswith("crawl_content_not_persisted")
        for f in content
    )


# --- R3-LINK-001 ---


def test_r3_link_hit_low_inbound_vs_group_median():
    site_id = uuid.uuid4()
    target = _uid()
    peers = [_uid() for _ in range(GROUP_SIZE - 1)]
    uids = [target, *peers]
    money = [
        {
            "url_identity_id": u,
            "category": "product",
            "raw_url": f"https://www.example.com/p/{u[:8]}",
        }
        for u in uids
    ]
    lpv = [
        _lpv_row(target, value=80.0, rank=2),
        *[_lpv_row(u, value=20.0, rank=i + 3) for i, u in enumerate(peers)],
    ]
    # Target inbound=0; peers inbound=10 → median 10; threshold=max(2, 10*0.5)=5
    inbound = [{"url_identity_id": target, "inbound_count": 0}] + [
        {"url_identity_id": u, "inbound_count": 10} for u in peers
    ]
    snap = _base_snapshot(
        site_id=site_id,
        money_pages=money,
        lpv_rows=lpv,
        inbound=inbound,
        content_metrics_available=False,
    )
    findings = _open_for(RULE_LINK, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    f = findings[0]
    assert f.evidence["url_identity_id"] == target
    assert f.evidence["inbound_count"] == 0
    assert f.evidence["group_median"] == 10
    assert f.severity == "high"
    assert evidence_refs_resolvable(snapshot=snap, evidence=f.evidence)


def test_r3_link_miss_above_threshold():
    site_id = uuid.uuid4()
    uids = [_uid() for _ in range(GROUP_SIZE)]
    money = [
        {
            "url_identity_id": u,
            "category": "product",
            "raw_url": f"https://www.example.com/p/{u[:8]}",
        }
        for u in uids
    ]
    lpv = [_lpv_row(u, value=20.0, rank=i + 1) for i, u in enumerate(uids)]
    inbound = [{"url_identity_id": u, "inbound_count": 10} for u in uids]
    snap = _base_snapshot(
        site_id=site_id,
        money_pages=money,
        lpv_rows=lpv,
        inbound=inbound,
        content_metrics_available=False,
    )
    assert _open_for(RULE_LINK, _engine().evaluate(run=_run(site_id), snapshot=snap)) == []


def test_r3_link_lpv_partial_excluded_from_group():
    """Partial LPV rows must not participate in median / candidate set."""
    site_id = uuid.uuid4()
    target = _uid()
    # Only 7 rankable + 1 partial → group sample < 8 → insufficient, not open hit.
    peers = [_uid() for _ in range(6)]
    partial = _uid()
    money = [
        {
            "url_identity_id": u,
            "category": "product",
            "raw_url": f"https://www.example.com/p/{u[:8]}",
        }
        for u in [target, *peers, partial]
    ]
    lpv = [
        _lpv_row(target, value=80.0, rank=1),
        *[_lpv_row(u, value=20.0, rank=i + 2) for i, u in enumerate(peers)],
        _lpv_row(partial, value=99.0, rank=99, status="partial"),
    ]
    inbound = (
        [{"url_identity_id": target, "inbound_count": 0}]
        + [{"url_identity_id": u, "inbound_count": 10} for u in peers]
        + [{"url_identity_id": partial, "inbound_count": 0}]
    )
    snap = _base_snapshot(
        site_id=site_id,
        money_pages=money,
        lpv_rows=lpv,
        inbound=inbound,
        content_metrics_available=False,
    )
    all_f = _engine().evaluate(run=_run(site_id), snapshot=snap)
    assert _open_for(RULE_LINK, all_f) == []
    link_f = _findings_for(RULE_LINK, all_f)
    assert link_f
    assert all(f.status in {"insufficient_data", "blocked"} for f in link_f) or link_f == []


# --- R3-DROP-001 ---


def test_r3_drop_hit_with_coverage_gap_attribution():
    site_id = uuid.uuid4()
    dropped = _uid()
    stayed = _uid()
    prev_id = str(uuid.uuid4())
    snap = _base_snapshot(
        site_id=site_id,
        money_pages=[
            {
                "url_identity_id": dropped,
                "category": "product",
                "raw_url": "https://ex.com/dropped",
            },
            {
                "url_identity_id": stayed,
                "category": "product",
                "raw_url": "https://ex.com/stayed",
            },
        ],
        lpv_rows=[_lpv_row(stayed, value=40.0, rank=1)],
        prev_rows=[
            _lpv_row(dropped, value=90.0, rank=1),
            _lpv_row(stayed, value=40.0, rank=2),
        ],
        prev_snapshot_id=prev_id,
        coverage={
            "gsc_page": {
                "dataset": "gsc_page",
                "missing_dates": ["2026-11-18", "2026-11-19"],
                "days": [{"date": "2026-12-01", "status": "complete"}],
                "max_generation": 1,
            },
            "gsc_query": {
                "dataset": "gsc_query",
                "missing_dates": [],
                "days": [{"date": "2026-12-01", "status": "complete"}],
                "max_generation": 1,
            },
        },
        content_metrics_available=False,
    )
    findings = _open_for(RULE_DROP, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    f = findings[0]
    assert f.severity == "high"
    assert f.evidence["url_identity_id"] == dropped
    assert f.evidence["prev_snapshot_id"] == prev_id
    assert set(f.evidence["missing_dates"]) >= {"2026-11-18", "2026-11-19"}
    assert "gsc_page" in (f.evidence.get("dataset") or "")
    assert evidence_refs_resolvable(snapshot=snap, evidence=f.evidence)


def test_r3_drop_miss_still_rankable():
    site_id = uuid.uuid4()
    u1, u2 = _uid(), _uid()
    snap = _base_snapshot(
        site_id=site_id,
        lpv_rows=[
            _lpv_row(u1, value=50.0, rank=1),
            _lpv_row(u2, value=30.0, rank=2),
        ],
        prev_rows=[
            _lpv_row(u1, value=50.0, rank=1),
            _lpv_row(u2, value=30.0, rank=2),
        ],
        content_metrics_available=False,
    )
    assert _open_for(RULE_DROP, _engine().evaluate(run=_run(site_id), snapshot=snap)) == []


def test_r3_drop_partial_prev_excluded():
    site_id = uuid.uuid4()
    partial = _uid()
    stayed = _uid()
    snap = _base_snapshot(
        site_id=site_id,
        lpv_rows=[_lpv_row(stayed, value=40.0, rank=1)],
        prev_rows=[
            _lpv_row(partial, value=99.0, rank=1, status="partial"),
            _lpv_row(stayed, value=40.0, rank=2),
        ],
        content_metrics_available=False,
    )
    # Partial leaving the board is not a rankable drop.
    assert _open_for(RULE_DROP, _engine().evaluate(run=_run(site_id), snapshot=snap)) == []


def test_r3_drop_blocked_on_identity_rules_migration():
    """相邻快照 identity_rules_version 迁移 → 整规则 blocked，不产出掉榜误报。"""
    site_id = uuid.uuid4()
    dropped, stayed = _uid(), _uid()
    snap = _base_snapshot(
        site_id=site_id,
        lpv_rows=[_lpv_row(stayed, value=40.0, rank=1)],
        prev_rows=[_lpv_row(dropped, value=90.0, rank=1)],
        content_metrics_available=False,
    )
    snap["lpv"]["prev_identity_rules_version"] = 2
    snap["identity_rules_version"] = 3

    findings = _findings_for(RULE_DROP, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    f = findings[0]
    assert f.status == "blocked"
    assert f.blocked_reason == "identity_rules_changed"
    assert f.evidence["prev_identity_rules_version"] == 2
    assert f.evidence["identity_rules_version"] == 3
    assert evidence_refs_resolvable(snapshot=snap, evidence=f.evidence)


def test_r3_drop_same_identity_rules_version_still_evaluates():
    """版本一致时照常评估，不触发迁移门禁。"""
    site_id = uuid.uuid4()
    dropped, stayed = _uid(), _uid()
    snap = _base_snapshot(
        site_id=site_id,
        lpv_rows=[_lpv_row(stayed, value=40.0, rank=1)],
        prev_rows=[_lpv_row(dropped, value=90.0, rank=1)],
        content_metrics_available=False,
    )
    snap["lpv"]["prev_identity_rules_version"] = 3
    snap["identity_rules_version"] = 3

    findings = _findings_for(RULE_DROP, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert all(f.status == "open" for f in findings)
    assert len(_open_for(RULE_DROP, findings)) == 1


# --- Layer 6 placeholder ---


def test_r4_link_ext_not_implemented_placeholder():
    site_id = uuid.uuid4()
    snap = _base_snapshot(site_id=site_id, content_metrics_available=False)
    findings = _findings_for(RULE_EXT, _engine().evaluate(run=_run(site_id), snapshot=snap))
    assert len(findings) == 1
    f = findings[0]
    assert f.causal_layer == 6
    assert f.status == "not_implemented" or (
        f.status == "blocked" and f.blocked_reason == "not_implemented"
    )
    assert "not_implemented" in (f.detail or "").lower() or "not_implemented" in (
        f.title or ""
    ).lower()
    # Must not affirmatively claim all-clear (negation / placeholder only).
    assert "暂无外链问题" not in (f.detail or "")
    assert "外链正常" not in (f.detail or "")
    assert f.status != "open"


def test_r3_rules_registered():
    from app.services.rules_content import r3_rules, register_r3_rules

    rules = r3_rules()
    ids = {r.spec.rule_id for r in rules}
    assert {RULE_CONTENT, RULE_LINK, RULE_DROP, RULE_EXT} <= ids
    registry: dict[str, Any] = {}
    register_r3_rules(registry)
    assert {RULE_CONTENT, RULE_LINK, RULE_DROP, RULE_EXT} <= set(registry)
