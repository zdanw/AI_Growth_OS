"""R1 — technical reachability rules (causal layer 1).

Maps phase-1 crawl_urls status/error to mapped_class per AI_DIAGNOSIS_RULES.
「无 crawl 数据」≠「页面不可达」：crawl gate blocks the rule; never emit unreachable.
"""

from __future__ import annotations

import logging
from typing import Any, MutableMapping, Sequence

from app.services.diagnosis_engine import compute_finding_identity_hash
from app.services.rules_base import DiagnosisRule, FindingSpec, RuleContext, RuleSpec

log = logging.getLogger("app.services.rules_tech")

POLICY_SKIP_ERRORS = frozenset(
    {
        "off_host",
        "unsupported_scheme",
        "infinite_param_trap",
        "duplicate_normalized",
    }
)
HTTP_CLIENT_SKIP_ERRORS = frozenset({"too_large", "non_html"})
FETCH_FAIL_ERRORS = frozenset({"dns_error", "fetch_error"})

# mapped_class values that R1-TECH-001 emits as open findings
R001_FINDING_CLASSES = frozenset(
    {
        "robots_blocked",
        "ssrf_blocked",
        "policy_skipped",
        "http_client_skipped",
        "crawl_fetch_failed",
    }
)

DEFAULT_MIN_IMPRESSIONS = 50
DEFAULT_GAP_TOLERANCE_DAYS = 0


def map_crawl_terminal(status: str | None, error: str | None) -> str:
    """Authoritative R1 ↔ crawler mapping (conflict order frozen)."""
    err = error or ""
    st = status or ""

    if err == "ssrf_blocked":
        return "ssrf_blocked"
    if st == "skipped" and err == "robots":
        return "robots_blocked"
    if st == "skipped" and err in POLICY_SKIP_ERRORS:
        return "policy_skipped"
    if st == "skipped" and (
        err in HTTP_CLIENT_SKIP_ERRORS or err.startswith("http_")
    ):
        return "http_client_skipped"
    if st == "fetched":
        return "fetched_ok"
    if st == "failed" and (err in FETCH_FAIL_ERRORS or err != "ssrf_blocked"):
        if err and err not in FETCH_FAIL_ERRORS and err != "ssrf_blocked":
            log.warning(
                "diagnosis.crawl_error_unmapped status=%s error=%s", st, err
            )
        return "crawl_fetch_failed"
    if st == "failed":
        return "crawl_fetch_failed"

    # Unrecognized combo → crawl_fetch_failed + audit
    log.warning("diagnosis.crawl_error_unmapped status=%s error=%s", st, err)
    return "crawl_fetch_failed"


def _crawl_url_id(page: dict[str, Any]) -> str | None:
    raw = page.get("crawl_url_id") or page.get("id")
    return str(raw) if raw is not None else None


def _threshold(ctx: RuleContext, rule_id: str, key: str, default: Any) -> Any:
    cfg = ctx.rule_config(rule_id)
    thresholds = cfg.get("thresholds") if isinstance(cfg.get("thresholds"), dict) else {}
    if key in thresholds:
        return thresholds[key]
    return default


def _lpv_rank(snapshot: dict[str, Any], url_identity_id: str) -> int | None:
    rows = ((snapshot.get("lpv") or {}).get("rows")) or []
    for row in rows:
        if str(row.get("url_identity_id")) == str(url_identity_id):
            rank = row.get("rank")
            return int(rank) if rank is not None else None
    return None


def _impressions_for(snapshot: dict[str, Any], url_identity_id: str) -> int | None:
    aggs = ((snapshot.get("gsc") or {}).get("page_aggregates")) or []
    for row in aggs:
        if str(row.get("url_identity_id")) == str(url_identity_id):
            imps = row.get("impressions")
            if imps is None:
                return None
            return int(imps)
    return None


