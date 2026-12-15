# AI Growth OS — Authority & GEO Engine（第三期）设计规格

**日期：** 2026-12-15  
**状态：** **草案 v0.1 — 待第三方 Agent / 人工评审后冻结**  
**范围：** 子项目 C — Authority & GEO Engine（外链诊断因果链层 6 + GEO 可见度监测）  
**上游依据：**  
- 战略：`docs/superpowers/计划.md`（模块 G 外链 24–27；Citation Gap；Mention / Citation / Competitor Share）  
- 一期：`specs/2026-11-30-data-foundation-design.md`（数据事实层；外链/GEO 为 P2）  
- 二期：`specs/2026-12-04-ai-growth-engine-design.md`（诊断/Chat/Agent；层 6 = `not_implemented`；GEO = 三期）  
**配套执行文档：** `plans/2026-12-15-phase3-authority-geo.md`  
**子计划目录：** `plans/phase3-execution/`（M1 外链 / M2 GEO 任务包）

**决策摘要（已与产品方锁定，评审勿静默改写）：**

| # | 决策 | 选择 |
| --- | --- | --- |
| D1 | 分期结构 | 外链 + GEO **同一期**；**两个可独立验收里程碑**（先外链后 GEO） |
| D2 | 外链数据 | **GSC 来源外链 + CSV 导入**（竞品/目标差集靠 CSV；见 §4.1 API 现实约束） |
| D3 | 外链深度 | **本站诊断 + 竞品外链差集**；**不做** outreach / 邮件 / 自动外联 |
| D4 | GEO 采集 | **人工粘贴回答入库**；架构按 **采集 run 状态机** 预留半自动采集器 |
| D5 | GEO 指标 P0 | **AI Mention Rate + AI Citation Rate + Competitor Share** |
| D6 | 文档结构 | 设计规格 + **总执行文档** + `phase3-execution/` 两份子计划 |
| D7 | 红线继承 | Human-in-the-loop；AI 零站点写入；不自动发布；不自动外联 |

---

## 1. 背景与目标

二期已交付：因果链诊断（层 1–5）、AI Chat（有据问答）、Agent 建议/审批编排。层 6 外链以 `R4-LINK-EXT` / `not_implemented` 占位；GEO 明确范围外。

第三期目标：在**不破坏一期/二期冻结语义**的前提下，补齐「权威与 AI 可见度」数据面与诊断面，使：

1. 诊断报告层 6 产出**可证据复算**的外链风险信号（替换占位）。  
2. 运营可导入竞品外链集，得到「竞品有、自己没有」的差集 findings。  
3. 运营可维护固定购买/品牌问题库，粘贴各 AI 平台回答，得到 Mention / Citation / Competitor Share 基准与 Citation Gap 行动清单。  
4. 外链与 GEO findings 均可进入既有 Agent 审批流（只建议，不执行）。

### 1.1 阶段边界（锁定）

```
1 Website Intelligence          （一期，已完成）
2 AI Growth Engine              （二期，主路径有条件通过）
3 Authority & GEO Engine        （本期）
4 Content Depth / Crawl Metrics （候选：字数·H2·超链接入度 —— 不在本期）
5 Automated Growth              （远期：自动执行/自动发布 —— 本期禁止）
```

**说明：** 一期爬虫未持久化 `word_count`/`h2_count`、超链接 `relation_type=link` 导致 R3-CONTENT/R3-LINK 常 `blocked`。该缺口属**数据基础回补**，与外链/GEO 无硬依赖，**刻意不纳入三期**，避免再次「诊断引擎 + 改一期契约」绑死。评审若认为必须捆绑，须单独立项「一期半」并改 D1。

### 1.2 成功标准（P0）

