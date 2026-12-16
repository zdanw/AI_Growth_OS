# AI Growth OS — Authority & GEO Engine（第三期）设计规格

**日期：** 2026-12-16  
**状态：** **草案 v0.2 — 已采纳第三方评审 APPROVE_WITH_CHANGES；M0 未冻结，禁止业务代码**  
**范围：** 子项目 C — Authority & GEO Engine（外链诊断因果链层 6 + GEO 可见度监测）  
**上游依据：**  
- 战略：`docs/superpowers/计划.md`（模块 G 外链 24–27；Citation Gap）  
- 一期：`specs/2026-11-30-data-foundation-design.md`  
- 二期：`specs/2026-12-04-ai-growth-engine-design.md`（层 6 = `not_implemented`；GEO = 三期；`agent_tasks.finding_id` → `diagnosis_findings`）  
**配套执行文档：** `plans/2026-12-15-phase3-authority-geo.md`  
**子计划目录：** `plans/phase3-execution/`  
**评审来源：** 2026-12-16 第三方评审（`SEO_Growth` @ `07f486a` 基线）→ 见 §13

**v0.2 相对 v0.1 的强制收敛（P0）：**

1. GSC **抽样**语义 + 观测状态三元（`zero_observed` / `insufficient_coverage` / `observed`）+ 差集称「候选外链机会」。  
2. GEO 指标重定义：Mention + **Citation Visibility** + **Citation Conversion** + **Competitor Mention Rate**（非 Share）+ Coverage / complete|partial。  
3. **OQ3 关闭：** 独立 `geo_findings` + Agent **统一任务来源关联**（不污染因果链 1–6）。  
4. 外链历史复算采用 **方案 B**：诊断时物化聚合进不可变 evidence；配合 import generation 保留策略。  
5. M0 冻结包仍为开工硬门禁。

**决策摘要（产品锁定 + 评审补丁；勿静默改写）：**

| # | 决策 | 选择 |
| --- | --- | --- |
| D1 | 分期结构 | 外链 + GEO **同一期**；M1/M2 **可并行设计与夹具**，**分别验收**；M3 要求两者均 PASS |
| D2 | 外链数据 | **GSC UI 导出 CSV（抽样）** + 竞品 CSV；`gsc_api` 仅 P1；必须带覆盖元数据 |
| D3 | 外链深度 | 本站观测诊断 + **候选**竞品差集；无 outreach |
| D4 | GEO 采集 | 人工粘贴 + run 状态机；MVP **10–15 题 × 2 平台** |
| D5 | GEO 指标 P0 | Mention Rate · Citation Visibility · Citation Conversion Rate · Competitor Mention Rate · Coverage |
| D6 | 文档结构 | 设计 + 总执行 + `phase3-execution/` |
| D7 | 红线继承 | HITL；AI 零站点写入；不自动外联/发布 |
| D8 | GEO↔Agent | **独立 `geo_findings`** + `agent_tasks` 来源多态（见 §5.4）；**关闭 OQ3** |
| D9 | 外链证据 | **方案 B**：证据快照物化规则所需聚合；禁止依赖可变 `backlink_edges` 当前态复算历史 |

---

## 1. 背景与目标

二期已交付因果链诊断（层 1–5）、Chat、Agent 审批；层 6 为 `not_implemented`；GEO 范围外。

第三期交付**可信的 Authority & AI Visibility 观测系统**，并将观测结果送入既有「建议 → 审批 → 人工完成」闭环——不是假装拥有全网外链真相或全自动 AI 可见度排名。

### 1.1 阶段边界（锁定）

```
1 Website Intelligence
2 AI Growth Engine
3 Authority & GEO Engine        ← 本期
4 Content Depth / Crawl Metrics （一期半候选，不纳入）
5 Automated Growth              （禁止）
```

### 1.2 成功标准（P0）

1. 层 6 真规则可出 finding；无数据时 `blocked`/`insufficient_coverage`，**无** `not_implemented`。  
2. 外链结论区分观测状态；产品文案不得把「样本内未见」写成「没有外链」。  
3. 竞品差集 UI/API 使用「**候选外链机会**」措辞。  
4. GEO：complete/partial + Coverage；正式趋势比较仅当 Coverage≥门槛。  
5. GEO findings **不**写入 `causal_layer∈[1,6]` 的 SEO findings；Agent 可通过统一来源关联审批 GEO 任务。  
6. 历史诊断报告外链数值可复算（方案 B），不因后续 UPSERT 漂移。  
7. M1 / M2 可分别验收；M3 统一收口。

