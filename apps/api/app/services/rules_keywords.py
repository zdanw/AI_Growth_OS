"""R2 — keyword cannibalization, low CTR vs own baseline, opportunity ranks.

Brand filter union: profile brand_name ∪ config brand_terms_extra ∪ rule brand_terms.
Missing brand terms → blocked(brand_terms_missing) for CTR/OPPORT (never silent-pass).
CTR baseline is own historical window only — never industry means.
"""

from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any, MutableMapping, Sequence

from app.services.diagnosis_engine import compute_finding_identity_hash
from app.services.rules_base import DiagnosisRule, FindingSpec, RuleContext, RuleSpec

DEFAULT_MIN_URL_IMPRESSIONS = 30
DEFAULT_MIN_URL_CLICKS = 3
DEFAULT_CTR_MIN_IMPRESSIONS = 100
DEFAULT_BASELINE_COEFFICIENT = 0.5
DEFAULT_BASELINE_WINDOW_DAYS = 84
DEFAULT_BASELINE_MIN_IMPRESSIONS = 30
DEFAULT_OPPORT_MIN_IMPRESSIONS = 200
OPPORT_POS_LO = 11.0
OPPORT_POS_HI = 20.0


def normalize_query(query: str | None) -> str:
    return (query or "").strip().lower()


def _threshold(ctx: RuleContext, rule_id: str, key: str, default: Any) -> Any:
    cfg = ctx.rule_config(rule_id)
    thresholds = cfg.get("thresholds") if isinstance(cfg.get("thresholds"), dict) else {}
    if key in thresholds:
        return thresholds[key]
    return default


def _query_page_rows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return list(((snapshot.get("gsc") or {}).get("query_page_aggregates")) or [])


def _baseline_query_page_rows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    baseline = ((snapshot.get("gsc") or {}).get("baseline")) or {}
    return list(baseline.get("query_page_aggregates") or [])


def _gsc_window(snapshot: dict[str, Any]) -> dict[str, Any]:
    return dict(((snapshot.get("gsc") or {}).get("window")) or {})


def _baseline_window(snapshot: dict[str, Any]) -> dict[str, Any]:
    baseline = ((snapshot.get("gsc") or {}).get("baseline")) or {}
    return dict(baseline.get("window") or {})


def collect_brand_terms(ctx: RuleContext, rule_id: str) -> list[str]:
    """Union of snapshot brand + config brand_terms_extra + rule brand_terms (lowered)."""
    seen: set[str] = set()
    out: list[str] = []

    def _add(raw: Any) -> None:
        if not isinstance(raw, str):
            return
        term = raw.strip().lower()
        if term and term not in seen:
            seen.add(term)
            out.append(term)

    brand = ctx.snapshot.get("brand") or {}
    _add(brand.get("brand_name"))
    for t in brand.get("brand_terms") or []:
        _add(t)

    for t in (ctx.config_json or {}).get("brand_terms_extra") or []:
        _add(t)

    rule_cfg = ctx.rule_config(rule_id)
    for t in rule_cfg.get("brand_terms") or []:
        _add(t)

    return out


def brand_terms_missing(ctx: RuleContext, rule_id: str) -> bool:
    return len(collect_brand_terms(ctx, rule_id)) == 0


def is_brand_query(query: str, brand_terms: Sequence[str]) -> bool:
    q = normalize_query(query)
    if not q or not brand_terms:
        return False
    return any(term in q for term in brand_terms)


def _ctr(clicks: int, impressions: int) -> float | None:
    if impressions <= 0:
        return None
    return float(clicks) / float(impressions)


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _lpv_rank(snapshot: dict[str, Any], url_identity_id: str) -> int | None:
    rows = ((snapshot.get("lpv") or {}).get("rows")) or []
    for row in rows:
        if str(row.get("url_identity_id")) == str(url_identity_id):
            rank = row.get("rank")
            return int(rank) if rank is not None else None
    return None