def _crawled_identity_ids(snapshot: dict[str, Any]) -> set[str]:
    pages = ((snapshot.get("crawl") or {}).get("pages")) or []
    out: set[str] = set()
    for page in pages:
        uid = page.get("url_identity_id")
        if uid:
            out.add(str(uid))
    return out


class MoneyPageCrawlFailedRule(DiagnosisRule):
    spec = RuleSpec(
        rule_id="R1-TECH-001",
        causal_layer=1,
        required_sources=("crawl",),
        input_fields=(
            "crawl_urls.status",
            "crawl_urls.error",
            "crawl_urls.http_status",
            "crawl_urls.fetched_at",
            "money_pages.url_identity_id",
        ),
        query_semantics=(
            "Map each money-page crawl_urls row in the latest crawl job via "
            "R1↔crawler mapped_class; emit finding for failure/skip classes."
        ),
        time_window="latest_crawl_job",
        threshold={},
        threshold_config=("enabled",),
        minimum_sample=1,
        data_quality_gate="crawl",
        severity="medium",
        evidence_schema={
            "crawl_url_id": "uuid",
            "status": "str",
            "error": "str|null",
            "http_status": "int|null",
            "fetched_at": "str|null",
            "mapped_class": "str",
        },
        finding_identity="site + R1-TECH-001 + page(url_identity_id) + mapped_class",
        suggestion_template=(
            "页面 {url} 最近抓取结果为 {mapped_class}（status={status}, error={error}）："
            "请人工确认可达性、robots 与服务器日志；记录排查结论到经验字段。"
        ),
        limitations=(
            "一期无法区分「任务/网络失败」与「页面真实不可达」——二者均归入 "
            "crawl_fetch_failed；禁止把 skipped/robots/ssrf 与 fetch 失败混报为同一 "
            "finding_identity；无 crawl 数据≠页面不可达。"
        ),
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        pages = ((ctx.snapshot.get("crawl") or {}).get("pages")) or []
        return len([p for p in pages if p.get("url_identity_id")])

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        pages = ((ctx.snapshot.get("crawl") or {}).get("pages")) or []
        out: list[FindingSpec] = []
        for page in pages:
            uid = page.get("url_identity_id")
            if not uid:
                continue
            mapped = map_crawl_terminal(page.get("status"), page.get("error"))
            if mapped not in R001_FINDING_CLASSES:
                continue
            crawl_id = _crawl_url_id(page)
            rank = _lpv_rank(ctx.snapshot, str(uid))
            if mapped == "policy_skipped":
                severity = "low"
            elif rank is not None and rank <= 10:
                severity = "high"
            else:
                severity = "medium"
            url = page.get("url") or str(uid)
            status = page.get("status")
            error = page.get("error")
            detail = (
                f"可能存在的问题：页面 {url} 最近抓取结果为 {mapped}"
                f"（status={status}, error={error}）。"
                f"请人工确认可达性、robots 与服务器日志；记录排查结论到经验字段。"
            )
            out.append(
                FindingSpec(
                    finding_identity_hash=compute_finding_identity_hash(
                        site_id=ctx.run.site_id,
                        rule_id=self.spec.rule_id,
                        subject=str(uid),
                        scope=mapped,
                    ),
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity=severity,
                    title=f"风险信号：money page 抓取终态为 {mapped}",
                    detail=detail,
                    evidence={
                        "refs": ["crawl.pages"],
                        "crawl_url_id": crawl_id,
                        "status": status,
                        "error": error,
                        "http_status": page.get("http_status"),
                        "fetched_at": page.get("fetched_at"),
                        "mapped_class": mapped,
                        "url_identity_id": str(uid),
                        "url": url,
                    },
                    status="open",
                )
            )
        return out


class MoneyPageNeverCrawledRule(DiagnosisRule):
    spec = RuleSpec(
        rule_id="R1-TECH-002",
        causal_layer=1,
        required_sources=("crawl", "gsc"),
        input_fields=("crawl_urls", "gsc_page_daily.impressions"),
        query_semantics=(
            "Money pages with GSC impressions ≥ min_impressions but no crawl_urls "
            "row in the relevant job; never equate to unreachable."
        ),
        time_window="28d",
        threshold={"min_impressions": DEFAULT_MIN_IMPRESSIONS},
        threshold_config=("rules.R1-TECH-002.thresholds.min_impressions",),
        minimum_sample=1,
        data_quality_gate="crawl,gsc",
        severity="medium",
        evidence_schema={
            "url_identity_id": "uuid",
            "impressions_28d": "int",
            "gsc_rows_ref": "str",
        },
        finding_identity="site + R1-TECH-002 + page",
        suggestion_template=(
            "页面 {url} 在 GSC 有 {impressions} 次展示但从未被系统抓取："
            "建议人工检查该页可访问性并确认爬虫配置覆盖。"
        ),
        limitations=(
            "「未爬取」仅表示系统侧无数据，不代表页面不可达；不可与 R1-TECH-001 混淆。"
        ),
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        # Candidates = money pages with GSC rows (filter crawl presence in evaluate).
        money = ctx.snapshot.get("money_pages") or []
        n = 0
        for mp in money:
            uid = mp.get("url_identity_id")
            if not uid:
                continue
            if _impressions_for(ctx.snapshot, str(uid)) is not None:
                n += 1
        return n

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        min_imps = int(
            _threshold(
                ctx, self.spec.rule_id, "min_impressions", DEFAULT_MIN_IMPRESSIONS
            )
        )
        money = ctx.snapshot.get("money_pages") or []
        crawled = _crawled_identity_ids(ctx.snapshot)
        out: list[FindingSpec] = []
        for mp in money:
            uid = mp.get("url_identity_id")
            if not uid or str(uid) in crawled:
                continue
            imps = _impressions_for(ctx.snapshot, str(uid))
            if imps is None or imps < min_imps:
                continue
            url = mp.get("raw_url") or str(uid)
            detail = (
                f"可能存在的问题：页面 {url} 在 GSC 有 {imps} 次展示但从未被系统抓取："
                f"建议人工检查该页可访问性并确认爬虫配置覆盖。"
            )
            out.append(
                FindingSpec(
                    finding_identity_hash=compute_finding_identity_hash(
                        site_id=ctx.run.site_id,
                        rule_id=self.spec.rule_id,
                        subject=str(uid),
                        scope="page",
                    ),
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity="medium",
                    title="风险信号：money page 有 GSC 展示但从未被抓取",
                    detail=detail,
                    evidence={
                        "refs": ["gsc.page_aggregates", "money_pages"],
                        "url_identity_id": str(uid),
                        "impressions_28d": imps,
                        "gsc_rows_ref": "gsc.page_aggregates",
                        "url": url,
                    },
                    status="open",
                )
            )
        return out


class CoverageGapRule(DiagnosisRule):
    spec = RuleSpec(
        rule_id="R1-TECH-003",
        causal_layer=1,
        required_sources=("coverage",),
        input_fields=("source_date_coverage",),
        query_semantics=(
            "Report datasets whose primary-window missing_dates exceed "
            "gap_tolerance_days; empty coverage table → blocked."
        ),
        time_window="28d",
        threshold={"gap_tolerance_days": DEFAULT_GAP_TOLERANCE_DAYS},
        threshold_config=("rules.R1-TECH-003.thresholds.gap_tolerance_days",),
        minimum_sample=1,
        data_quality_gate=None,
        severity="medium",
        evidence_schema={
            "dataset": "str",
            "missing_dates": "list",
            "coverage_generation": "int|null",
        },
        finding_identity="site + R1-TECH-003 + dataset",
        suggestion_template=(
            "{dataset} 在窗口内缺失 {n} 个日期（{dates}）：建议先补齐同步（Sync Jobs）"
            "再解读本期诊断；缺失≠零，相关指标不参与计算。"
        ),
        limitations="仅报告数据可用性，不对业务原因下结论。",
    )

    def candidate_count(self, ctx: RuleContext) -> int:
        coverage = ctx.snapshot.get("coverage")
        if not isinstance(coverage, dict) or not coverage:
            # Empty coverage handled in evaluate as blocked; treat as sample-ok
            # so engine reaches evaluate (gate is None).
            return self.spec.minimum_sample
        # Count primary dataset blocks (skip nested baseline).
        return sum(
            1
            for k, v in coverage.items()
            if k != "baseline" and isinstance(v, dict)
        ) or self.spec.minimum_sample

    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        coverage = ctx.snapshot.get("coverage")
        if not isinstance(coverage, dict) or not coverage:
            identity = compute_finding_identity_hash(
                site_id=ctx.run.site_id,
                rule_id=self.spec.rule_id,
                subject="coverage_empty",
                scope="gate",
            )
            return [
                FindingSpec(
                    finding_identity_hash=identity,
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity="medium",
                    title="风险信号：R1-TECH-003 覆盖表无数据",
                    detail=(
                        "可能存在的问题：source_date_coverage 完全无行，"
                        "无法评估缺日；暂不输出业务误报。"
                    ),
                    evidence={"refs": [], "gate": "coverage", "reason": "coverage_empty"},
                    status="blocked",
                    blocked_reason="coverage_empty",
                )
            ]

        tolerance = int(
            _threshold(
                ctx,
                self.spec.rule_id,
                "gap_tolerance_days",
                DEFAULT_GAP_TOLERANCE_DAYS,
            )
        )
        gsc_avail = ((ctx.snapshot.get("availability") or {}).get("gsc")) or {}
        ranking_blocked = gsc_avail.get("available") is False

        out: list[FindingSpec] = []
        for key, block in coverage.items():
            if key == "baseline" or not isinstance(block, dict):
                continue
            missing = list(block.get("missing_dates") or [])
            if len(missing) <= tolerance:
                continue
            dataset = str(block.get("dataset") or key)
            n = len(missing)
            dates = ", ".join(missing[:10]) + ("…" if n > 10 else "")
            # 缺日导致主榜不可排名 → high；仅局部缺日 → medium
            severity = "high" if ranking_blocked else "medium"
            ref = f"coverage.{key}"
            detail = (
                f"可能存在的问题：{dataset} 在窗口内缺失 {n} 个日期（{dates}）："
                f"建议先补齐同步（Sync Jobs）再解读本期诊断；缺失≠零，相关指标不参与计算。"
            )
            out.append(
                FindingSpec(
                    finding_identity_hash=compute_finding_identity_hash(
                        site_id=ctx.run.site_id,
                        rule_id=self.spec.rule_id,
                        subject=dataset,
                        scope="dataset",
                    ),
                    rule_id=self.spec.rule_id,
                    causal_layer=self.spec.causal_layer,
                    severity=severity,
                    title=f"风险信号：{dataset} 覆盖缺日",
                    detail=detail,
                    evidence={
                        "refs": [ref] if _path_exists(ctx.snapshot, ref) else ["coverage"],
                        "dataset": dataset,
                        "missing_dates": missing,
                        "coverage_generation": block.get("max_generation"),
                    },
                    status="open",
                )
            )
        return out


def _path_exists(snapshot: dict[str, Any], path: str) -> bool:
    cur: Any = snapshot
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False
        cur = cur[part]
    return True


def r1_rules() -> list[DiagnosisRule]:
    return [
        MoneyPageCrawlFailedRule(),
        MoneyPageNeverCrawledRule(),
        CoverageGapRule(),
    ]


def register_r1_rules(registry: MutableMapping[str, DiagnosisRule]) -> None:
    """Register R1 rules onto an engine/registry mapping by rule_id."""
    for rule in r1_rules():
        registry[rule.spec.rule_id] = rule


__all__ = [
    "CoverageGapRule",
    "MoneyPageCrawlFailedRule",
    "MoneyPageNeverCrawledRule",
    "map_crawl_terminal",
    "r1_rules",
    "register_r1_rules",
]