### 1.3 优先级

| 级 | 内容 |
| --- | --- |
| **P0** | 本文 + M0 冻结包 + M1/M2/M3 |
| **P1** | `gsc_api`；半自动 GEO 采集；真正 Share of Voice；人工校正 UI 增强；报告导出 |
| **P2** | 付费外链库；AI Referral/Leads；outreach |

---

## 2. 产品范围与边界

### 2.1 做什么

| 能力 | 交付 |
| --- | --- |
| 外链数据面 | 导入 + **覆盖/抽样元数据** + generation 保留 |
| 层 6 诊断 | NEED / GAP（候选机会）；观测三元状态 |
| GEO 采集 | 问题库、run、粘贴、环境元数据、解析快照 |
| GEO 指标 | §7 全套 + Coverage 门禁 |
| GEO findings | 独立表；可生成 Agent 任务 |
| Agent 统一来源 | SEO finding **或** GEO finding 二选一关联 |
| UI | Diagnosis 层 6；Visibility；导入入口 |

### 2.2 不做什么

同 v0.1：自动改站/发布/外联；付费库；全自动调外部 AI；AI Referral/Leads；爬虫正文指标；破坏一/二期冻结语义；CRM/多租户。

### 2.3 产品语义红线

1. HITL：`completed` = 人工完成确认。  
2. 外链/GEO = **风险信号 / 观测**，非确定因果。  
3. **禁止**「未观测 ⇒ 无外链 / AI 从未提及」。  
4. GAP = **候选外链机会**，非「确定缺口」。  
5. partial GEO run 可展示观察值，**不可**作正式趋势对比（除非 Coverage≥门槛且标记 `metrics_grade=official|observational`）。

---

## 3. 架构与模块职责

```
React（既有 + Visibility）
   │
FastAPI ── Backlink · GEO · Diagnosis(R4) · GeoFindings · Agent/Chat
   │
ARQ ── backlink_import · geo_parse
   │
PostgreSQL + Redis
   │
一期事实只读 · 二期 diagnosis/agent/chat 增量扩展（语义不重写）
```

### 3.1 职责矩阵

| 模块 | 允许 | 禁止 |
| --- | --- | --- |
| Backlink Ingest | 写外链表/jobs/coverage 元数据 | 写 LPV；outreach |
| GEO Collection | 问题库、run、answers、环境元数据、snapshot | v1 自动调外部 AI |
| Diagnosis R4 | 读**冻结证据物化块**；写层 6 SEO findings | 调用 LLM；把 GEO 塞进层 6/7 |
| GEO Findings | 写 `geo_findings`；读 geo snapshot | 写 `diagnosis_findings.causal_layer` |
| Agent Manager | 按来源类型关联 SEO 或 GEO finding；建议/审批 | 自动执行；双来源同时非空 |
| Chat | 解释已入库事实 | 编造未采集/覆盖不足结论 |

### 3.2 与二期关系（兼容硬约束）

二期已冻结（实现层亦强制）：

- `diagnosis_findings.causal_layer ∈ [1,6]`  
- `agent_tasks.finding_id` **NOT NULL** 且复合 FK → `diagnosis_findings`  
- `task_type` 有 CHECK  

三期**不得**把 GEO 伪装成 layer 6/7 以复用 FK。必须按 §5.4 做**增量迁移**：任务来源多态，同时保持跨站复合 FK 与 HITL 状态机不变。

---

## 4. 核心数据流

### 4.1 GSC 抽样现实（评审 P0-1）

官方 Links 报告为**抽样**；导出有行数上限；可能含已移除链接；Search Console API **无**完整外链明细。

因此：

| 来源 | `source_provider` | v1 | 说明 |
| --- | --- | --- | --- |
| GSC UI 导出 | `gsc` | P0 | `is_sampled=true`（默认）；`extraction_scope` 记导出视图 |
| 竞品/目标 CSV | `competitor_csv` / `manual_csv` | P0 | 与 GSC **采样机制不同**；差集必须标注 |
| 未来 API | `gsc_api` | P1 | 预留 |

产品文案：**「GSC 外链导入（抽样）」**。

### 4.2 外链导入流

```
POST /backlinks/imports
→ job：记录 source_provider、source_snapshot_date、extraction_scope、is_sampled、file fingerprint
→ 解析 + URL 规范化（identity 只读映射）
→ 写入/UPSERT 当前工作集，并递增 import_generation（见 §5.1）
→ 更新 backlink_coverage（含覆盖元数据）
→ audit
```

