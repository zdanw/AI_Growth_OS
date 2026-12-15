### Task 6: 规则集 R1 — 技术可达（因果链层 1）

**目标：** 区分五种状态输出不同 findings：页面未爬取 / 爬取任务失败 / 页面不可达 / robots 禁止 / SSRF 拦截；GSC 有行但从未成功抓取的 money page 清单；coverage 缺日提示。**「无 crawl 数据」不得等同于「页面不可达」。**  
**Files:** `apps/api/app/services/rules_tech.py`, `apps/api/tests/test_rules_tech.py`  
**依赖：** T5
- [x] 夹具覆盖五状态命中与未命中两态；minimum_sample/data_quality_gate 生效
- [x] 验收：证据引用含 crawl_url 行 ID 与终态原因；真实站点验收需先具备有效 crawl 数据（见「与一期遗留项的关系」）

---

## 权威规格（必须逐条实现）

读 `docs/superpowers/design-freeze/AI_DIAGNOSIS_RULES.md` 中全部 **R1-*** 规则及：
- **R1 ↔ 一期 crawler 枚举映射表**（权威）：`ssrf_blocked` / `robots` / `policy_skipped` / `http_client_skipped` / `crawl_fetch_failed` / `fetched_ok` / `not_crawled`
- 「无 crawl 数据」≠「页面不可达」
- coverage 缺日提示规则
- GSC 有行但从未成功抓取的 money page

## 框架衔接（T5）

- 用 `RuleSpec` + 注册进 `DiagnosisEngine` / registry
- `data_quality_gate` 键必须对齐证据快照 `availability.*`（T5 评审建议：缺键勿静默放行）
- 只读冻结 `evidence_snapshot_json`；不查 runtime 表做判定（测试可构造 snapshot dict）

## 纪律

1. TDD；夹具：五状态各至少 1 命中 + 1 未命中；gate/min_sample
2. **禁止 commit**；不做 R2/R3/LLM
3. 勾选计划 T6；报告 `docs/superpowers/plans/phase2-execution/task-6-report.md`
4. TEST_DATABASE_URL=`postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test`（若需 DB；纯 snapshot 单测可无 DB）