def _money_page_ids(snapshot: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for mp in snapshot.get("money_pages") or []:
        uid = mp.get("url_identity_id")
        if uid:
            out.add(str(uid))
    return out


def _blocked_brand_missing(ctx: RuleContext, rule: DiagnosisRule) -> FindingSpec:
    identity = compute_finding_identity_hash(
        site_id=ctx.run.site_id,
        rule_id=rule.spec.rule_id,
        subject="brand_terms_missing",
        scope="gate",
    )
    return FindingSpec(
        finding_identity_hash=identity,
        rule_id=rule.spec.rule_id,
        causal_layer=rule.spec.causal_layer,
        severity="medium",
        title=f"风险信号：{rule.spec.rule_id} 品牌词缺失",
        detail=(
            "可能存在的问题：品牌词并集为空（brand_name / brand_terms_extra / "
            "规则 brand_terms 均缺失），无法安全过滤品牌查询；暂不输出业务误报。"
        ),
        evidence={
            "refs": ["brand"] if isinstance(ctx.snapshot.get("brand"), dict) else [],
            "reason": "brand_terms_missing",
        },
        status="blocked",
        blocked_reason="brand_terms_missing",
    )


def _group_by_normalized_query(
    rows: Sequence[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        nq = normalize_query(row.get("query"))
        if not nq:
            continue
        groups[nq].append(row)
    return groups


def _primary_url_row(rows: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """主 URL = 同 query 下 impressions 最高的 URL 行。"""
    if not rows:
        return None
    return max(rows, key=lambda r: (int(r.get("impressions") or 0), str(r.get("url_identity_id"))))


def _baseline_ctr_for(
    *,
    baseline_rows: Sequence[dict[str, Any]],
    query: str,
    url_identity_id: str,
) -> tuple[float | None, int]:
    """Own-history CTR for query+url in baseline window.

    When multiple baseline rows match (should be rare after aggregation), use the
    median of per-row CTRs — still never an industry mean.
    """
    nq = normalize_query(query)
    ctrs: list[float] = []
    total_imps = 0
    for row in baseline_rows:
        if normalize_query(row.get("query")) != nq:
            continue
        if str(row.get("url_identity_id")) != str(url_identity_id):
            continue
        imps = int(row.get("impressions") or 0)
        clicks = int(row.get("clicks") or 0)
        total_imps += imps
        c = _ctr(clicks, imps)
        if c is not None:
            ctrs.append(c)
    if not ctrs:
        return None, total_imps
    if len(ctrs) == 1:
        return ctrs[0], total_imps
    return float(median(ctrs)), total_imps


class QueryMultiUrlRule(DiagnosisRule):
    spec = RuleSpec(
        rule_id="R2-CANNIB-001",
        causal_layer=2,
        required_sources=("gsc",),
        input_fields=(
            "gsc_query_page_daily.query",
            "gsc_query_page_daily.url_identity_id",
            "gsc_query_page_daily.clicks",
            "gsc_query_page_daily.impressions",
            "gsc_query_page_daily.position",
        ),
        query_semantics=(
            "Normalize query (lower/trim); same query with ≥2 URLs each meeting "
            "min_url_impressions and min_url_clicks → cannibalization risk group."
        ),
        time_window="28d",
        threshold={
            "min_url_impressions": DEFAULT_MIN_URL_IMPRESSIONS,
            "min_url_clicks": DEFAULT_MIN_URL_CLICKS,
        },
        threshold_config=("rules.R2-CANNIB-001.thresholds.*",),
        minimum_sample=2,
        data_quality_gate="gsc",
        severity="medium",
        evidence_schema={
            "query": "str",
            "urls": "list[{url_identity_id,clicks,impressions,avg_position}]",
            "window": "dict",
        },
        finding_identity="site + R2-CANNIB-001 + query(归并后)",
        suggestion_template=(
            "搜索词 {query} 由 {n} 个页面竞争（{urls}）：可能存在关键词内耗。"
            "建议人工判断合并、重定向或重新定位方向，并记录决策。"
        ),
        limitations=(
            "多 URL 同现不必然是内耗（如列表页+详情页合理共存）；"
            "仅输出风险信号，处置由人工决定。"
        ),
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        return len(_query_page_rows(ctx.snapshot))

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        min_imps = int(
            _threshold(
                ctx,
                self.spec.rule_id,
                "min_url_impressions",
                DEFAULT_MIN_URL_IMPRESSIONS,
            )
        )
        min_clicks = int(
            _threshold(
                ctx, self.spec.rule_id, "min_url_clicks", DEFAULT_MIN_URL_CLICKS
            )
        )
        money_ids = _money_page_ids(ctx.snapshot)
        window = _gsc_window(ctx.snapshot)
        groups = _group_by_normalized_query(_query_page_rows(ctx.snapshot))
        out: list[FindingSpec] = []

        for nq, rows in groups.items():
            # Collapse duplicate url_identity_id after query normalize.
            by_url: dict[str, dict[str, Any]] = {}
            for row in rows:
                uid = row.get("url_identity_id")
                if not uid:
                    continue
                key = str(uid)
                prev = by_url.get(key)
                if prev is None:
                    by_url[key] = {
                        "url_identity_id": key,
                        "clicks": int(row.get("clicks") or 0),
                        "impressions": int(row.get("impressions") or 0),
                        "avg_position": row.get("avg_position"),
                    }
                else:
                    prev["clicks"] += int(row.get("clicks") or 0)
                    prev["impressions"] += int(row.get("impressions") or 0)

            competitors = [
                u
                for u in by_url.values()
                if int(u["impressions"]) >= min_imps and int(u["clicks"]) >= min_clicks
            ]
            if len(competitors) < 2:
                continue

            has_top10_money = False
            for u in competitors:
                if u["url_identity_id"] in money_ids:
                    rank = _lpv_rank(ctx.snapshot, u["url_identity_id"])
                    if rank is not None and rank <= 10:
                        has_top10_money = True
                        break
            severity = "high" if has_top10_money else "medium"
            url_bits = ", ".join(u["url_identity_id"][:8] for u in competitors)
            n = len(competitors)
            detail = (
                f"可能存在的问题：搜索词 {nq} 由 {n} 个页面竞争（{url_bits}）："
                f"可能存在关键词内耗。建议人工判断合并、重定向或重新定位方向，并记录决策。"
            )
            out.append(
                FindingSpec(
                    finding_identity_hash=compute_finding_identity_hash(
                        site_id=ctx.run.site_id,
                        rule_id=self.spec.rule_id,
                        subject=nq,
                        scope="query",
                    ),
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity=severity,
                    title=f"风险信号：搜索词「{nq}」多页竞争",
                    detail=detail,
                    evidence={
                        "refs": ["gsc.query_page_aggregates"],
                        "query": nq,
                        "urls": competitors,
                        "window": window,
                    },
                    status="open",
                )
            )
        return out


class LowCtrVsOwnBaselineRule(DiagnosisRule):
    spec = RuleSpec(
        rule_id="R2-CTR-001",
        causal_layer=3,
        required_sources=("gsc",),
        input_fields=(
            "gsc_query_page_daily.query",
            "gsc_query_page_daily.url_identity_id",
            "gsc_query_page_daily.clicks",
            "gsc_query_page_daily.impressions",
            "gsc_query_page_daily.position",
            "gsc_query_page_daily.baseline",
        ),
        query_semantics=(
            "Normalize query, drop brand queries; for query+primary URL, "
            "impressions ≥ min_impressions and CTR < own baseline CTR × coefficient. "
            "Baseline = own historical CTR (median if multiple rows); never industry mean."
        ),
        time_window="28d_primary_84d_baseline",
        threshold={
            "min_impressions": DEFAULT_CTR_MIN_IMPRESSIONS,
            "baseline_coefficient": DEFAULT_BASELINE_COEFFICIENT,
            "baseline_window_days": DEFAULT_BASELINE_WINDOW_DAYS,
        },
        threshold_config=(
            "rules.R2-CTR-001.thresholds.*",
            "brand_terms_extra",
        ),
        minimum_sample=DEFAULT_BASELINE_MIN_IMPRESSIONS,
        data_quality_gate="gsc,baseline",
        severity="medium",
        evidence_schema={
            "query": "str",
            "url_identity_id": "uuid",
            "impressions": "int",
            "ctr": "float",
            "baseline_ctr": "float",
            "baseline_window": "dict",
            "is_brand": "bool",
        },
        finding_identity="site + R2-CTR-001 + query+page",
        suggestion_template=(
            "{query} 本期 CTR {ctr} 低于自身历史基线 {baseline}："
            "可能存在标题/摘要与搜索意图不匹配。"
            "建议人工核对 SERP 实际形态与价格意图满足度。"
        ),
        limitations=(
            "基线不足/品牌词/意图型 SERP（如纯图片结果）不计入；无基线新 query 不触发；"
            "禁止使用行业均值 CTR。"
        ),
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        if brand_terms_missing(ctx, self.spec.rule_id):
            # Let evaluate emit blocked; engine sample gate must not preempt.
            return self.spec.minimum_sample
        brand_terms = collect_brand_terms(ctx, self.spec.rule_id)
        min_imps = int(
            _threshold(
                ctx, self.spec.rule_id, "min_impressions", DEFAULT_CTR_MIN_IMPRESSIONS
            )
        )
        baseline_rows = _baseline_query_page_rows(ctx.snapshot)
        best = 0
        groups = _group_by_normalized_query(_query_page_rows(ctx.snapshot))
        for nq, rows in groups.items():
            if is_brand_query(nq, brand_terms):
                continue
            primary = _primary_url_row(rows)
            if primary is None:
                continue
            imps = int(primary.get("impressions") or 0)
            if imps < min_imps:
                continue
            _ctr_b, base_imps = _baseline_ctr_for(
                baseline_rows=baseline_rows,
                query=nq,
                url_identity_id=str(primary.get("url_identity_id")),
            )
            best = max(best, base_imps)
        return best

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        if brand_terms_missing(ctx, self.spec.rule_id):
            return [_blocked_brand_missing(ctx, self)]

        brand_terms = collect_brand_terms(ctx, self.spec.rule_id)
        min_imps = int(
            _threshold(
                ctx, self.spec.rule_id, "min_impressions", DEFAULT_CTR_MIN_IMPRESSIONS
            )
        )
        coef = float(
            _threshold(
                ctx,
                self.spec.rule_id,
                "baseline_coefficient",
                DEFAULT_BASELINE_COEFFICIENT,
            )
        )
        baseline_rows = _baseline_query_page_rows(ctx.snapshot)
        bwin = _baseline_window(ctx.snapshot)
        out: list[FindingSpec] = []

        groups = _group_by_normalized_query(_query_page_rows(ctx.snapshot))
        for nq, rows in groups.items():
            if is_brand_query(nq, brand_terms):
                continue
            primary = _primary_url_row(rows)
            if primary is None:
                continue
            uid = str(primary.get("url_identity_id"))
            imps = int(primary.get("impressions") or 0)
            clicks = int(primary.get("clicks") or 0)
            if imps < min_imps:
                continue
            ctr = _ctr(clicks, imps)
            if ctr is None:
                continue
            baseline_ctr, base_imps = _baseline_ctr_for(
                baseline_rows=baseline_rows, query=nq, url_identity_id=uid
            )
            if baseline_ctr is None or base_imps < DEFAULT_BASELINE_MIN_IMPRESSIONS:
                continue
            if ctr >= baseline_ctr * coef:
                continue

            pos = _as_float(primary.get("avg_position"))
            if pos is not None and pos <= 10 and imps >= 1000:
                severity = "high"
            else:
                severity = "medium"

            detail = (
                f"可能存在的问题：{nq} 本期 CTR {ctr:.4f} 低于自身历史基线 "
                f"{baseline_ctr:.4f}：可能存在标题/摘要与搜索意图不匹配。"
                f"建议人工核对 SERP 实际形态与价格意图满足度。"
            )
            out.append(
                FindingSpec(
                    finding_identity_hash=compute_finding_identity_hash(
                        site_id=ctx.run.site_id,
                        rule_id=self.spec.rule_id,
                        subject=f"{nq}|{uid}",
                        scope="query_page",
                    ),
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity=severity,
                    title=f"风险信号：搜索词「{nq}」CTR 低于自身基线",
                    detail=detail,
                    evidence={
                        "refs": [
                            "gsc.query_page_aggregates",
                            "gsc.baseline.query_page_aggregates",
                        ],
                        "query": nq,
                        "url_identity_id": uid,
                        "impressions": imps,
                        "ctr": ctr,
                        "baseline_ctr": baseline_ctr,
                        "baseline_window": bwin,
                        "is_brand": False,
                    },
                    status="open",
                )
            )
        return out


class RankOpportunityRule(DiagnosisRule):
    spec = RuleSpec(
        rule_id="R2-OPPORT-001",
        causal_layer=3,
        required_sources=("gsc",),
        input_fields=(
            "gsc_query_page_daily.query",
            "gsc_query_page_daily.url_identity_id",
            "gsc_query_page_daily.impressions",
            "gsc_query_page_daily.position",
        ),
        query_semantics=(
            "Normalize query, drop brand queries; weighted avg position in [11,20] "
            "and impressions ≥ min_impressions → opportunity list."
        ),
        time_window="28d",
        threshold={"min_impressions": DEFAULT_OPPORT_MIN_IMPRESSIONS},
        threshold_config=("rules.R2-OPPORT-001.thresholds.*",),
        minimum_sample=1,
        data_quality_gate="gsc",
        severity="medium",
        evidence_schema={
            "query": "str",
            "url_identity_id": "uuid",
            "avg_position": "float",
            "impressions": "int",
        },
        finding_identity="site + R2-OPPORT-001 + query+page",
        suggestion_template=(
            "{query} 当前排名 {pos}（11–20 机会位）：优先排查上层问题后，"
            "可评估内容增强与内链支持。"
        ),
        limitations="机会位≠保证进首页；上层因果链未清时不建议直接投入。",
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        if brand_terms_missing(ctx, self.spec.rule_id):
            return self.spec.minimum_sample
        return len(_query_page_rows(ctx.snapshot)) or 0

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        if brand_terms_missing(ctx, self.spec.rule_id):
            return [_blocked_brand_missing(ctx, self)]

        brand_terms = collect_brand_terms(ctx, self.spec.rule_id)
        min_imps = int(
            _threshold(
                ctx,
                self.spec.rule_id,
                "min_impressions",
                DEFAULT_OPPORT_MIN_IMPRESSIONS,
            )
        )
        out: list[FindingSpec] = []
        groups = _group_by_normalized_query(_query_page_rows(ctx.snapshot))
        for nq, rows in groups.items():
            if is_brand_query(nq, brand_terms):
                continue
            # Emit per query+page row that lands in the band.
            for row in rows:
                uid = row.get("url_identity_id")
                if not uid:
                    continue
                imps = int(row.get("impressions") or 0)
                if imps < min_imps:
                    continue
                pos = _as_float(row.get("avg_position"))
                if pos is None or pos < OPPORT_POS_LO or pos > OPPORT_POS_HI:
                    continue
                uid_s = str(uid)
                detail = (
                    f"可能存在的问题：{nq} 当前排名 {pos:.1f}（11–20 机会位）："
                    f"优先排查上层问题后，可评估内容增强与内链支持。"
                )
                out.append(
                    FindingSpec(
                        finding_identity_hash=compute_finding_identity_hash(
                            site_id=ctx.run.site_id,
                            rule_id=self.spec.rule_id,
                            subject=f"{nq}|{uid_s}",
                            scope="query_page",
                        ),
                        rule_id=self.spec.rule_id,
                        causal_layer=self.spec.causal_layer,
                        severity="medium",
                        title=f"风险信号：搜索词「{nq}」处于 11–20 机会位",
                        detail=detail,
                        evidence={
                            "refs": ["gsc.query_page_aggregates"],
                            "query": nq,
                            "url_identity_id": uid_s,
                            "avg_position": pos,
                            "impressions": imps,
                        },
                        status="open",
                    )
                )
        return out


def r2_rules() -> list[DiagnosisRule]:
    return [
        QueryMultiUrlRule(),
        LowCtrVsOwnBaselineRule(),
        RankOpportunityRule(),
    ]


def register_r2_rules(registry: MutableMapping[str, DiagnosisRule]) -> None:
    """Register R2 rules onto an engine/registry mapping by rule_id."""
    for rule in r2_rules():
        registry[rule.spec.rule_id] = rule


__all__ = [
    "LowCtrVsOwnBaselineRule",
    "QueryMultiUrlRule",
    "RankOpportunityRule",
    "brand_terms_missing",
    "collect_brand_terms",
    "is_brand_query",
    "normalize_query",
    "r2_rules",
    "register_r2_rules",
]
