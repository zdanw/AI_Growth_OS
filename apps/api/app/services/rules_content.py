"""R3 — content thinness, inbound links, rankable drop (+ layer-6 placeholder).

CONTENT gates on ``availability.content_metrics`` (T2 parked unavailable →
blocked, never false-positive). LINK uses pinned ``relations.inbound`` only.
DROP uses prev vs current LPV rankable sets; LPV partial rows are excluded.
Layer 6 ``R4-LINK-EXT`` emits an explicit ``not_implemented`` placeholder —
never treat an empty layer-6 section as all-clear.
"""

from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any, MutableMapping, Sequence

from app.services.diagnosis_engine import compute_finding_identity_hash
from app.services.rules_base import DiagnosisRule, FindingSpec, RuleContext, RuleSpec

DEFAULT_GROUP_PERCENTILE = 25
DEFAULT_MIN_H2 = 2
DEFAULT_MEDIAN_COEFFICIENT = 0.5
DEFAULT_MIN_FLOOR = 2
MIN_GROUP_SAMPLE = 8

PLACEHOLDER_EXT_DETAIL = "外链诊断将在后续阶段提供（not_implemented）。"


def _threshold(ctx: RuleContext, rule_id: str, key: str, default: Any) -> Any:
    cfg = ctx.rule_config(rule_id)
    thresholds = cfg.get("thresholds") if isinstance(cfg.get("thresholds"), dict) else {}
    if key in thresholds:
        return thresholds[key]
    return default


def _percentile(values: Sequence[float], pct: float) -> float:
    """Linear-interpolation percentile; ``pct`` in 0..100."""
    if not values:
        raise ValueError("percentile requires non-empty values")
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (float(pct) / 100.0)
    lo = int(rank)
    hi = min(lo + 1, len(ordered) - 1)
    if lo == hi:
        return ordered[lo]
    frac = rank - lo
    return ordered[lo] + (ordered[hi] - ordered[lo]) * frac


def _is_rankable_lpv_row(row: dict[str, Any]) -> bool:
    status = str(row.get("status") or "").lower()
    if status in {"partial", "unknown"}:
        return False
    return True


def _lpv_rows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        r
        for r in (((snapshot.get("lpv") or {}).get("rows")) or [])
        if isinstance(r, dict) and r.get("url_identity_id") and _is_rankable_lpv_row(r)
    ]


def _prev_lpv_rows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        r
        for r in (((snapshot.get("lpv") or {}).get("prev_rows")) or [])
        if isinstance(r, dict) and r.get("url_identity_id") and _is_rankable_lpv_row(r)
    ]