1. **层 6 真规则：** 在具备本站外链覆盖的站点上，诊断 run 层 6 **不再**仅输出 `not_implemented`；至少一条 R4 规则可在夹具下 hit/miss/blocked。  
2. **竞品差集：** CSV 导入竞品外链集后，可产生「竞品有己无」类 finding，证据可复算。  
3. **GEO 三指标：** 对已关闭的采集 run，可计算并展示 Mention Rate、Citation Rate、Competitor Share；缺采集不得伪报「无可见度问题」。  
4. **HITL：** 外链/GEO 建议任务走既有 `agent_tasks` 状态机；仓库检索证明无「AI 写站点业务表 / 自动外联」路径。  
5. **证据钉住：** 诊断证据快照新增外链/GEO 版本钉；历史报告不重查当前表替代历史数值。  
6. **M1 / M2 可独立验收：** M1 通过后产品可用外链诊断；M2 未开工不影响层 6。

### 1.3 优先级

| 级 | 内容 |
| --- | --- |
| **P0** | 本文必须项 + M0 冻结包 + M1 外链 + M2 GEO 三指标 + M3 编排/UI/验收 |
| **P1** | GSC Links **API** 自动同步（若官方可用）；半自动 GEO 采集器适配；定时外链同步提醒；报告导出 |
| **P2** | 付费外链库（Ahrefs 等）；AI Referral / Qualified Leads；outreach 工作流；多 Agent 分工 |

---

## 2. 产品范围与边界

### 2.1 做什么

| 能力 | 交付 |
| --- | --- |
| 本站外链数据面 | 导入/同步外链边到权威表；coverage/指纹；供证据装配 |
| 外链诊断（层 6） | 替换 `R4-LINK-EXT` 占位；高 LPV 页外链不足等风险信号 |
| 竞品外链差集 | CSV 导入竞品/目标链接集；差集 finding + 建议 brief |
| GEO 问题库 | 每站固定问题集（购买/品牌/竞品对比类）；版本化 |
| GEO 采集 run | 状态机；人工粘贴回答；解析 mention/citation；冻结结果快照 |
| GEO 指标与 Gap | Mention / Citation / Competitor Share；Gap 清单 → findings 或并列报告 |
| 产品面 | Diagnosis 层 6 真数据；新页 **Visibility**（GEO）；Agent 任务类型扩展；Chat 可解释已入库事实 |

### 2.2 不做什么（范围外）

- 自动执行站内修改、自动发布、自动发外链/外联邮件。  
- 付费 SEO SaaS 外链库对接（P2）。  
- 全自动调用 ChatGPT/Gemini/Perplexity 等生成 GEO 回答（v1 禁止；状态机预留 collector 插件）。  
- AI Referral / Qualified Leads（依赖 GA4 渠道标注，D5 未选）。  
- 爬虫正文指标 / 超链接入度图（一期半候选）。  
- 改写一期 LPV / head_stale / 快照不可变语义；改写二期 HITL / claims 校验红线。  
- CRM、多租户计费。

### 2.3 产品语义红线

1. 「Agent」= 建议与审批编排；`completed` = 用户确认已**人工**完成。  
2. 外链/GEO 结论均为**风险信号 / 观测指标**，禁止表述为确定因果（「缺外链 ⇒ 排名差」）。  
3. GEO 未采集的平台/问题 → `insufficient_data` / 空态说明，**禁止**渲染成「AI 未提及品牌」。  
4. 竞品差集仅反映**已导入数据集**的差，不得暗示「全网外链真相」。

---

## 3. 架构与模块职责

```
React（既有七页 + Visibility）
   │
FastAPI ──┬── Backlink API（import / list / coverage）
          ├── GEO API（questions / runs / paste / metrics）
          ├── Diagnosis（证据扩展 + R4 真规则）
          ├── Agent / Chat（只读消费新事实）
   │
ARQ Worker ── backlink_import_parse ·（P1）backlink_gsc_sync · geo_parse_run
   │
PostgreSQL（权威）+ Redis（队列）
   │
只读：一期 GSC/GA4/LPV/Crawl + 二期 diagnosis/agent/chat
```

