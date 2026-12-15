# Task 7 Review: R2 关键词内耗与 CTR

**Reviewer role:** Task-scoped gate (not merge review)  
**Base:** WORKING_TREE vs `HEAD`（uncommitted）  
**Artifacts reviewed:** `task-7-brief.md`, `task-7-report.md`, `AI_DIAGNOSIS_RULES.md`（全部 R2-* + 品牌词契约）, `rules_keywords.py`, `test_rules_keywords.py`  
**Date:** 2026-12-09  
**Tests re-run:** `tests/test_rules_keywords.py` → **12 passed, 1 skipped**（PG DB 夹具；本机 5433 不可达时 skip，与报告一致）

---

## Gate flags（brief 点名）

| Flag | Result |
| --- | --- |
| industry mean used | **CLEAR** — 基线仅 `gsc.baseline.query_page_aggregates` 自身 CTR（多行取 median）；证据无 `industry_*`；有 `test_r2_ctr_never_uses_industry_mean_field` |
| brand_terms_missing not blocked | **CLEAR** — CTR/OPPORT 并集为空 → `blocked(brand_terms_missing)`；CANNIB 不要求品牌门；有专测 |
| hit/miss fixtures missing | **CLEAR** — CANNIB / CTR / OPPORT 各 hit+miss；品牌过滤 + missing blocked；阈值变更 +（需 PG）config version |

---

## 1. Spec compliance: **PASS**

R2-CANNIB-001 / R2-CTR-001 / R2-OPPORT-001 与品牌并集（`brand_name` ∪ `brand_terms_extra` ∪ 规则 `brand_terms`）、query 归并、最低展示/点击、自身基线×coefficient、机会位 [11,20] 对齐；`register_r2_rules` + `DiagnosisEngine(rules=r2_rules())`；无 R3/LLM。

### Findings

#### Critical
（无）

#### Important
（无）

#### Minor

1. **`baseline_window_days` 在 thresholds 声明但 evaluate 未读** — 窗口信任 snapshot baseline；改配置天数 alone 不重切证据（架构可接受；若要配置即时生效需后续接窗口重建）。  
2. **OPPORT/CTR 归并后同 URL 多行未像 CANNIB 那样聚合** — 依赖 T2 预聚合；极端重复行可能选错主 URL/重复机会位。  
3. **生产装载点**：仅有 `register_r2_rules` API + 单测注入（同 T6 分期，本任务可接受）。

---

## 2. Code quality: **PASS**

品牌缺失时 `candidate_count` 抬到 `minimum_sample` 以免引擎抢先 `insufficient_data`；证据 refs 可解析；措辞为「风险信号 / 可能存在的问题」；阈值走 `rule_config`。

### Strengths

- 禁行业均值有显式守卫测。  
- 品牌 missing → blocked 专测；仅 `brand_terms_extra` 亦可执行。  
- CANNIB Top10 money → high；CTR 排名≤10 且 imps≥1000 → high。

---

## 3. Overall: **APPROVE**

**Reasoning:** Brief 与 R2 冻结规格核心验收均满足；三点 gate flag 全部 CLEAR；夹具与阈值/config-version 验收到位。

**Suggested next steps (implementer / T8):**
1. 勾选计划 T7；继续 T8。  
2. （可选）配置变更驱动 baseline 窗口重建时再消费 `baseline_window_days`。  
3. 编排层统一 `register_r1/r2_rules` 进生产引擎。
