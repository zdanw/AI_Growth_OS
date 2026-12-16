"""R4 external-link rules — NEED / GAP (Phase3 M1; replaces R4-LINK-EXT)."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, MutableMapping, Sequence

from app.services.diagnosis_engine import compute_finding_identity_hash
from app.services.domain_norm import GSC_AGGREGATE_SENTINEL
from app.services.rules_base import DiagnosisRule, FindingSpec, RuleContext, RuleSpec

RULE_NEED = "R4-LINK-NEED-001"
RULE_GAP = "R4-LINK-GAP-001"

DEFAULT_MIN_SAMPLE = 8
DEFAULT_PERCENTILE = 25
DEFAULT_GAP_MIN_SAMPLE = 1
R4_SITE_EXPORT_KINDS = frozenset({"gsc_linking_sites", "manual_csv"})


def _threshold(ctx: RuleContext, rule_id: str, key: str, default: Any) -> Any:
    cfg = ctx.rule_config(rule_id)
    thresholds = cfg.get("thresholds") if isinstance(cfg.get("thresholds"), dict) else {}
    if key in thresholds:
        return thresholds[key]
    if key in cfg:
        return cfg[key]
    return default


def _nearest_rank_percentile(values: Sequence[float], pct: float) -> float:
    """Nearest-rank: i = max(0, ceil(p/100*n)-1)."""
    if not values:
        raise ValueError("percentile requires non-empty values")
    ordered = sorted(float(v) for v in values)
    n = len(ordered)
    i = max(0, math.ceil((float(pct) / 100.0) * n) - 1)
    return ordered[min(i, n - 1)]


def _median(values: Sequence[float]) -> float:
    ordered = sorted(float(v) for v in values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _lpv_rows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for r in (((snapshot.get("lpv") or {}).get("rows")) or []):
        if not isinstance(r, dict) or not r.get("url_identity_id"):
            continue
        status = str(r.get("status") or "").lower()
        if status in {"partial", "unknown"}:
            continue
        rows.append(r)
    return rows


def _money_pages(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return [m for m in (snapshot.get("money_pages") or []) if isinstance(m, dict)]


def _backlink_heads(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    block = snapshot.get("backlinks") or {}
    return list(block.get("current_heads") or [])


def _site_linking_heads(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        h
        for h in _backlink_heads(snapshot)
        if h.get("competitor_key", "") == ""
        and h.get("export_kind") in R4_SITE_EXPORT_KINDS
    ]


def _fresh_domain_count_by_page(head: dict[str, Any]) -> dict[str, int]:
    """Distinct referring domains from fresh R4-countable edges only."""
    by_page: dict[str, set[str]] = defaultdict(set)
    for e in head.get("edges") or []:
        if e.get("freshness_status") != "fresh":
            continue
        if e.get("export_kind") not in R4_SITE_EXPORT_KINDS:
            continue
        domain = e.get("from_domain")
        uid = e.get("to_url_identity_id")
        if not uid or not domain or domain == GSC_AGGREGATE_SENTINEL:
            continue
        by_page[str(uid)].add(str(domain))
    return {uid: len(domains) for uid, domains in by_page.items()}


def _obs_by_page(head: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(o["url_identity_id"]): o
        for o in (head.get("observations") or [])
        if o.get("url_identity_id")
    }


def _freshness_summary(head: dict[str, Any], uid: str) -> str:
    statuses = [
        e.get("freshness_status")
        for e in (head.get("edges") or [])
        if e.get("to_url_identity_id") == uid
        and e.get("export_kind") in R4_SITE_EXPORT_KINDS
        and e.get("from_domain") != GSC_AGGREGATE_SENTINEL
    ]
    if not statuses:
        return "none"
    if all(s == "unknown" for s in statuses):
        return "unknown"
    if all(s == "stale" for s in statuses):
        return "stale"
    if any(s == "fresh" for s in statuses):
        return "fresh"
    return "mixed"


class HighValueLowReferringDomainsRule(DiagnosisRule):
    spec = RuleSpec(
        rule_id=RULE_NEED,
        causal_layer=6,
        required_sources=("LPV", "backlinks", "money_pages"),
        input_fields=(
            "page_value_rows",
            "money_pages.category",
            "backlink_page_observations",
            "backlink_edges",
            "freshness_status",
            "backlink_coverage",
        ),
        query_semantics=(
            "Money+rankable pages with linking_sites sample; fresh referring "
            "domains < group P25 and LPV >= group median."
        ),
        time_window="pinned LPV snapshot + published backlink head",
        threshold={
            "minimum_sample": DEFAULT_MIN_SAMPLE,
            "percentile": DEFAULT_PERCENTILE,
        },
        threshold_config=("rules.R4-LINK-NEED-001.*",),
        minimum_sample=DEFAULT_MIN_SAMPLE,
        data_quality_gate="lpv",
        severity="medium",
        evidence_schema={
            "url_identity_id": "uuid",
            "category": "str",
            "lpv_value": "float",
            "referring_domain_count": "int",
            "group_p25": "float",
            "group_median": "float",
            "generation": "int",
        },
        finding_identity="site + R4-LINK-NEED-001 + url_identity_id + generation",
        suggestion_template=(
            "页面 {url}（{category}）在**已观测且新鲜的 linking_sites 样本**内引用域为 "
            "{referring_domain_count}，低于同组 P25={group_p25}，且 LPV 不低于组中位。"
            "请人工评估；抽样≠全网无外链；未进入 GSC Top Linked Pages 的页 **不得**推断无外链。"
        ),
        limitations=(
            "GSC 抽样；仅 linking_sites；not_in_sample 不评估；"
            "unknown/stale 不计；非因果。"
        ),
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        # Reach evaluate for site-level blocked (missing head / money identity).
        heads = _site_linking_heads(ctx.snapshot)
        if not heads:
            return self.spec.minimum_sample
        categories = {
            str(m["url_identity_id"]): str(m["category"]).strip()
            for m in _money_pages(ctx.snapshot)
            if m.get("url_identity_id") and m.get("category")
        }
        lpv = {str(r["url_identity_id"]): r for r in _lpv_rows(ctx.snapshot)}
        groups: dict[str, list[str]] = defaultdict(list)
        for uid in lpv:
            cat = categories.get(uid)
            if cat:
                groups[cat].append(uid)
        if not groups:
            return self.spec.minimum_sample
        return max(len(v) for v in groups.values())

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        min_sample = int(
            _threshold(ctx, self.spec.rule_id, "minimum_sample", DEFAULT_MIN_SAMPLE)
        )
        pct = float(_threshold(ctx, self.spec.rule_id, "percentile", DEFAULT_PERCENTILE))
        heads = _site_linking_heads(ctx.snapshot)
        out: list[FindingSpec] = []

        # Money pages missing identity → blocked per page
        for mp in _money_pages(ctx.snapshot):
            if mp.get("url_identity_id"):
                continue
            raw = str(mp.get("raw_url") or "unknown")
            identity = compute_finding_identity_hash(
                site_id=ctx.run.site_id,
                rule_id=self.spec.rule_id,
                subject=raw,
                scope="money_identity_missing",
            )
            out.append(
                FindingSpec(
                    finding_identity_hash=identity,
                    rule_id=self.spec.rule_id,
                    causal_layer=6,
                    severity="medium",
                    title="风险信号：赚钱页缺少 URL 身份绑定",
                    detail=f"赚钱页 {raw} 未绑定 url_identity_id，外链 NEED 规则跳过该页。",
                    evidence={
                        "refs": ["money_pages", "backlinks"],
                        "raw_url": raw,
                        "blocked_reason": "money_identity_missing",
                    },
                    status="blocked",
                    blocked_reason="money_identity_missing",
                )
            )

        if not heads:
            identity = compute_finding_identity_hash(
                site_id=ctx.run.site_id,
                rule_id=self.spec.rule_id,
                subject="site",
                scope="site_linking_sites_missing",
            )
            out.append(
                FindingSpec(
                    finding_identity_hash=identity,
                    rule_id=self.spec.rule_id,
                    causal_layer=6,
                    severity="low",
                    title="外链 NEED：缺少 linking_sites 样本",
                    detail="本站尚无 published 的 gsc_linking_sites/manual 外链头，无法评估引用域。",
                    evidence={"refs": ["backlinks"], "blocked_reason": "site_linking_sites_missing"},
                    status="blocked",
                    blocked_reason="site_linking_sites_missing",
                )
            )
            return out

        # Use first site head (typically one current scope for own-site)
        head = heads[0]
        generation = int(head.get("generation") or 0)
        scope_hash = str(head.get("extraction_scope_hash") or "")
        domain_counts = _fresh_domain_count_by_page(head)
        obs_map = _obs_by_page(head)

        categories = {
            str(m["url_identity_id"]): str(m["category"]).strip()
            for m in _money_pages(ctx.snapshot)
            if m.get("url_identity_id") and m.get("category")
        }
        url_map = {
            str(m["url_identity_id"]): str(m.get("raw_url") or "")
            for m in _money_pages(ctx.snapshot)
            if m.get("url_identity_id")
        }
        lpv_by_uid = {str(r["url_identity_id"]): r for r in _lpv_rows(ctx.snapshot)}

        groups: dict[str, list[str]] = defaultdict(list)
        for uid in lpv_by_uid:
            cat = categories.get(uid)
            if cat:
                groups[cat].append(uid)

        for category, members in groups.items():
            # Eligible sample: linking sites observed_with_links
            eligible: list[str] = []
            for uid in members:
                obs = obs_map.get(uid)
                if not obs:
                    continue
                if not obs.get("has_linking_sites_sample"):
                    continue
                if obs.get("page_observation_status") != "observed_with_links":
                    continue
                fresh_sum = _freshness_summary(head, uid)
                if fresh_sum in {"unknown", "stale"} and uid not in domain_counts:
                    identity = compute_finding_identity_hash(
                        site_id=ctx.run.site_id,
                        rule_id=self.spec.rule_id,
                        subject=uid,
                        scope=f"gen:{generation}:freshness_{fresh_sum}",
                    )
                    reason = (
                        "backlink_freshness_unknown"
                        if fresh_sum == "unknown"
                        else "backlink_stale"
                    )
                    out.append(
                        FindingSpec(
                            finding_identity_hash=identity,
                            rule_id=self.spec.rule_id,
                            causal_layer=6,
                            severity="low",
                            title="外链 NEED：新鲜度门禁",
                            detail=(
                                f"页面 {url_map.get(uid, uid)} 的外链边均为 {fresh_sum}，"
                                "不得按 0 域开 finding。"
                            ),
                            evidence={
                                "refs": ["backlinks", "lpv.rows"],
                                "url_identity_id": uid,
                                "generation": generation,
                                "freshness_summary": fresh_sum,
                            },
                            status="blocked",
                            blocked_reason=reason,
                        )
                    )
                    continue
                eligible.append(uid)

            if len(eligible) < min_sample:
                continue

            counts = [float(domain_counts.get(uid, 0)) for uid in eligible]
            values = [float(lpv_by_uid[uid].get("value") or 0) for uid in eligible]
            group_p25 = _nearest_rank_percentile(counts, pct)
            group_med = _median(values)

            # Top10 money by LPV for severity
            ranked = sorted(
                eligible,
                key=lambda u: float(lpv_by_uid[u].get("value") or 0),
                reverse=True,
            )
            top10 = set(ranked[:10])

            for uid in eligible:
                dom_n = int(domain_counts.get(uid, 0))
                lpv_value = float(lpv_by_uid[uid].get("value") or 0)
                if not (dom_n < group_p25 and lpv_value >= group_med):
                    continue
                url = url_map.get(uid, uid)
                identity = compute_finding_identity_hash(
                    site_id=ctx.run.site_id,
                    rule_id=self.spec.rule_id,
                    subject=uid,
                    scope=f"gen:{generation}",
                )
                sev = "high" if uid in top10 else "medium"
                detail = self.spec.suggestion_template.format(
                    url=url,
                    category=category,
                    referring_domain_count=dom_n,
                    group_p25=group_p25,
                )
                out.append(
                    FindingSpec(
                        finding_identity_hash=identity,
                        rule_id=self.spec.rule_id,
                        causal_layer=6,
                        severity=sev,
                        title="风险信号：高价值页观测引用域偏低",
                        detail=detail,
                        evidence={
                            "refs": ["backlinks", "lpv.rows", "money_pages"],
                            "url_identity_id": uid,
                            "category": category,
                            "lpv_value": lpv_value,
                            "lpv_rank": lpv_by_uid[uid].get("rank"),
                            "referring_domain_count": dom_n,
                            "group_p25": group_p25,
                            "group_median": group_med,
                            "group_n": len(eligible),
                            "generation": generation,
                            "extraction_scope_hash": scope_hash,
                            "page_observation_status": "observed_with_links",
                            "freshness_summary": _freshness_summary(head, uid),
                            "url": url,
                        },
                        status="open",
                    )
                )
        return out


class CompetitorReferringDomainGapRule(DiagnosisRule):
    spec = RuleSpec(
        rule_id=RULE_GAP,
        causal_layer=6,
        required_sources=("backlinks",),
        input_fields=(
            "from_domain",
            "competitor_key",
            "freshness_status",
            "export_kind",
            "is_sampled",
        ),
        query_semantics=(
            "Fresh competitor referring domains minus fresh site domains → opportunities."
        ),
        time_window="published backlink heads",
        threshold={"minimum_sample": DEFAULT_GAP_MIN_SAMPLE},
        threshold_config=("rules.R4-LINK-GAP-001.minimum_sample",),
        minimum_sample=DEFAULT_GAP_MIN_SAMPLE,
        data_quality_gate=None,
        severity="medium",
        evidence_schema={
            "competitor_key": "str",
            "from_domain": "str",
            "competitor_generation": "int",
            "site_generation": "int",
        },
        finding_identity="site + R4-LINK-GAP-001 + competitor_key + from_domain",
        suggestion_template=(
            "竞品集 {competitor_key} 在新鲜样本中观测到来源域 {from_domain}，"
            "本站新鲜样本未观测到。此为**候选机会**；抽样与域名归并规则可能导致差异。"
        ),
        limitations="采样不可比；域名已 eTLD+1 规范化；禁止「确定缺口」。",
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        heads = _backlink_heads(ctx.snapshot)
        return 1 if any(h.get("competitor_key") for h in heads) else 0

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        heads = _backlink_heads(ctx.snapshot)
        site_heads = [
            h
            for h in heads
            if h.get("competitor_key", "") == ""
            and h.get("export_kind") in R4_SITE_EXPORT_KINDS
        ]
        comp_heads = [
            h
            for h in heads
            if h.get("competitor_key") and h.get("export_kind") == "competitor_csv"
        ]
        out: list[FindingSpec] = []

        if not site_heads:
            identity = compute_finding_identity_hash(
                site_id=ctx.run.site_id,
                rule_id=self.spec.rule_id,
                subject="site",
                scope="site_linking_sites_missing",
            )
            out.append(
                FindingSpec(
                    finding_identity_hash=identity,
                    rule_id=self.spec.rule_id,
                    causal_layer=6,
                    severity="low",
                    title="外链 GAP：缺少本站 linking_sites",
                    detail="本站无 published linking_sites/manual 头，无法比较竞品引用域。",
                    evidence={
                        "refs": ["backlinks"],
                        "blocked_reason": "site_linking_sites_missing",
                    },
                    status="blocked",
                    blocked_reason="site_linking_sites_missing",
                )
            )
            return out

        if not comp_heads:
            return out

        site_head = site_heads[0]
        site_fresh = {
            e["from_domain"]
            for e in (site_head.get("edges") or [])
            if e.get("freshness_status") == "fresh"
            and e.get("from_domain")
            and e.get("from_domain") != GSC_AGGREGATE_SENTINEL
            and e.get("export_kind") in R4_SITE_EXPORT_KINDS
        }
        site_edges = [
            e
            for e in (site_head.get("edges") or [])
            if e.get("export_kind") in R4_SITE_EXPORT_KINDS
            and e.get("from_domain") != GSC_AGGREGATE_SENTINEL
        ]
        if site_edges and all(e.get("freshness_status") == "unknown" for e in site_edges):
            identity = compute_finding_identity_hash(
                site_id=ctx.run.site_id,
                rule_id=self.spec.rule_id,
                subject="site",
                scope="backlink_freshness_unknown",
            )
            out.append(
                FindingSpec(
                    finding_identity_hash=identity,
                    rule_id=self.spec.rule_id,
                    causal_layer=6,
                    severity="low",
                    title="外链 GAP：本站边新鲜度未知",
                    detail="本站相关边均为 unknown，禁止仅因 published 比较集合。",
                    evidence={
                        "refs": ["backlinks"],
                        "blocked_reason": "backlink_freshness_unknown",
                    },
                    status="blocked",
                    blocked_reason="backlink_freshness_unknown",
                )
            )
            return out

        for comp in comp_heads:
            ck = str(comp.get("competitor_key") or "")
            edges = [
                e
                for e in (comp.get("edges") or [])
                if e.get("from_domain") != GSC_AGGREGATE_SENTINEL
            ]
            if edges and all(e.get("freshness_status") == "unknown" for e in edges):
                identity = compute_finding_identity_hash(
                    site_id=ctx.run.site_id,
                    rule_id=self.spec.rule_id,
                    subject=ck,
                    scope="backlink_freshness_unknown",
                )
                out.append(
                    FindingSpec(
                        finding_identity_hash=identity,
                        rule_id=self.spec.rule_id,
                        causal_layer=6,
                        severity="low",
                        title="外链 GAP：竞品边新鲜度未知",
                        detail=f"竞品集 {ck} 相关边均为 unknown。",
                        evidence={
                            "refs": ["backlinks"],
                            "competitor_key": ck,
                            "blocked_reason": "backlink_freshness_unknown",
                        },
                        status="blocked",
                        blocked_reason="backlink_freshness_unknown",
                    )
                )
                continue

            examples: dict[str, str] = {}
            for e in edges:
                if e.get("freshness_status") != "fresh":
                    continue
                domain = e.get("from_domain")
                if not domain or domain in site_fresh:
                    continue
                examples.setdefault(str(domain), str(e.get("to_url") or e.get("example_to_url") or ""))

            for domain, example_url in sorted(examples.items()):
                identity = compute_finding_identity_hash(
                    site_id=ctx.run.site_id,
                    rule_id=self.spec.rule_id,
                    subject=f"{ck}:{domain}",
                    scope="opportunity",
                )
                detail = self.spec.suggestion_template.format(
                    competitor_key=ck, from_domain=domain
                )
                out.append(
                    FindingSpec(
                        finding_identity_hash=identity,
                        rule_id=self.spec.rule_id,
                        causal_layer=6,
                        severity="medium",
                        title="候选机会：竞品新鲜引用域本站未见",
                        detail=detail,
                        evidence={
                            "refs": ["backlinks"],
                            "competitor_key": ck,
                            "from_domain": domain,
                            "competitor_generation": comp.get("generation"),
                            "site_generation": site_head.get("generation"),
                            "site_is_sampled": site_head.get("is_sampled"),
                            "freshness_gate": "fresh_only",
                            "example_competitor_to_url": example_url or None,
                        },
                        status="open",
                    )
                )
        return out


def r4_rules() -> list[DiagnosisRule]:
    return [
        HighValueLowReferringDomainsRule(),
        CompetitorReferringDomainGapRule(),
    ]


def register_r4_rules(registry: MutableMapping[str, DiagnosisRule]) -> None:
    for rule in r4_rules():
        registry[rule.spec.rule_id] = rule


__all__ = [
    "RULE_GAP",
    "RULE_NEED",
    "CompetitorReferringDomainGapRule",
    "HighValueLowReferringDomainsRule",
    "r4_rules",
    "register_r4_rules",
]
