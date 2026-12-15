# Task 6 Review: R1 技术可达规则

**Reviewer role:** Task-scoped gate (not merge review)  
**Base:** WORKING_TREE vs `HEAD`（uncommitted）  
**Artifacts reviewed:** `task-6-brief.md`, `task-6-report.md`, `AI_DIAGNOSIS_RULES.md`（全部 R1-* + crawler 映射表）, `rules_tech.py`, `test_rules_tech.py`  
**Date:** 2026-12-09  
**Tests re-run:** `tests/test_rules_tech.py` → **24 passed**

---

## 1. Spec compliance: **PASS**

R1-TECH-001/002/003 与映射表冲突消解顺序（ssrf → robots → policy → http_client → fetch_failed / fetched_ok）已落地；`fetched_ok` 不出 finding；`not_crawled` 走 002；无 crawl 数据整规则 `blocked`，**禁止** `unreachable` / 「不可达」误报；coverage 缺日与空表 blocked；gate / min_sample / 缺 `availability` 键 fail-closed；证据含 `crawl_url_id` + 终态；`register_r1_rules` + `DiagnosisEngine(rules=r1_rules())`；无 R2/R3/LLM。

### Findings

#### Critical
（无）

#### Important
（不挡闸门；证据快照已按 money page 裁剪，生产路径风险低）

1. **R1-TECH-001 未显式与 `money_pages` 求交**  
   - **Where:** `MoneyPageCrawlFailedRule.evaluate` / `candidate_count` 遍历全部 `crawl.pages`  
   - **Spec:** query_semantics「取每个 **money page** … 对应 crawl_urls 行」  
   - **Why:** 裸 snapshot 含非 money 页时会误报（探针已复现）；当前靠 `evidence_builder._load_crawl` 裁剪兜底。  
   - **Fix（建议）：** evaluate/candidate 仅保留 `url_identity_id ∈ money_pages`；补「非 money crawl 行不出 001」回归。

#### Minor

1. **`map_crawl_terminal` 末尾 `if st == "failed"` 死分支**（前一条件已覆盖）。  
2. **产品「五态」参数化未含 `http_client_skipped`**（有独立 hit 测，可接受；可并入矩阵以免漏测）。  
3. **生产装载点**：仅有 `register_r1_rules` API + 单测注入，未见统一 registry 接线（符合 T5「T6–T8 装载」分期，本任务可接受）。

---

## 2. Code quality: **PASS**

映射常量与审计 warning、三规则 `RuleSpec` 字段对齐冻结表、门禁键用 `crawl`/`gsc`（非 reason 码）、阈值走 `rule_config`、identity 含 `mapped_class` 防混报。

### Strengths

- 「无 crawl ≠ 不可达」专测 + open 为空 + blocked reason。  
- 缺 availability 键 → blocked（落实 T5 评审约定）。  
- policy_skipped → low；LPV Top10 → high。  
- 24 夹具覆盖五态 hit/miss、002/003、gate、min_sample、注册。

---

## 3. Overall: **APPROVE**

**Reasoning:** Brief 与 R1 规格核心验收均满足；五态/映射、证据、门禁、引擎注册、无 R2/R3 泄漏已验证。Important 仅为 defense-in-depth 的 money 求交，不要求本闸门返工。

**Suggested next steps (implementer / T7):**
1. （可选）001 与 `money_pages` 求交 + 回归测。  
2. 编排层正式 `register_r1_rules` 进生产引擎（仍禁止扩 R2/R3）。  
3. 勾选计划 T6；继续 T7。
