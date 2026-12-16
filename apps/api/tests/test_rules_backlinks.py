"""R4 NEED/GAP rules — fresh-only gate + EXT removed from registry."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

from app.services.diagnosis_engine import DiagnosisEngine
from app.services.rules_backlinks import RULE_GAP, RULE_NEED, register_r4_rules


def _run(site_id: uuid.UUID | None = None) -> Any:
    return SimpleNamespace(site_id=site_id or uuid.uuid4())


def _uid() -> str:
    return str(uuid.uuid4())


def _engine() -> DiagnosisEngine:
    registry: dict[str, Any] = {}
    register_r4_rules(registry)
    return DiagnosisEngine(rules=list(registry.values()), config_json={"rules": {}})


def _findings_for(rule_id: str, findings: list[Any]) -> list[Any]:
    return [f for f in findings if f.rule_id == rule_id]


def test_r4_rules_registered_not_ext():
    registry: dict[str, Any] = {}
    register_r4_rules(registry)
    assert RULE_NEED in registry
    assert RULE_GAP in registry
    assert "R4-LINK-EXT" not in registry


def test_need_blocked_without_linking_sites():
    site_id = uuid.uuid4()
    snap = {
        "site_id": str(site_id),
        "availability": {"lpv": {"available": True, "reason": None}},
        "lpv": {"available": True, "rows": []},
        "money_pages": [],
        "backlinks": {"current_heads": []},
    }
    findings = _findings_for(RULE_NEED, list(_engine().evaluate(run=_run(site_id), snapshot=snap)))
    assert findings
    assert findings[0].status == "blocked"
    assert findings[0].blocked_reason == "site_linking_sites_missing"


def test_need_opens_when_high_lpv_low_domains():
    site_id = uuid.uuid4()
    cat = "product"
    # 8 pages: one high LPV with 1 domain, seven others with many domains / lower LPV
    pages: list[dict[str, Any]] = []
    money: list[dict[str, Any]] = []
    obs: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    target = _uid()
    for i in range(8):
        uid = target if i == 0 else _uid()
        lpv = 100.0 if i == 0 else float(10 + i)
        pages.append({"url_identity_id": uid, "value": lpv, "rank": i + 1, "status": "rankable"})
        money.append({"url_identity_id": uid, "category": cat, "raw_url": f"https://ex.com/{i}"})
        # referring domains: target=1, others=10..16
        n = 1 if i == 0 else 10 + i
        obs.append(
            {
                "url_identity_id": uid,
                "page_observation_status": "observed_with_links",
                "has_linking_sites_sample": True,
                "referring_domain_count": n,
            }
        )
        for d in range(n):
            edges.append(
                {
                    "from_domain": f"d{i}-{d}.example.com",
                    "to_url": f"https://ex.com/{i}",
                    "to_url_identity_id": uid,
                    "export_kind": "gsc_linking_sites",
                    "freshness_status": "fresh",
                }
            )

    snap = {
        "site_id": str(site_id),
        "availability": {"lpv": {"available": True, "reason": None}},
        "lpv": {"available": True, "rows": pages},
        "money_pages": money,
        "backlinks": {
            "current_heads": [
                {
                    "source_provider": "gsc",
                    "extraction_scope_hash": "abc",
                    "competitor_key": "",
                    "generation": 3,
                    "export_kind": "gsc_linking_sites",
                    "is_sampled": True,
                    "observations": obs,
                    "edges": edges,
                }
            ]
        },
    }
    findings = _findings_for(RULE_NEED, list(_engine().evaluate(run=_run(site_id), snapshot=snap)))
    open_f = [f for f in findings if f.status == "open"]
    assert open_f
    assert open_f[0].evidence["url_identity_id"] == target
    assert open_f[0].evidence["generation"] == 3
    assert open_f[0].evidence["referring_domain_count"] == 1


def test_need_blocks_unknown_freshness_not_as_zero():
    site_id = uuid.uuid4()
    uids = [_uid() for _ in range(8)]
    pages = [
        {"url_identity_id": u, "value": 50.0, "rank": i + 1, "status": "rankable"}
        for i, u in enumerate(uids)
    ]
    money = [
        {"url_identity_id": u, "category": "blog", "raw_url": f"https://ex.com/{i}"}
        for i, u in enumerate(uids)
    ]
    obs = [
        {
            "url_identity_id": u,
            "page_observation_status": "observed_with_links",
            "has_linking_sites_sample": True,
            "referring_domain_count": 0,
        }
        for u in uids
    ]
    edges = [
        {
            "from_domain": f"x{i}.example.com",
            "to_url": f"https://ex.com/{i}",
            "to_url_identity_id": uids[i],
            "export_kind": "gsc_linking_sites",
            "freshness_status": "unknown",
        }
        for i in range(8)
    ]
    snap = {
        "site_id": str(site_id),
        "availability": {"lpv": {"available": True, "reason": None}},
        "lpv": {"available": True, "rows": pages},
        "money_pages": money,
        "backlinks": {
            "current_heads": [
                {
                    "source_provider": "gsc",
                    "extraction_scope_hash": "abc",
                    "competitor_key": "",
                    "generation": 1,
                    "export_kind": "gsc_linking_sites",
                    "is_sampled": True,
                    "observations": obs,
                    "edges": edges,
                }
            ]
        },
    }
    findings = _findings_for(RULE_NEED, list(_engine().evaluate(run=_run(site_id), snapshot=snap)))
    assert findings
    assert all(f.status == "blocked" for f in findings)
    assert all(f.blocked_reason == "backlink_freshness_unknown" for f in findings)
    assert not any(f.status == "open" for f in findings)


def test_gap_fresh_only_opportunity():
    site_id = uuid.uuid4()
    snap = {
        "site_id": str(site_id),
        "availability": {"lpv": {"available": True, "reason": None}},
        "lpv": {"available": True, "rows": []},
        "money_pages": [],
        "backlinks": {
            "current_heads": [
                {
                    "source_provider": "gsc",
                    "extraction_scope_hash": "site",
                    "competitor_key": "",
                    "generation": 1,
                    "export_kind": "gsc_linking_sites",
                    "is_sampled": True,
                    "observations": [],
                    "edges": [
                        {
                            "from_domain": "shared.example.com",
                            "to_url": "https://ex.com/",
                            "to_url_identity_id": None,
                            "export_kind": "gsc_linking_sites",
                            "freshness_status": "fresh",
                        }
                    ],
                },
                {
                    "source_provider": "competitor_csv",
                    "extraction_scope_hash": "comp",
                    "competitor_key": "rival-a",
                    "generation": 2,
                    "export_kind": "competitor_csv",
                    "is_sampled": True,
                    "observations": [],
                    "edges": [
                        {
                            "from_domain": "shared.example.com",
                            "to_url": "https://rival.com/",
                            "to_url_identity_id": None,
                            "export_kind": "competitor_csv",
                            "freshness_status": "fresh",
                        },
                        {
                            "from_domain": "only-rival.example.com",
                            "to_url": "https://rival.com/x",
                            "to_url_identity_id": None,
                            "export_kind": "competitor_csv",
                            "freshness_status": "fresh",
                        },
                        {
                            "from_domain": "stale-only.example.com",
                            "to_url": "https://rival.com/y",
                            "to_url_identity_id": None,
                            "export_kind": "competitor_csv",
                            "freshness_status": "stale",
                        },
                    ],
                },
            ]
        },
    }
    findings = _findings_for(RULE_GAP, list(_engine().evaluate(run=_run(site_id), snapshot=snap)))
    open_f = [f for f in findings if f.status == "open"]
    assert len(open_f) == 1
    assert open_f[0].evidence["from_domain"] == "only-rival.example.com"
    assert open_f[0].evidence["competitor_key"] == "rival-a"
