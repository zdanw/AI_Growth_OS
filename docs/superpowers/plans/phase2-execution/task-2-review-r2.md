# Task 2 Re-review (Round 2)

**Reviewer role:** Task-scoped gate after fix round 1  
**Prior:** `task-2-review.md` → REQUEST_CHANGES  
**Fix report:** `task-2-report.md` § Round 1  
**Artifacts:** `evidence_builder.py`, `test_evidence_builder.py`, brief, green-r1 (18 passed)  
**Date:** 2026-12-09  
**Mode:** read-only verification (no suite re-run)

---

## Checklist vs prior Important items

| # | Item | Verdict | Evidence |
| --- | --- | --- | --- |
| 1 | 84d GSC baseline + coverage | **PASS** | `baseline_window_dates` / `gsc.baseline` / `coverage.baseline` / `availability.baseline`; fingerprints include `gsc_baseline` + `coverage_baseline`; tests `test_gsc_baseline_window_*` |
| 2 | Prev LPV for R3-DROP | **PASS** | `prev_page_value_snapshot_id` + `prev_rows` (partial/unknown excluded); in manifest + `lpv_prev_rows` fingerprint; prev candidates enter GSC candidate set |
| 3 | Brand + money page categories | **PASS** | `brand.brand_name` / `brand_terms`; `money_pages[{url_identity_id,category,raw_url}]`; fingerprint-sensitive |
| 4 | GSC availability multi-dataset | **PASS** | `_gsc_multi_availability` over page/query/query_page; overall requires all complete; baseline same shape; test asserts dataset keys + overall False on missing page day |
| 5 | `input_manifest` trimmed | **PASS** | No `content` blob; versions/generations/hashes/window + `content_fingerprints` only |
| 6 | Inbound `relation_type` filter | **PASS** | `INBOUND_RELATION_TYPES={"link"}`; canonical/redirect excluded; limitations when no link edges; unit + integration tests |
| 7 | content_metrics honest gap | **PASS (parked)** | keys null; `availability.content_metrics.reason=crawl_content_not_persisted_phase1`; `limitations` names R3-CONTENT; accepted phase-1 freeze limitation |

---

## Spec / code quality

**Spec compliance:** **PASS** (within accepted content_metrics park)  
**Code quality:** **PASS**

Hard constraints from brief remain intact (no runtime `url_relations`, no invent-0, LPV stale scoped, ≤2MB fail, no T3/LLM).

---

## Residual findings

#### Critical
（无）

#### Important
（无）— Round-1 Important 项均已关闭。

#### Minor

1. **`brand_terms_extra` / 规则内 `brand_terms` 未内联进快照**  
   仅钉住 `brand_name`（及由其派生的 `brand_terms`）+ `config_version` / `diagnosis_rule_config_version` / `ruleset_version`。完整品牌并集若含 config/规则词表，历史「只读冻结 JSON」仍依赖版本解析。T3 钉规则配置 payload 时可一并内联；不阻 T2。

2. **时区日边界仍为调用方契约**（R1 Minor 遗留）  
   记录了 `sites.timezone`，窗口由传入的 `data_through_date` 日历平移；builder 内未校验「已是站点日历日」。

3. **content_metrics** — 诚实不可用（已接受 parked limitation）。

---

## Overall: **APPROVE**

Round-1 阻塞项已按报告落地；绿测日志 `task-2-green-r1.txt`（18 passed）与代码/测试一致。可进 T3。content_metrics 与品牌词表完整内联属已知/Minor，不重新开门禁。