def _money_category_map(snapshot: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for mp in snapshot.get("money_pages") or []:
        uid = mp.get("url_identity_id")
        if not uid:
            continue
        cat = mp.get("category")
        if isinstance(cat, str) and cat.strip():
            out[str(uid)] = cat.strip()
    return out


def _money_url_map(snapshot: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for mp in snapshot.get("money_pages") or []:
        uid = mp.get("url_identity_id")
        if uid and mp.get("raw_url"):
            out[str(uid)] = str(mp["raw_url"])
    return out


def _crawl_pages(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return list(((snapshot.get("crawl") or {}).get("pages")) or [])


def _inbound_map(snapshot: dict[str, Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in ((snapshot.get("relations") or {}).get("inbound")) or []:
        uid = row.get("url_identity_id")
        if not uid:
            continue
        out[str(uid)] = int(row.get("inbound_count") or 0)
    return out


def _group_by_category(
    uids: Sequence[str], categories: dict[str, str]
) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = defaultdict(list)
    for uid in uids:
        cat = categories.get(uid)
        if not cat:
            continue
        groups[cat].append(uid)
    return groups


def _severity_for_money_top10(
    *, snapshot: dict[str, Any], uid: str, categories: dict[str, str]
) -> str:
    if uid not in categories:
        return "medium"
    for row in _lpv_rows(snapshot):
        if str(row.get("url_identity_id")) == uid:
            rank = row.get("rank")
            if rank is not None and int(rank) <= 10:
                return "high"
            return "medium"
    return "medium"


def _coverage_missing(snapshot: dict[str, Any]) -> tuple[list[str], str | None]:
    """Collect primary-window missing_dates + a representative dataset name."""
    coverage = snapshot.get("coverage")
    if not isinstance(coverage, dict):
        return [], None
    missing: list[str] = []
    dataset: str | None = None
    for key, block in coverage.items():
        if key == "baseline" or not isinstance(block, dict):
            continue
        dates = list(block.get("missing_dates") or [])
        if not dates:
            continue
        for d in dates:
            if d not in missing:
                missing.append(str(d))
        if dataset is None:
            dataset = str(block.get("dataset") or key)
    return missing, dataset


class ThinContentRiskRule(DiagnosisRule):
    spec = RuleSpec(
        rule_id="R3-CONTENT-001",
        causal_layer=4,
        required_sources=("crawl", "LPV"),
        input_fields=(
            "crawl_urls.content_text",
            "crawl_urls.h2_count",
            "page_value_rows",
            "money_pages.category",
        ),
        query_semantics=(
            "Within same page-type group (≥8): word_count < group P25 AND "
            "h2_count < min_h2 AND rankable with LPV value ≥ group median → risk."
        ),
        time_window="latest_crawl_snapshot + current LPV head",
        threshold={
            "group_percentile": DEFAULT_GROUP_PERCENTILE,
            "min_h2": DEFAULT_MIN_H2,
        },
        threshold_config=("rules.R3-CONTENT-001.thresholds.*",),
        minimum_sample=MIN_GROUP_SAMPLE,
        data_quality_gate="lpv,crawl,content_metrics",
        severity="medium",
        evidence_schema={
            "url_identity_id": "uuid",
            "word_count": "int",
            "h2_count": "int",
            "group_type": "str",
            "group_p25": "float",
            "lpv_value": "float",
            "lpv_rank": "int|null",
        },
        finding_identity="site + R3-CONTENT-001 + page",
        suggestion_template=(
            "{url} 内容字数 {wc}/标题结构 {h2} 低于同类型页面群体水平（P25={p25}），"
            "同时承担较高商业价值：可能存在内容单薄风险。"
            "建议人工评估内容完整性并补充真实产品信息/案例（不追求凑字数）。"
        ),
        limitations=(
            "字数仅为代理指标；JS 渲染不完整导致抓取字数偏低时输出并标注 crawl 局限；"
            "LPV partial 页不参与；content_metrics 不可用时不得误报。"
        ),
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        categories = _money_category_map(ctx.snapshot)
        pages_by_uid = {
            str(p["url_identity_id"]): p
            for p in _crawl_pages(ctx.snapshot)
            if p.get("url_identity_id")
            and p.get("word_count") is not None
            and p.get("h2_count") is not None
        }
        rankable_uids = [
            str(r["url_identity_id"])
            for r in _lpv_rows(ctx.snapshot)
            if str(r["url_identity_id"]) in pages_by_uid
            and str(r["url_identity_id"]) in categories
        ]
        groups = _group_by_category(rankable_uids, categories)
        if not groups:
            return 0
        return max(len(members) for members in groups.values())

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        pct = float(
            _threshold(
                ctx,
                self.spec.rule_id,
                "group_percentile",
                DEFAULT_GROUP_PERCENTILE,
            )
        )
        min_h2 = int(_threshold(ctx, self.spec.rule_id, "min_h2", DEFAULT_MIN_H2))
        categories = _money_category_map(ctx.snapshot)
        url_map = _money_url_map(ctx.snapshot)

        pages_by_uid: dict[str, dict[str, Any]] = {}
        for p in _crawl_pages(ctx.snapshot):
            uid = p.get("url_identity_id")
            if not uid:
                continue
            if p.get("word_count") is None or p.get("h2_count") is None:
                continue
            pages_by_uid[str(uid)] = p

        lpv_by_uid = {
            str(r["url_identity_id"]): r for r in _lpv_rows(ctx.snapshot)
        }
        rankable_uids = [
            uid
            for uid in pages_by_uid
            if uid in lpv_by_uid and uid in categories
        ]
        groups = _group_by_category(rankable_uids, categories)
        out: list[FindingSpec] = []

        for group_type, members in groups.items():
            if len(members) < MIN_GROUP_SAMPLE:
                continue
            word_counts = [float(pages_by_uid[u]["word_count"]) for u in members]
            values = [float(lpv_by_uid[u].get("value") or 0) for u in members]
            group_p25 = _percentile(word_counts, pct)
            group_median_lpv = float(median(values))

            for uid in members:
                page = pages_by_uid[uid]
                wc = int(page["word_count"])
                h2 = int(page["h2_count"])
                lpv_row = lpv_by_uid[uid]
                lpv_value = float(lpv_row.get("value") or 0)
                if wc >= group_p25:
                    continue
                if h2 >= min_h2:
                    continue
                if lpv_value < group_median_lpv:
                    continue

                url = url_map.get(uid) or page.get("url") or uid
                rank = lpv_row.get("rank")
                rank_i = int(rank) if rank is not None else None
                severity = _severity_for_money_top10(
                    snapshot=ctx.snapshot, uid=uid, categories=categories
                )
                detail = (
                    f"可能存在的问题：{url} 内容字数 {wc}/标题结构 {h2} "
                    f"低于同类型页面群体水平（P25={group_p25:.0f}），"
                    f"同时承担较高商业价值：可能存在内容单薄风险。"
                    f"建议人工评估内容完整性并补充真实产品信息/案例（不追求凑字数）。"
                )
                out.append(
                    FindingSpec(
                        finding_identity_hash=compute_finding_identity_hash(
                            site_id=ctx.run.site_id,
                            rule_id=self.spec.rule_id,
                            subject=uid,
                            scope="page",
                        ),
                        rule_id=self.spec.rule_id,
                        causal_layer=self.spec.causal_layer,
                        severity=severity,
                        title="风险信号：同类型页面内容单薄",
                        detail=detail,
                        evidence={
                            "refs": ["crawl.pages", "lpv.rows", "money_pages"],
                            "url_identity_id": uid,
                            "word_count": wc,
                            "h2_count": h2,
                            "group_type": group_type,
                            "group_p25": group_p25,
                            "lpv_value": lpv_value,
                            "lpv_rank": rank_i,
                            "url": url,
                        },
                        status="open",
                    )
                )
        return out


class LowInboundLinksRule(DiagnosisRule):
    spec = RuleSpec(
        rule_id="R3-LINK-001",
        causal_layer=5,
        required_sources=("relations", "LPV"),
        input_fields=(
            "url_relation_versions",
            "relations.inbound",
            "page_value_rows",
            "money_pages.category",
        ),
        query_semantics=(
            "Pinned url_relation_version inbound degree < "
            "max(min_floor, group_median × median_coefficient) and rankable → risk."
        ),
        time_window="pinned url_relation_version",
        threshold={
            "median_coefficient": DEFAULT_MEDIAN_COEFFICIENT,
            "min_floor": DEFAULT_MIN_FLOOR,
        },
        threshold_config=("rules.R3-LINK-001.thresholds.*",),
        minimum_sample=MIN_GROUP_SAMPLE,
        data_quality_gate="lpv,relations",
        severity="medium",
        evidence_schema={
            "url_identity_id": "uuid",
            "inbound_count": "int",
            "group_median": "float",
            "url_relation_version": "int|null",
        },
        finding_identity="site + R3-LINK-001 + page",
        suggestion_template=(
            "{url} 内链入度 {n} 低于同类型中位数（{median}）：可能缺少内链支持。"
            "建议人工选择 2–3 个高相关页面添加内链，并在经验字段记录位置。"
        ),
        limitations=(
            "关系图来自一期人工/规则维护，可能不全；仅作风险信号；"
            "仅计钉版本 relation_type=link 入度；LPV partial 不参与。"
        ),
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        categories = _money_category_map(ctx.snapshot)
        rankable_uids = [
            str(r["url_identity_id"])
            for r in _lpv_rows(ctx.snapshot)
            if str(r["url_identity_id"]) in categories
        ]
        groups = _group_by_category(rankable_uids, categories)
        if not groups:
            return 0
        return max(len(members) for members in groups.values())

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        coef = float(
            _threshold(
                ctx,
                self.spec.rule_id,
                "median_coefficient",
                DEFAULT_MEDIAN_COEFFICIENT,
            )
        )
        min_floor = int(
            _threshold(ctx, self.spec.rule_id, "min_floor", DEFAULT_MIN_FLOOR)
        )
        categories = _money_category_map(ctx.snapshot)
        url_map = _money_url_map(ctx.snapshot)
        inbound = _inbound_map(ctx.snapshot)
        relation_version = (ctx.snapshot.get("relations") or {}).get(
            "url_relation_version"
        )
        lpv_by_uid = {
            str(r["url_identity_id"]): r for r in _lpv_rows(ctx.snapshot)
        }
        rankable_uids = [uid for uid in lpv_by_uid if uid in categories]
        groups = _group_by_category(rankable_uids, categories)
        out: list[FindingSpec] = []

        for _group_type, members in groups.items():
            if len(members) < MIN_GROUP_SAMPLE:
                continue
            counts = [float(inbound.get(uid, 0)) for uid in members]
            group_median = float(median(counts))
            threshold = max(float(min_floor), group_median * coef)

            for uid in members:
                n = int(inbound.get(uid, 0))
                if float(n) >= threshold:
                    continue
                url = url_map.get(uid) or uid
                severity = _severity_for_money_top10(
                    snapshot=ctx.snapshot, uid=uid, categories=categories
                )
                detail = (
                    f"可能存在的问题：{url} 内链入度 {n} 低于同类型中位数"
                    f"（{group_median:.0f}）：可能缺少内链支持。"
                    f"建议人工选择 2–3 个高相关页面添加内链，并在经验字段记录位置。"
                )
                out.append(
                    FindingSpec(
                        finding_identity_hash=compute_finding_identity_hash(
                            site_id=ctx.run.site_id,
                            rule_id=self.spec.rule_id,
                            subject=uid,
                            scope="page",
                        ),
                        rule_id=self.spec.rule_id,
                        causal_layer=self.spec.causal_layer,
                        severity=severity,
                        title="风险信号：同类型页面内链入度偏低",
                        detail=detail,
                        evidence={
                            "refs": ["relations.inbound", "lpv.rows", "money_pages"],
                            "url_identity_id": uid,
                            "inbound_count": n,
                            "group_median": group_median,
                            "url_relation_version": relation_version,
                            "url": url,
                        },
                        status="open",
                    )
                )
        return out


class RankableDropRule(DiagnosisRule):
    spec = RuleSpec(
        rule_id="R3-DROP-001",
        causal_layer=4,
        required_sources=("LPV", "coverage"),
        input_fields=(
            "lpv.prev_rows",
            "lpv.rows",
            "lpv.prev_identity_rules_version",
            "source_date_coverage",
        ),
        query_semantics=(
            "Pages rankable in previous LPV snapshot but absent from current "
            "rankable set; attribute coverage missing_dates in the drop window."
        ),
        time_window="adjacent LPV snapshots",
        threshold={},
        threshold_config=("enabled",),
        minimum_sample=1,
        data_quality_gate="lpv",
        severity="high",
        evidence_schema={
            "url_identity_id": "uuid",
            "prev_snapshot_id": "uuid",
            "prev_status": "str",
            "current_status": "str",
            "missing_dates": "list",
        },
        finding_identity="site + R3-DROP-001 + page",
        suggestion_template=(
            "{url} 从上期可排名集合掉榜：窗口内检测到 {n} 个来源日缺失（{dataset}）。"
            "建议先补齐同步再复查；若数据完整，人工检查币种/status 变更原因。"
        ),
        limitations=(
            "掉榜可能由数据缺口、币种、定义变更或真实表现变化引起；"
            "本规则仅归因到可观测证据；LPV partial 不参与；"
            "相邻快照 identity_rules_version 迁移时整规则 blocked。"
        ),
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        # Reach evaluate even when prev is missing (emit blocked there).
        prev_id = (ctx.snapshot.get("lpv") or {}).get("prev_page_value_snapshot_id")
        if not prev_id:
            return self.spec.minimum_sample
        return max(len(_prev_lpv_rows(ctx.snapshot)), self.spec.minimum_sample)

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        lpv = ctx.snapshot.get("lpv") or {}
        prev_id = lpv.get("prev_page_value_snapshot_id")
        if not prev_id:
            identity = compute_finding_identity_hash(
                site_id=ctx.run.site_id,
                rule_id=self.spec.rule_id,
                subject="prev_lpv_missing",
                scope="gate",
            )
            return [
                FindingSpec(
                    finding_identity_hash=identity,
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity="medium",
                    title="风险信号：R3-DROP-001 缺少上期 LPV 快照",
                    detail=(
                        "可能存在的问题：上一 LPV 快照不可解析，无法计算 rankable 差集；"
                        "暂不输出业务误报。"
                    ),
                    evidence={
                        "refs": ["lpv"] if isinstance(ctx.snapshot.get("lpv"), dict) else [],
                        "reason": "prev_lpv_missing",
                    },
                    status="blocked",
                    blocked_reason="prev_lpv_missing",
                )
            ]

        # 身份规则版本迁移门禁：相邻两期 identity_rules_version 不一致时，
        # url_identity_id 全量重映射，逐页差集必然全判掉榜（系统性假阳性）——
        # 整体 blocked，等下一期版本稳定的快照再评估。
        cur_ver = ctx.snapshot.get("identity_rules_version")
        prev_ver = lpv.get("prev_identity_rules_version")
        if cur_ver is not None and prev_ver is not None and str(cur_ver) != str(prev_ver):
            identity = compute_finding_identity_hash(
                site_id=ctx.run.site_id,
                rule_id=self.spec.rule_id,
                subject="identity_rules_changed",
                scope="gate",
            )
            return [
                FindingSpec(
                    finding_identity_hash=identity,
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity="medium",
                    title="风险信号：R3-DROP-001 身份规则版本迁移",
                    detail=(
                        "可能存在的问题：上期与本期 LPV 快照的 identity_rules_version "
                        f"不一致（prev={prev_ver}, cur={cur_ver}），URL 身份已重映射，"
                        "逐页掉榜差集无效；暂不输出业务误报，待下一期版本稳定的快照再评估。"
                    ),
                    evidence={
                        "refs": ["lpv"],
                        "reason": "identity_rules_changed",
                        "prev_identity_rules_version": prev_ver,
                        "identity_rules_version": cur_ver,
                    },
                    status="blocked",
                    blocked_reason="identity_rules_changed",
                )
            ]

        prev_rows = _prev_lpv_rows(ctx.snapshot)
        current_ids = {
            str(r["url_identity_id"]) for r in _lpv_rows(ctx.snapshot)
        }
        url_map = _money_url_map(ctx.snapshot)
        missing_dates, dataset = _coverage_missing(ctx.snapshot)
        dataset_label = dataset or "coverage"
        out: list[FindingSpec] = []

        for row in prev_rows:
            uid = str(row["url_identity_id"])
            if uid in current_ids:
                continue
            url = url_map.get(uid) or uid
            n = len(missing_dates)
            dates_txt = ", ".join(missing_dates[:10]) + (
                "…" if n > 10 else ""
            )
            if n:
                detail = (
                    f"可能存在的问题：{url} 从上期可排名集合掉榜：窗口内检测到 "
                    f"{n} 个来源日缺失（{dataset_label}: {dates_txt}）。"
                    f"建议先补齐同步再复查；若数据完整，人工检查币种/status 变更原因。"
                )
            else:
                detail = (
                    f"可能存在的问题：{url} 从上期可排名集合掉榜：窗口内未检测到来源日缺失。"
                    f"建议人工检查币种/status 变更或真实表现变化原因。"
                )
            out.append(
                FindingSpec(
                    finding_identity_hash=compute_finding_identity_hash(
                        site_id=ctx.run.site_id,
                        rule_id=self.spec.rule_id,
                        subject=uid,
                        scope="page",
                    ),
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity="high",
                    title="风险信号：页面从上期可排名集合掉榜",
                    detail=detail,
                    evidence={
                        "refs": ["lpv.prev_rows", "lpv.rows", "coverage"],
                        "url_identity_id": uid,
                        "prev_snapshot_id": str(prev_id),
                        "prev_status": row.get("status") or "rankable",
                        "current_status": "dropped",
                        "missing_dates": missing_dates,
                        "dataset": dataset_label,
                        "url": url,
                    },
                    status="open",
                )
            )
        return out


class ExternalLinkPlaceholderRule(DiagnosisRule):
    """Causal layer 6 placeholder — not implemented in phase 2."""

    spec = RuleSpec(
        rule_id="R4-LINK-EXT",
        causal_layer=6,
        required_sources=(),
        input_fields=(),
        query_semantics="Phase-2 does not implement external-link diagnosis.",
        time_window="n/a",
        threshold={},
        threshold_config=("enabled",),
        minimum_sample=1,
        data_quality_gate=None,
        severity="low",
        evidence_schema={"placeholder": "not_implemented"},
        finding_identity="site + R4-LINK-EXT + placeholder",
        suggestion_template=PLACEHOLDER_EXT_DETAIL,
        limitations=(
            "二期不实现外链诊断；报告仅显示 not_implemented 占位，"
            "禁止把空结果当作外链正常。"
        ),
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        return self.spec.minimum_sample

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        identity = compute_finding_identity_hash(
            site_id=ctx.run.site_id,
            rule_id=self.spec.rule_id,
            subject="external_links",
            scope="placeholder",
        )
        return [
            FindingSpec(
                finding_identity_hash=identity,
                rule_id=self.spec.rule_id,
                causal_layer=self.spec.causal_layer,
                severity="low",
                title="外链诊断 not_implemented",
                detail=PLACEHOLDER_EXT_DETAIL,
                evidence={
                    "refs": [],
                    "placeholder": "not_implemented",
                    "reason": "not_implemented",
                },
                # 字典 §4 status 只允许 6 个值；占位以 blocked 落库，blocked_reason
                # 标记 not_implemented（报告仍显示占位语义）。
                status="blocked",
                blocked_reason="not_implemented",
            )
        ]


def r3_rules() -> list[DiagnosisRule]:
    return [
        ThinContentRiskRule(),
        LowInboundLinksRule(),
        RankableDropRule(),
        ExternalLinkPlaceholderRule(),
    ]


def register_r3_rules(registry: MutableMapping[str, DiagnosisRule]) -> None:
    """Register R3 (+ layer-6 placeholder) rules onto an engine/registry mapping."""
    for rule in r3_rules():
        registry[rule.spec.rule_id] = rule


__all__ = [
    "ExternalLinkPlaceholderRule",
    "LowInboundLinksRule",
    "RankableDropRule",
    "ThinContentRiskRule",
    "r3_rules",
    "register_r3_rules",
]