### 3.1 职责矩阵

| 模块 | 允许 | 禁止 |
| --- | --- | --- |
| **Backlink Ingest** | 写 `backlink_*`、import jobs、coverage | 写 LPV；调用 LLM；outreach |
| **GEO Collection** | 写问题库、run、raw answer、解析快照 | v1 自动调外部 AI；写站点业务配置 |
| **Diagnosis R4** | 读冻结证据；写层 6 findings | 调用 LLM；跳过上层因果链排序 |
| **GEO Metrics** | 按冻结 run 快照计算三指标；产出 Gap 行 | 用「未跑采集」推断无提及 |
| **Agent Manager** | 对外链/GEO finding 生成建议任务 | 否决诊断；自动执行 |
| **Chat** | 解释已入库外链/GEO 事实（claims 校验） | 编造未采集平台数据 |

**全局禁令（继承二期）：** 不存在 AI 输出直接写 `site_config_versions` / `business_profiles` / `money_pages` / `identity_rule_versions` / `url_relation_versions` / 外链表「人工完成态」的路径。外链表仅能由 ingest 管道与人工导入 API 写入。

### 3.2 与一/二期关系

- **只读消费**一期：`page_value_*`、`site_value_head`、`money_pages`、`business_profiles`、`source_date_coverage`、Google binding。  
- **扩展**二期：`evidence_builder` 钉住外链/GEO 版本；`rules_*` 替换层 6 占位；`agent_tasks.task_type` 增枚举；`DiagnosisPage` 层 6 UI；Chat 上下文白名单增源。  
- **一期/二期冻结文件零修改语义**；三期仅新增 `design-freeze/*_PHASE3*` 增量与运维增量。

---

## 4. 核心数据流

### 4.1 外链：GSC 现实约束（评审必读）

**事实：** 截至设计日，Google Search Console **公开 API 不以 Search Analytics 同等方式提供完整「外链明细」导出**（UI「链接」报告 ≠ 已文档化的稳定 Links API）。若强行承诺「OAuth 后全自动同步全部外链」，属于虚假范围。

**本期冻结口径（D2 落实）：**

| 来源 | `source` 值 | v1 状态 | 说明 |
| --- | --- | --- | --- |
| GSC UI 官方导出 CSV/表格 | `gsc_export` | **P0** | 视为「GSC Links」可信主路径；格式校验器按列映射冻结 |
| 竞品/目标外链 CSV | `competitor_csv` / `target_csv` | **P0** | 差集专用；须声明 competitor_key |
| 未来官方 Links API | `gsc_api` | **P1 预留** | 同一 `backlink_edges` 表；同步任务接口先定义、实现可空 |

产品文案写「GSC 外链（导入）」而非「已实时同步全部 Google 外链」。

### 4.2 外链导入流

```
POST /backlinks/imports（multipart CSV + source + optional competitor_key）
→ import_job queued
→ Worker 解析/规范化 URL（复用一期 identity 规则只读映射到 url_identity_id，失败则 raw_url 保留 + unmatched）
→ UPSERT backlink_edges（幂等键见字典）
→ 更新 backlink_coverage / import fingerprint
→ audit_events
```

### 4.3 外链诊断流（层 6）

```
既有 POST /diagnosis/runs
→ Evidence Builder 增加 backlink 聚合块（钉 import_generation / coverage）
→ R4 规则评估（门禁：backlink coverage；可选 LPV fresh）
→ 层 6 findings（open / blocked / insufficient_data）
→ 不再发射 R4-LINK-EXT not_implemented（规则集版本升级后）
```

### 4.4 GEO 采集流