### 4.3 外链诊断流（方案 B 证据）

```
POST /diagnosis/runs
→ Evidence Builder：按当前 generation **物化**规则所需聚合
   （按页 distinct from_domain、组统计、覆盖元数据、相关边引用 ID——非整表复制）
→ 钉住 backlink_coverage_generation + fingerprint + normalization_version
→ R4 只读物化块评估
→ 输出 finding，附 observation_status ∈ {observed, zero_observed, insufficient_coverage}
```

**历史复算：** 重开旧报告只读当时 `evidence_snapshot_json` 物化块；**禁止**用当前 `backlink_edges` 重算替代。  
**Generation 保留：** 字典规定保留最近 N 代或 TTL；删代不得影响仍被历史 evidence 引用的物化块（物化已自包含）。

### 4.4 GEO 采集流

```
publish question_bank_version
→ POST /geo/runs（platforms；expected_slots 创建时冻结）
→ collecting：按槽位粘贴 + 环境元数据
→ close：
    - 全部槽位填满 → completion_status=complete
    - 人工提前关闭 → completion_status=partial
→ parsing → 不可变 geo_run_result_snapshot
→ metrics（含 Coverage）；metrics_grade=official|observational
→ 可选：生成 geo_findings
```

### 4.5 Agent 建议流

```
SEO: diagnosis_finding (layer 1–6)
GEO: geo_finding
    ↓
agent_tasks（恰好一个来源）→ suggestion → 审批 → 人工完成
```

---

## 5. 数据模型概览（字段级权威：`DATA_DICTIONARY_PHASE3.md`）

### 5.1 外链

| 表 | 要点 |
| --- | --- |
| `backlink_import_jobs` | source_provider、import_job_id、imported_at、source_snapshot_date、extraction_scope、is_sampled、normalization_version、fingerprint、状态机 |
| `backlink_edges` | 边明细 + import_generation / import_job_id；当前查询默认 latest generation |
| `backlink_coverage` | 每站每 provider：generation、row_count、coverage_status、is_sampled、imported_at、fingerprint |
| `backlink_competitor_sets` | competitor_key、label、import_job_id、generation、provider |

**覆盖元数据（P0，评审要求）：**  
`source_provider` · `import_job_id` · `imported_at` · `source_snapshot_date` · `extraction_scope` · `is_sampled` · `coverage_status` · `normalization_version`

**观测状态（规则输出，非边表状态）：**

| 值 | 含义 |
| --- | --- |
| `observed` | 在已导入样本中观测到满足条件的外链信号 |
| `zero_observed` | 在样本内计数为 0（**≠** 全网无外链） |
| `insufficient_coverage` | 覆盖/样本量不足以判断 |

### 5.2 GEO

| 表 | 要点 |
| --- | --- |
| `geo_question_bank_versions` | 不可变；MVP 建议 10–15 题 |
| `geo_collection_runs` | bank、platforms、expected_slots、completion_status、coverage、snapshot_id |
| `geo_raw_answers` | 槽位 write-once；**环境元数据**见下 |
| `geo_run_result_snapshots` | 不可变解析 + 指标中间结果 |
| `geo_findings` | 独立观测发现；**无** causal_layer 1–6 |

**槽位环境元数据（P0 最低集 / P1 增强）：**  
P0：`platform` · `question_id`/`question_version` · `locale` · `language` · `captured_at` · `parser_version`  
P1：`model_version` · `search_mode` · `account_context` · 结构化 citation URL 列表 · 人工校正记录

### 5.3 诊断证据钉住增量

追加：`backlink_coverage_generation`、`backlink_input_fingerprint`、`normalization_version`、**物化聚合块**（方案 B）。  
GEO **不**默认钉进 SEO diagnosis evidence；GEO 历史以 `geo_run_result_snapshots` 为准。

### 5.4 Agent 统一任务来源（OQ3 关闭 · P0）

**冻结方案：**

```
agent_tasks:
  source_kind ∈ {seo_finding, geo_finding}   -- NOT NULL
  seo_finding_id  NULLABLE  -- FK (site_id, id) → diagnosis_findings 当 kind=seo
  geo_finding_id  NULLABLE  -- FK (site_id, id) → geo_findings     当 kind=geo
  CHECK: 恰好一个非空，且与 source_kind 一致
```

迁移策略（M0 字典必须写清）：

