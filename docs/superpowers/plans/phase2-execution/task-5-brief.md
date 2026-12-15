### Task 5: 诊断规则引擎框架

**目标：** 规则注册表（15 字段规格：ID/因果链层/输入/查询语义/窗口/阈值/minimum_sample/data_quality_gate/finding_identity/severity/模板/limitations）、执行器（按冻结证据快照只读评估、规则级数据门禁）、findings 写入（按 finding_identity 把旧 open 项置 superseded）、阈值配置读取（`diagnosis_rule_config_versions` 版本化）。  
**不做：** 具体规则实现；LLM。

**Files:** `apps/api/app/services/{diagnosis_engine,rules_base}.py`, `apps/api/tests/test_diagnosis_engine.py`

**依赖：** T4
- [x] 写失败测试 → 实现 → 绿（规则抛异常不炸整 run；重跑幂等/superseded 按 identity 语义；minimum_sample 不足输出 insufficient_data 而非误报）
- [x] 验收：findings 因果链层必填且合法；证据引用可由冻结快照复算

---

## 权威规格

读 `docs/superpowers/design-freeze/AI_DIAGNOSIS_RULES.md`：
- 15 字段规格结构
- `ruleset_version` vs `diagnosis_rule_config_versions` 双版本
- finding_identity / superseded 语义（§8）
- data_quality_gate / minimum_sample → `insufficient_data` / `blocked`
- 矩阵 **A6**：规则抛异常 → 该规则缺失 + last_error；整 run 照常终态

## 与 T4 衔接

- T4 `tasks_diagnosis.py` 使用可注入 rule-engine protocol/`StubRuleEngine`
- T5 交付真实 `DiagnosisEngine`（注册表+执行器），可替换 stub；**不要**实现 R1/R2/R3 具体规则（留给 T6–T8）
- 可用 1–2 个 **测试用假规则** 验证框架行为（异常、门禁、supersede、causal_layer）

## 纪律

1. TDD 先红后绿
2. **禁止 commit**
3. 禁止实现 R1/R2/R3 业务规则本体；禁止 LLM/Chat
4. 一期表只读；findings 写入走 T3 ORM + fencing 语义由 T4 负责时可只测 engine 层 DB 写入
5. 勾选计划 T5 验收项
6. 报告：`docs/superpowers/plans/phase2-execution/task-5-report.md`

## TEST DB

`TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test`（已验证可用；需 migration head 含 0007）