```
维护 geo_question_bank_versions（显式 publish）
→ POST /geo/runs（选择 bank_version + platforms[]）
→ run: open → collecting
→ 运营按 (question, platform) 粘贴回答：POST .../answers
→ 全部必填槽位满足或人工「关闭采集」→ parsing
→ Worker 解析：brand mention / URL citation / competitor mention（规则+可选 LLM 仅作辅助标注，P0 以确定性规则为主）
→ 写入不可变 geo_run_result_snapshot
→ run: complete
→ 指标 API 只读快照计算 Mention / Citation / Competitor Share
```

**解析 P0 原则：** 品牌名取自 `business_profiles.profile_json.brand_name` + 配置别名；本站 citation = 回答文本中出现本站注册 domain / money page URL（规范化后）；竞品名取自业务资料竞争对手列表。不确定匹配 → 记 `unresolved`，不计入正分母外的「已提及」。

### 4.5 建议流

复用二期：finding → suggestion（LLM purpose=`suggestion`）→ `agent_tasks` → 人工审批。  
新增 task_type（枚举冻结）：`backlink_gap_brief`、`backlink_need_brief`、`geo_citation_gap_brief`。

---

## 5. 数据模型概览（拟新增；字段级权威在 M0 `DATA_DICTIONARY_PHASE3.md`）

### 5.1 外链表

| 表 | 说明 |
| --- | --- |
| `backlink_import_jobs` | 导入任务：source、文件指纹、状态机、行数、错误摘要、lease 字段 |
| `backlink_edges` | 外链边：site_id、source、from_domain、from_url、to_url、to_url_identity_id nullable、anchor nullable、first_seen、last_seen、competitor_key nullable、raw_row_hash；UK 幂等 |
| `backlink_coverage` | 每站每 source 的最新成功 generation、row_count、imported_at、fingerprint |
| `backlink_competitor_sets` | 竞品集元数据：competitor_key、label、import_job_id、generation |

### 5.2 GEO 表

| 表 | 说明 |
| --- | --- |
| `geo_question_bank_versions` | 不可变问题库版本：questions JSON、platforms 默认集、publish 状态、hash |
| `geo_collection_runs` | 采集 run：bank_version、platforms、状态机、lease、result_snapshot_id |
| `geo_raw_answers` | (run, question_id, platform) 原始回答文本 + 粘贴人/时间；write-once per slot |
| `geo_run_result_snapshots` | **不可变**解析结果 + 指标中间表；历史只读 |

### 5.3 证据钉住增量（诊断 `evidence_snapshot_json`）

在二期 15 项清单上**追加**（缺一不可，若规则 gate 需要该源）：

- `backlink_coverage_generation`（按 source）  
- `backlink_input_fingerprint`  
- `geo_run_id` / `geo_result_snapshot_id`（仅当启用 GEO 规则时）

无外链覆盖时：R4 → `blocked(backlink_coverage_missing)`，**不得**回退为 `not_implemented` 占位（占位规则删除后由门禁表达「无数据」）。

---

## 6. 诊断规则（层 6 + GEO）

权威 15 字段规格在 M0 `AI_DIAGNOSIS_RULES_PHASE3.md`。摘要：

### 6.1 外链（替换占位）

| rule_id | 意图 | 门禁 | 核心逻辑（草案，阈值可配置） |
| --- | --- | --- | --- |
| `R4-LINK-NEED-001` | 高价值页外链过少 | LPV fresh + backlink `gsc_export` coverage | money/rankable 页，指向该页的 distinct `from_domain` &lt; 组内 P25 且 LPV ≥ 组中位 → risk |
| `R4-LINK-GAP-001` | 竞品有己无 | 本站 coverage + competitor set | 竞品集 from_domain 指向竞品 money 类 URL 的域名，本站 edges 无同 from_domain → gap |
| `R4-LINK-EXT` | 旧占位 | — | **删除/禁用**；历史 run 仍按其 ruleset_version 解释 |

**limitations（必须非空）：** GSC 导出非全网；CSV 可能过期；缺锚文本质量判断；差集≠必须建设外链。

### 6.2 GEO（可挂因果链外「观测层」或层 6 附属）

