### Task 7: 规则集 R2 — 关键词内耗与 CTR（因果链层 2–3）

**目标：** 同 query 多 URL 竞争（`gsc_query_page_daily`，含窗口、归并口径、最低展示量）；**低 CTR 判定用自身历史基线**（禁止行业均值），并经**品牌词过滤**（brand query 剔除）；排名 11–20 机会位清单。  
**Files:** `apps/api/app/services/rules_keywords.py`, `apps/api/tests/test_rules_keywords.py`  
**依赖：** T5
- [x] 内耗/低 CTR（自身基线）/品牌词剔除/机会位各至少 1 命中夹具 + 1 未命中夹具
- [x] 验收：阈值改配置后结果变化且 `diagnosis_rule_config_versions` 新版本被 run 记录

---

## 权威规格

实现 `AI_DIAGNOSIS_RULES.md` 全部 **R2-*** 规则，尤其：
- 品牌词并集：`profile_json.brand_name` ∪ `brand_terms_extra` ∪ 规则 `brand_terms`；缺失 → `blocked(brand_terms_missing)`（不得当无品牌放行）
- CTR 基线 = 自身历史（baseline_window_days 默认 84），**禁止行业均值**
- query→URL 归并与最低展示量
- 机会位 rank 11–20

证据来自冻结 snapshot（T2 已装 GSC primary + baseline 窗口）。用 T5 `RuleSpec`/`DiagnosisEngine`；`register_r2_rules`。

## 纪律

1. TDD；禁止 commit；不做 R3/LLM
2. 阈值变更测试：改 thresholds → findings 变化；run 记录 `diagnosis_rule_config_version`
3. 勾选计划 T7；报告 `docs/superpowers/plans/phase2-execution/task-7-report.md`
4. TEST_DATABASE_URL=`postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test`（DB 测试需要时）