1. 新增可空列 + `source_kind`（既有行回填 `seo_finding` + 原 `finding_id`）。  
2. 应用层双写过渡或一次性切换读路径。  
3. 随后废弃「单一 NOT NULL finding_id」约束（**增量**改二期表结构，但**不改** HITL 状态机语义）。  
4. `task_type` CHECK 扩展：`backlink_need_brief` · `backlink_opportunity_brief`（原 gap）· `geo_mention_brief` · `geo_citation_brief` · `geo_competitor_brief`。

跨站隔离：所有 FK 含 `site_id` 复合约束。

---

## 6. 诊断 / 观测规则

权威 15 字段规格：`AI_DIAGNOSIS_RULES_PHASE3.md`（R4）与 `GEO_FINDINGS_RULES.md` 或同文件 R-GEO 节。  
每条必须含：input_fields、time_window、threshold、minimum_sample、data_quality_gate、evidence_schema、finding_identity、limitations 等二期 15 字段。

### 6.1 外链 R4（SEO 层 6）

| rule_id | 意图 | 门禁 | 逻辑要点 |
| --- | --- | --- | --- |
| `R4-LINK-NEED-001` | 高价值页在**已观测样本**内外链域名偏少 | LPV fresh + coverage_status 合格 + min_sample | 同组（**按 money_pages.category / 页面类型**，禁止博客与产品混组）内 distinct `from_domain` &lt; P25 且 LPV≥组中位 → risk；`observation_status=zero_observed` 时文案必须含「样本内」 |
| `R4-LINK-GAP-001` | **候选外链机会** | 本站与竞品集均有 coverage；标注 provider 不一致风险 | 竞品集有、本站样本无同 `from_domain` → **opportunity**（非 confirmed gap）；limitations 强制写采样不可比 |

`R4-LINK-EXT` 占位：新 ruleset **禁用**；历史 run 按旧 ruleset 复现。

**同组定义（P0 必须写入规则规格）：**  
默认 `group_key = money_page.category`（若无 money 标注则 `page_type` 配置枚举）；`minimum_sample` 默认组内 ≥8；LPV 窗口与二期 drop 规则对齐（站点时区日）；coverage：`is_sampled=true` 时不得输出「全站外链不足」绝对措辞。

### 6.2 GEO findings（并行观测域）

| rule_id | 意图 |
| --- | --- |
| `GEO-MENTION-001` | Mention Rate 低于阈值且 Coverage 达标 |
| `GEO-CITE-VIS-001` | Citation Visibility 低于阈值 |
| `GEO-CITE-CONV-001` | 有提及但 Citation Conversion 低于阈值 |
| `GEO-COMP-MENTION-001` | Competitor Mention Rate 高于阈值 |

无合格 run → 不生成 official finding（或 `blocked(geo_coverage_insufficient)`）。

---

## 7. GEO 指标口径（P0 冻结）

设：

- \(E\) = `expected_slots`（run 创建时冻结）  
- \(S\) = 已粘贴且 `parse_status=ok` 的槽位数  
- \(N = S\)（指标分母，仅 ok 槽位）  
- \(M\) = 含本品牌提及的槽位数  
- \(C\) = 含本站 URL/域名引用的槽位数  
- \(K\) = 含**任一**登记竞品提及的槽位数  

| 指标 | 公式 | 说明 |
| --- | --- | --- |
| **Coverage** | \(S / E\) | 另报 per-platform、per-question-type |
| **AI Mention Rate** | \(M / N\) | \(N>0\) |
| **AI Citation Visibility** | \(C / N\) | 全体有效回答中的本站引用率 |
| **Citation Conversion Rate** | \(C / M\)（\(M=0\) 则 null / insufficient） | 提及后获得引用的比率 |
| **Competitor Mention Rate** | \(K / N\) | **不是** Share of Voice；命名禁止再用 Competitor Share |

**完成状态：**

| `completion_status` | 条件 |
| --- | --- |
| `complete` | \(S = E\) 且解析完成 |
| `partial` | 人工提前关闭或 \(S < E\) |

**`metrics_grade`：**

| 值 | 条件 |
| --- | --- |
| `official` | `complete` 且 Coverage ≥ 配置门槛（默认 0.8）且 \(N\) ≥ minimum_sample |
| `observational` | 其余；UI 显著标注「观察值，不可正式对比」 |

**禁止：** 跨 run 静默混合；展示必须绑定 `geo_run_id`。

**P1 Share of Voice：** 按品牌/竞品有效推荐提及次数计，并规定同答多品牌分摊规则——**不在 v0.2 P0**。