| rule_id | 意图 |
| --- | --- |
| `R5-GEO-MENTION-001` | 问题库中品牌 Mention Rate 低于阈值 |
| `R5-GEO-CITE-001` | 有提及但 Citation Rate 低于阈值（提及未带本站） |
| `R5-GEO-SHARE-001` | Competitor Share 高于阈值（竞品更常被荐） |

GEO 规则 **依赖最近一次 complete 的 geo run 快照**；无 run → `blocked(geo_run_missing)`。

**编号说明：** 二期因果链为层 1–6。GEO 不插入为「层 7 外链之后」的 SEO 因果步骤，而作为 **并行观测域**（报告独立分组「GEO」）。避免「先外链后 GEO」被误解为因果顺序。

---

## 7. GEO 指标口径（P0 冻结）

设某次 complete run 中，有效槽位数 \(N\) = 已粘贴且解析成功的 `(question, platform)` 数。

| 指标 | 定义 |
| --- | --- |
| **AI Mention Rate** | 含本品牌提及的槽位 / \(N\) |
| **AI Citation Rate** | 含本站 URL/域名引用的槽位 / \(N\) |
| **Competitor Share** | 含**任一**登记竞品提及的槽位 / \(N\)（可另给 per-competitor 明细，不占 P0 主指标） |

**分母规则：** 仅计 `parse_status=ok` 的槽位；`unresolved` 品牌不计入 Mention 分子。  
**禁止：** 跨 run 静默混合；展示指标必须绑定 `geo_run_id`。

---

## 8. API 概览（权威在 M0 `OPENAPI_PHASE3.md`）

前缀一律：`/api/v1/sites/{site_id}`

| 组 | 端点 |
| --- | --- |
| Backlinks | `POST /backlinks/imports` · `GET /backlinks/imports` · `GET /backlinks/imports/{id}` · `GET /backlinks/edges` · `GET /backlinks/coverage` · `GET /backlinks/gaps`（差集预览，只读） |
| GEO Bank | `GET /geo/question-banks` · `POST /geo/question-banks` · `POST /geo/question-banks/{id}/publish` |
| GEO Runs | `POST /geo/runs` · `GET /geo/runs` · `GET /geo/runs/{id}` · `PUT /geo/runs/{id}/answers` · `POST /geo/runs/{id}/close` · `GET /geo/runs/{id}/metrics` |
| Diagnosis | 既有 runs；响应层 6 / GEO 分组变化（契约增量） |
| Agent | 既有；`task_type` 枚举扩展 |

错误语义对齐二期：门禁不足 → finding 级 blocked；导入格式错误 → 422；跨站 → 404/403；限额仅影响 suggestion/chat。

---

## 9. 前端范围

| 页面 | 变更 |
| --- | --- |
| `DiagnosisPage` | 层 6 展示真 findings；去掉「未实现」唯一占位文案；证据可跳转 Backlinks 覆盖 |
| **`VisibilityPage`（新）** | 问题库、采集 run、粘贴回答、三指标、Gap 列表、历史 run |
| `Data Sources` / `Sync Jobs` | 外链导入入口与 job 状态；不伪装成 Google OAuth「已自动外链同步」除非 P1 `gsc_api` 真接通 |
| `AssistantPage` | 可问答已导入外链/已完成 GEO run（上下文契约增量） |
| i18n | 中英；findings 模板中文权威（同二期） |

---

## 10. 可靠性与安全

M0 必须冻结 `AUTHORITY_GEO_RELIABILITY_MATRIX.md`（建议规模 30–40 场景），至少覆盖：

- 导入幂等 / 坏 CSV / 超大文件拒绝  
- URL 规范化与 identity 未匹配  
- 竞品 key 缺失时 GAP 规则 blocked  
- 外链 coverage 缺失时 R4 blocked 非 not_implemented  
- GEO 槽位 write-once；关闭后禁止改 raw answer  
- 结果快照 write-once；指标只读快照  
- 跨站隔离；Prompt injection：粘贴的 AI 回答视为不可信数据  
- Agent 新 task_type 状态机不回归  

