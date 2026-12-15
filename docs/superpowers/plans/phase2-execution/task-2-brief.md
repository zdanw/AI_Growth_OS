### Task 2: 诊断证据装配层（Evidence Builder）

**目标：** `site_id → evidence_snapshot_json`（**不可变，含完整版本钉住清单**）：LPV 快照行（含 rankable 过滤与 partial 排除）、GSC 页面/查询时序（28 日窗口）、GA4 转化、crawl 摘要（终态/fetched）、**`url_relation_versions` 钉版本的内链入度**、coverage 完整性。  
**不做：** 判定逻辑（属规则引擎）；LLM；使用运行时 `url_relations`。

**Files:** `apps/api/app/services/evidence_builder.py`, `apps/api/tests/test_evidence_builder.py`

**依赖：** 一期模型（无新表，可与 T1 并行）  
**接口：** 按规则数据门禁输出各来源可用性（LPV fresh / GSC coverage / crawl 有效性），供规则级 `blocked/insufficient_data` 判定；LPV head stale 仅标记 LPV 来源不可用
- [x] 写失败测试 → 实现 → 绿（含缺 GSC 日/unknown 状态/缺行≠0 语义透传；同输入同指纹；任一来源或版本变更指纹变化）
- [x] 验收：快照 JSON 可独立还原全部规则输入数值（历史报告复现的唯一依据）

---

## 权威约束（须严格遵循）

### Evidence Snapshot 版本钉住清单（缺一不可）
写入 `evidence_snapshot_json`：`site_id`、`page_value_snapshot_id`、`input_manifest`、`input_fingerprint`、GSC coverage generation、GA4 coverage generation、crawl 数据版本/指纹、`config_version`、`identity_rules_version`、`normalization_algorithm_version`、`url_relation_version`、`calculation_version`、`diagnosis_rule_config_version`、`ruleset_version`、诊断时间与数据截止日期。

### 快照裁剪（`AI_DIAGNOSIS_RULES.md` §10）
- GSC：仅命中候选 query/url 的聚合行（窗口内），非全表
- crawl：仅 money_pages 命中页的 `{status, error, http_status, word_count, h2_count, fetched_at}`（字段名对齐一期 `crawl_urls`；**禁止**写 `fail_reason`/`attempted_at`）
- LPV：仅 rankable 行的 `{url_identity_id, value, rank, status}`；**排除 partial**
- relations：仅入度计数 + 所钉 `url_relation_version` ID（不复制边表）；**禁止读运行时 `url_relations`**
- 上限：单 run 快照 ≤ 2MB，超出 → 装配失败（reason=`snapshot_too_large`），不得截断伪造

### 时区
窗口按站点时区日（`sites.timezone`）；右端为 `data_through_date`；主窗口默认 28 日。

### 门禁语义
- LPV head stale → **仅**标记 LPV 来源不可用（非整 run 失败）
- 缺 GSC 日 / unknown 状态 / 缺行≠0 → 语义透传给规则级判定，不在 builder 内“补 0”

### 必读文件
- `docs/superpowers/design-freeze/AI_DIAGNOSIS_RULES.md`（尤其 §10 与规则 input_fields）
- `docs/superpowers/plans/2026-12-04-phase2-ai-growth-engine.md` 中 Evidence Snapshot 段落
- 一期模型：`page_value_*`、`gsc_*`、`ga4_*`、`crawl_*`、`url_relation_versions`、`source_date_coverage`、`site_value_head`

### 纪律
1. **TDD：** 先写失败测试 → 看红 → 实现 → 绿
2. **禁止 commit**（用户未要求）
3. **禁止**做 T3/T4/规则引擎/LLM
4. **禁止**发明字典外字段；一期冻结语义零修改
5. 完成后勾选计划 T2 验收项；报告写到 `docs/superpowers/plans/phase2-execution/task-2-report.md`