---

## 8. API 概览（`OPENAPI_PHASE3.md`）

前缀：`/api/v1/sites/{site_id}`

| 组 | 端点要点 |
| --- | --- |
| Backlinks | imports / edges / coverage（含元数据）/ opportunities（原 gaps，只读候选） |
| GEO | banks · runs · answers（含环境元数据）· close · metrics（含 grade）· findings |
| Diagnosis | 既有；层 6 真规则 |
| Agent | 扩展 source_kind；task_type 枚举扩展 |

---

## 9. 前端范围

| 页面 | 变更 |
| --- | --- |
| Diagnosis | 层 6；展示 observation_status；机会≠缺口文案 |
| Visibility | 问题库、粘贴、Coverage、四指标+Conversion、official/observational、历史 |
| Data Sources | 导入；标明抽样 |
| Assistant | 仅解释已入库且 grade 允许的事实 |

MVP 采集提示：默认 **10–15 题、2 平台、每周/双周**。

---

## 10. 可靠性与安全

矩阵须覆盖（增量于 v0.1）：

- 抽样元数据缺失 → 拒绝 import 或强制 `is_sampled=true`  
- zero_observed vs insufficient_coverage 文案夹具  
- 历史 evidence 在 edges UPSERT 后仍可复算  
- GEO partial 不得返回 `metrics_grade=official`  
- Citation Conversion 在 \(M=0\) 的契约  
- Agent 来源 CHECK：双空/双非空/kind 不一致均失败  
- 跨站 FK；粘贴内容不可信注入  

---

## 11. 风险与开放问题

| 项 | 状态 |
| --- | --- |
| GSC 抽样误判 | **v0.2 已用观测三元 + 文案约束缓解** |
| GEO 指标口径 | **v0.2 已重定义** |
| GEO↔Agent | **OQ3 已关闭（§5.4）** |
| 证据复算 | **方案 B 已冻结** |
| OQ1 GSC 列映射 + 样例 | **仍开放**（M0） |
| OQ2 platforms 枚举终值 | **仍开放**（建议默认 `chatgpt`,`gemini`；`perplexity`/`other` 可选） |
| OQ4 竞品 CSV 最小列 | **仍开放**（M0） |
| OQ5 R4 默认阈值具体数 | M0 规则规格填写 |
| OQ6 Coverage 官方门槛 | 默认 0.8，产品可改配置版本 |

---

## 12. M0 冻结包清单（执行前强制）

| 文档 | 内容 |
| --- | --- |
| 本文（升冻结态） | 范围/架构/D8/D9 |
| `DATA_DICTIONARY_PHASE3.md` | 含 Agent 来源多态迁移 |
| `OPENAPI_PHASE3.md` | |
| `AI_DIAGNOSIS_RULES_PHASE3.md` | R4 全 15 字段 + 同组定义 |
| `GEO_COLLECTION_CONTRACT.md` | 指标公式、Coverage、complete/partial、环境元数据 |
| `BACKLINK_IMPORT_CONTRACT.md` | 抽样元数据、列映射 |
| `AGENT_TASK_CONTRACT` 增量 | source_kind、新 task_type |
| `CHAT_CONTEXT_CONTRACT` 增量 | |
| `AUTHORITY_GEO_RELIABILITY_MATRIX.md` | |
| 队列 / 保留运维增量 | |
| 样例夹具 | `docs/qa/fixtures/backlinks|geo/` |

**冻结条件：** OQ1/OQ2/OQ4 关闭；§5.4 迁移步骤可测；一/二期语义检查通过；**禁止**在冻结前写业务代码。

---

## 13. 评审记录

| 轮次 | 评审人 | 结论 | 处置 |
| --- | --- | --- | --- |
| v0.1 | 第三方 Agent（2026-12-16） | **APPROVE_WITH_CHANGES** | 五条 P0 + P1 纳入本文 v0.2 |
| v0.2 | — | 草案待 M0 包齐后冻结 | 未授权实现 |

**评审坚持保留（不推翻）：** 同期限外链+GEO；GSC CSV P0；人工 GEO；GEO 独立观察域；HITL。

---

## 14. 给复审 Agent 的阅读顺序

1. §1–2、§4.1、§5.4、§6–7（P0 收敛点）  
2. 总执行文档 v0.2  
3. 对照二期 Agent FK / causal_layer 约束是否被诚实扩展  
4. 输出：P0 是否落地、残留 OQ、可否冻结 M0