出站：P0 无新增外部 AI 采集出站；CSV 仅上传入口。P1 半自动采集器须单独 egress 文档。

---

## 11. 风险与开放问题

| 风险 / 问题 | 缓解 / 评审选项 |
| --- | --- |
| GSC 无完整 Links API | 已用 `gsc_export` 主路径；P1 预留 `gsc_api` |
| CSV 新鲜度导致误导 | coverage 展示 imported_at；建议文案强制「基于导入日期」 |
| GEO 人工粘贴规模小 | v1 接受；问题库建议 15–40 条；平台先 2–3 个 |
| 解析假阳性/假阴性 | P0 确定性规则 + unresolved；人工可在 UI 标记（P1） |
| 与「一期半」内容指标争论 | 本文明确不纳入；评审若反对 → 拆项目 |
| 规则编号 R5-GEO vs 层 6 | GEO 为并行观测域，报告分组独立 |

**开放问题（冻结前必须勾选关闭）：**

1. GSC 导出列映射以哪一种官方导出模板为准？（需附样例文件到 `docs/qa/fixtures/`）  
2. v1 支持哪些 GEO platforms 枚举？（建议：`chatgpt` / `gemini` / `perplexity` / `other`）  
3. GEO findings 是否写入同一 `diagnosis_runs`，还是独立 `geo_diagnosis` 再投影到 Agent？（推荐：**独立 geo run 指标 + 可选「从最新 geo 快照生成 findings」任务**，避免污染 SEO 因果链层序）  
4. 竞品外链 CSV 最小列集？

---

## 12. M0 冻结包清单（执行前强制）

| 文档 | 内容 |
| --- | --- |
| 本文 `2026-12-15-phase3-authority-geo-design.md` | 范围/架构/红线 |
| `DATA_DICTIONARY_PHASE3.md` | 新表字段、UK、write-once、FK |
| `OPENAPI_PHASE3.md` | 端点契约 |
| `AI_DIAGNOSIS_RULES_PHASE3.md` | R4/R5 15 字段规格 |
| `BACKLINK_IMPORT_CONTRACT.md` | CSV schema、source 枚举、幂等、错误码 |
| `GEO_COLLECTION_CONTRACT.md` | 问题库、run 状态机、解析规则、指标公式 |
| `AGENT_TASK_CONTRACT` 增量 | 新 task_type + 禁止自动外联声明 |
| `CHAT_CONTEXT_CONTRACT` 增量 | 外链/GEO 可问范围与反编造 |
| `AUTHORITY_GEO_RELIABILITY_MATRIX.md` | 场景冻结 |
| `docs/ops/QUEUE_CONTRACTS_PHASE3.md` | 导入/解析队列 |
| `docs/ops/retention-and-site-delete-phase3.md` | 保留期与删站 |

**冻结声明条件：** 第三方评审关闭 §11 开放问题；一期/二期冻结语义检查通过；样例 CSV + 样例 GEO 回答夹具入库。

---

## 13. 评审记录

| 轮次 | 评审人 | 结论 | 待办 |
| --- | --- | --- | --- |
| v0.1 | 待第三方 Agent | 草案 | 关闭 §11 开放问题后升 v0.2 / 冻结 |

---

## 14. 给第三方评审 Agent 的阅读顺序

1. 本文 §1–2（边界）→ §4.1（GSC 约束）→ §6–7（规则与指标）  
2. 总执行文档 `plans/2026-12-15-phase3-authority-geo.md`  
3. 对照二期 `specs/2026-12-04-ai-growth-engine-design.md` §2.2 原「三期候选」是否被诚实落地且未偷加自动执行  
4. 输出：范围漏洞、与一/二期冲突、不可实现承诺、验收缺口、建议修改列表（按 P0/P1）
