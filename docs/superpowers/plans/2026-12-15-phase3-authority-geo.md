# Authority & GEO Engine（三期：外链诊断 + GEO 可见度）Implementation Plan

> **Version:** v0.2（2026-12-15）——吸收二轮评审：外链 generation 钉住、potential_backlink_gap、Competitor Mention Rate、GEO 覆盖率与测量环境、P0 确定性解析。**仍为草案，未冻结，禁止开工。**  
> **文档结构（方案 2）：** 本文件 = **总执行文档**；细节在 `plans/phase3-execution/`；设计权威 = `specs/2026-12-15-phase3-authority-geo-design.md` **v0.2**。  
> **For agentic workers（冻结后）：** 禁止单 Agent 跑完 M0–M3；禁止改一/二期冻结语义；**禁止**与 `main` Reddit 三期混实施。  
> **流程硬门禁：** M0 冻结包 + OQ1–OQ6 关闭后才允许 T1+。

**Goal:** 外链数据面（按 generation）+ 层 6 真规则（含潜在差集机会）+ GEO 人工采集与 Mention / Citation / Competitor Mention Rate（含覆盖率门禁）；HITL 建议；不自动外联。

**Architecture:** 复用 FastAPI + PostgreSQL + Redis/ARQ + React。新增 Backlink ingest、GEO collection run 状态机、R4/R5 规则、Visibility 页；诊断证据钉住扩展；Agent `task_type` 扩展。

**Tech Stack:** 同一/二期。无新 LLM 供应商。GEO v1 **不**调用外部 AI 平台 API。

**Spec:** `docs/superpowers/specs/2026-12-15-phase3-authority-geo-design.md`（v0.1）  
**战略来源：** `docs/superpowers/计划.md`（外链 24–27；Citation Gap；三指标）

---

## 已锁定产品决策（评审勿静默改写）

| ID | 决策 |
| --- | --- |
| D1 | 外链 + GEO 同一期；M1→M2 串行可验收 |
| D2 | `gsc_export` + 竞品 CSV；记录 export_kind / exported_at / coverage_notes；`gsc_api` P1 |
| D3 | 本站诊断 + **potential_backlink_gap**；无 outreach |
| D4 | GEO 人工粘贴；部分关闭暴露 coverage |
| D5 | Mention + Citation + **Competitor Mention Rate** |
| D6 | 总执行文档 + 子计划 |
| D7 | HITL |
| D8 | edges 必带 import_job_id + generation |
| D9 | P0 解析仅确定性规则，无外部 LLM |

---

## 范围定义

| 能力 | 内容 | 依赖 |
| --- | --- | --- |
| **外链数据面** | import jobs、edges、coverage、竞品集 | 一期 identity 只读映射 |
| **层 6 诊断** | `R4-LINK-NEED-001`、`R4-LINK-GAP-001`；移除运行时 `not_implemented` 占位 | 二期 diagnosis engine / evidence_builder |
| **GEO 采集** | 问题库版本、run、raw answers、result snapshot | 业务资料 brand + competitors |
| **GEO 指标** | Mention / Citation / Competitor Mention Rate + 覆盖率 | complete run 快照 |
| **编排** | 新 task_type → 既有审批 | 二期 agent_orchestrator |
| **UI** | Diagnosis 层 6；Visibility 新页；导入入口 | 二期 i18n 模式 |

**明确不做：** 自动外联/发布；付费外链库；全自动 GEO API 采集；AI Referral/Leads；爬虫字数/H2/超链接入度（一期半）；改一/二期冻结语义。

---

## 设计原则（M0 必须逐条落实）

1. **HITL：** AI 只建议；`completed`=人工完成确认；无自动外联代码路径。  
2. **诚实数据源：** 产品与 API 不得声称「已 OAuth 实时同步全部 GSC 外链」，除非 P1 `gsc_api` 真接通；P0 文案为「GSC 外链导入」。  
3. **门禁优于占位：** 无外链覆盖 → R4 `blocked`，不是 `not_implemented`「假装以后再说」。  
4. **GEO 非 SEO 因果层：** GEO 报告独立分组；不插入为因果链层 7。  
5. **快照不可变：** geo result snapshot、诊断 evidence 外链/GEO 钉住 write-once。  
6. **风险信号措辞：** GAP 为 potential；禁止「导入集没有 = 站点没有外链」。  
7. **粘贴内容不可信：** GEO raw 防注入；P0 解析不外发 LLM。  
8. **覆盖率诚实：** 部分采集不得伪装完整基准。  
9. **外链按代钉住：** 诊断不混 generation。  
10. **M1/M2 解耦；一/二期零语义破坏；YAGNI。**

---

## 里程碑总览

| M | 内容 | 验收标准（摘要） | 状态 |
| --- | --- | --- | --- |
| **M0** | 设计冻结包 | OQ1–OQ6 关闭；字典/OpenAPI/规则/导入/GEO 契约 + 矩阵 + 夹具 | **v0.2 草案（二轮 8/10，未冻结）** |
| **M1** | 外链数据面 + R4 规则 + Diagnosis 层 6 | 导入幂等；NEED/GAP 夹具 hit/miss/blocked；真站可导入 GSC 导出并出层 6 finding；占位规则下线 | 未开始 |
| **M2** | GEO 问题库 + 采集 run + 三指标 + Visibility | run 状态机；指标公式夹具；无 run 不伪报；Visibility 双语 | 未开始（门禁：M1 PASS） |
| **M3** | Agent 编排打通 + Chat 上下文增量 + 可靠性矩阵执行 + 手工清单 | 新 task_type 全状态机；跨站隔离；矩阵全绿；manual checklist | 未开始（门禁：M1+M2 PASS） |

```
M0 冻结 ──► M1 外链（可独立上线）──► M2 GEO ──► M3 编排/验收收口
```

---

## 文件结构（增量）

```
docs/superpowers/specs/2026-12-15-phase3-authority-geo-design.md
docs/superpowers/plans/2026-12-15-phase3-authority-geo.md          # 本文件
docs/superpowers/plans/phase3-execution/
  LEDGER.md
  M1-backlinks-plan.md
  M2-geo-plan.md
  M0-freeze-checklist.md
docs/superpowers/design-freeze/
  DATA_DICTIONARY_PHASE3.md
  OPENAPI_PHASE3.md
  AI_DIAGNOSIS_RULES_PHASE3.md
  BACKLINK_IMPORT_CONTRACT.md
  GEO_COLLECTION_CONTRACT.md
  AUTHORITY_GEO_RELIABILITY_MATRIX.md
  # AGENT_TASK / CHAT_CONTEXT 以 PHASE3 增量附录或补丁节形式，禁止改写二期正文语义
docs/ops/QUEUE_CONTRACTS_PHASE3.md
docs/ops/retention-and-site-delete-phase3.md
docs/qa/fixtures/backlinks/          # GSC export + competitor CSV 样例
docs/qa/fixtures/geo/                # 问题库 + 样例回答
docs/qa/manual-authority-geo-checklist.md

apps/api/app/models/backlink*.py
apps/api/app/models/geo*.py
apps/api/app/services/backlink_import.py
apps/api/app/services/geo_collection.py
apps/api/app/services/geo_metrics.py
apps/api/app/services/rules_backlinks.py
apps/api/app/services/rules_geo.py
apps/api/app/api/routes_backlinks.py
apps/api/app/api/routes_geo.py
apps/api/app/workers/tasks_backlink_import.py
apps/api/app/workers/tasks_geo_parse.py
apps/api/alembic/versions/*_phase3_*.py

apps/web/src/pages/VisibilityPage.tsx
apps/web/src/pages/DiagnosisPage.tsx          # 层 6 增量
apps/web/src/pages/DataSourcesPage.tsx        # 导入入口增量
```

---

## M0 — 设计冻结（T0）

**目标：** 第三方评审通过后，产出可执行的冻结包；关闭设计 §11 开放问题。

### M0 交付物

| # | 文档 | 最低通过标准 |
| --- | --- | --- |
| 1 | 设计规格升为 **已冻结** | OQ1–OQ6 关闭并写入正文 |
| 2 | `DATA_DICTIONARY_PHASE3.md` | 全部新表字段、UK、CHECK、write-once 触发器语义 |
| 3 | `OPENAPI_PHASE3.md` | 请求/响应/错误码；路径前缀 `/api/v1/sites/{site_id}` |
| 4 | `AI_DIAGNOSIS_RULES_PHASE3.md` | R4/R5 每条 15 字段；默认阈值；limitations |
| 5 | `BACKLINK_IMPORT_CONTRACT.md` | source 枚举；GSC 导出列映射；幂等键；大小限制 |
| 6 | `GEO_COLLECTION_CONTRACT.md` | 状态机；platforms 枚举；解析规则；指标公式 |
| 7 | Agent / Chat 增量契约 | 新 task_type；可问/不可问清单 |
| 8 | `AUTHORITY_GEO_RELIABILITY_MATRIX.md` | ≥30 场景预期 |
| 9 | 队列 / 保留运维增量 | 入队失败、租约、TTL、删站级联 |
| 10 | 样例夹具 | `docs/qa/fixtures/backlinks/*`、`geo/*` |
| 11 | `phase3-execution/M0-freeze-checklist.md` | 签字栏 |

### M0 必须关闭的开放问题

- [ ] **OQ1** GSC 导出列映射 + 样例（含 export_kind）  
- [ ] **OQ2** GEO platforms 枚举  
- [ ] **OQ3** GEO findings 路径  
- [ ] **OQ4** 竞品 CSV 最小列集  
- [ ] **OQ5** edges 世代策略（推荐整代替换保留旧代）  
- [ ] **OQ6** coverage_rate 默认门槛（建议 0.8）  

### M0 不做

任何业务代码、迁移、UI。**文档写好 ≠ 授权开工。**

**验收：** 设计 §13 签字冻结；本计划改为「M0 已冻结——允许启动 M1」。

---

## M1 — 外链（子计划：`phase3-execution/M1-backlinks-plan.md`）

**门禁：** M0 已冻结。

### M1 任务切片（总览；细节与 TDD 步骤写在子计划）

| Task | 名称 | 产出 |
| --- | --- | --- |
| T1 | ORM + Alembic 外链表 | 空库可 upgrade；UK/触发器夹具 |
| T2 | CSV 解析器 + import job 状态机 | 坏文件 422；幂等重导；audit |
| T3 | Edges API + coverage API | OpenAPI 对齐；跨站隔离测试 |
| T4 | Evidence builder 外链块 | 钉 generation/fingerprint；缺失 → availability false |
| T5 | `R4-LINK-NEED-001` | 15 字段规格实现；hit/miss/blocked 夹具 |
| T6 | `R4-LINK-GAP-001` | 竞品集差集夹具；无 competitor set → blocked |
| T7 | 移除运行时 `R4-LINK-EXT` 占位 | 新 ruleset_version；历史 run 可复现旧语义 |
| T8 | Diagnosis UI 层 6 + Data Sources 导入 | 双语；不出现「未实现」作为唯一层 6 态 |
| T9 | M1 验收夹具 + 手工清单 A 段 | 真站导入至少一份 GSC 导出 |

### M1 验收标准（PASS / FAIL）

1. 夹具：NEED、GAP 各至少 1 hit + 1 miss + 1 blocked。  
2. 无 coverage 时层 6 为 `blocked(backlink_coverage_missing)`，**无** `not_implemented`。  
3. 同一 CSV 重导不复制边（幂等）。  
4. 证据快照含外链钉；重开历史报告数值不变。  
5. 代码检索：无 outreach / 自动外链写入。  
6. 手工：运营可从 UI 完成一次 `gsc_export` 导入并在 Diagnosis 看到层 6 finding 或明确 blocked 原因。

### M1 明确延后

- `gsc_api` 自动同步实现（仅保留接口/source 枚举）。  
- GEO 任何代码。

---

## M2 — GEO（子计划：`phase3-execution/M2-geo-plan.md`）

**门禁：** M1 PASS（或 CONDITIONAL PASS 且外链主路径可用）。

### M2 任务切片

| Task | 名称 | 产出 |
| --- | --- | --- |
| T10 | ORM + 迁移 GEO 表 | write-once answers/snapshots |
| T11 | 问题库版本 API + publish | 不可变版本；中文问题为主 |
| T12 | Collection run 状态机 + 粘贴 API | 槽位矩阵；close 条件 |
| T13 | 解析器（确定性规则）+ result snapshot | mention/citation/competitor；unresolved |
| T14 | Metrics API | 三指标公式夹具；绑定 run_id |
| T15 | GEO 规则或「生成 findings」管道（按 OQ3） | 无 run → blocked；有 run 可出 Gap |
| T16 | `VisibilityPage` 双语 | 问题库 / 粘贴 / 指标 / Gap / 历史 |
| T17 | M2 验收夹具 + 手工清单 B 段 | 完整跑通一次人工采集 |

### M2 验收标准

1. 指标夹具：Mention/Citation/Competitor Mention Rate + coverage 与手工计算一致。  
2. 未 complete 的 run 不可返回「正式」指标（409/422 契约冻结）。  
3. 关闭后改 answer → 拒绝（write-once）。  
4. 无 geo run 时产品文案/规则为数据不足，非「品牌从未被 AI 提及」。  
5. Visibility 页中英切换可用；siteId 隔离。  
6. raw answers 进入 LLM 上下文时（若 Chat 增量启用）必须按不可信数据边界。

### M2 明确延后

- 半自动/全自动外部 AI 采集器实现（状态机字段可预留 `collector=manual|future_*`）。  
- AI Referral / Qualified Leads。

---

## M3 — 编排、Chat、收口

**门禁：** M1+M2 PASS。

| Task | 名称 | 产出 |
| --- | --- | --- |
| T18 | Agent `task_type` 扩展 + 建议模板 | `backlink_need_brief` / `backlink_gap_brief` / `geo_citation_gap_brief` |
| T19 | Manager 编排纳入 R4/GEO findings | 去重、因果链排序不把 GEO 插入层 7 |
| T20 | Chat 上下文增量 + claims 源 | 仅已导入/已 complete 事实 |
| T21 | 可靠性矩阵执行 | 场景全绿或记 CONDITIONAL 缺口 |
| T22 | `manual-authority-geo-checklist.md` 全勾 | A（外链）+ B（GEO）+ C（Agent） |
| T23 | 更新 `docs/superpowers/README.md` 三期状态 | 进度表 |

### M3 验收标准

1. 从 finding → suggestion → approve → complete 全链路（外链与 GEO 各至少 1 条）。  
2. 批量审批仍逐条 audit。  
3. 跨站 ID 无法引用他站 edges/geo run。  
4. DeepSeek 故障时：导入/解析/诊断规则不受影响；仅 suggestion/chat 降级。  
5. 总执行文档与 LEDGER 标记三期 CONDITIONAL PASS 或 PASS。

---

## 子计划模板要求（写入 `phase3-execution/`）

每个子计划必须包含：

1. 与本总文档 Task 编号对齐的 checkbox 步骤  
2. 关键文件路径  
3. 失败测试 → 最小实现 → 通过 →（冻结后才允许）commit 提示  
4. 验收对照表（映射到本文件 M1/M2 标准）  
5. **禁止事项**复述（自动外联、改一期语义等）

M0 通过后，由执行 Agent 先写 `M1-backlinks-plan.md` / `M2-geo-plan.md` 细步骤，再编码——**本 v0.1 草案阶段不要求细到「每步 2–5 分钟代码块」**，以便第三方先评范围与架构。

---

## 数据模型摘要（实现以字典为准）

见设计 §5。迁移要求：

- 可空库 `alembic upgrade head`  
- 删站级联定义在 retention 文档  
- `backlink_edges` / `geo_raw_answers` / `geo_run_result_snapshots` 含 site_id 复合隔离  

---

## 队列契约摘要

| 队列 | 用途 | 并发 |
| --- | --- | --- |
| `backlink_import` | 解析 CSV | 全局 ≤2；每站 1 |
| `geo_parse` | run 关闭后解析 | 每站 1 |
| （P1）`backlink_gsc_sync` | API 同步 | 预留 |

失败：job 终态 failed + last_error；入队失败语义对齐一期。

---

## 验收与发布门禁

| 门禁 | 条件 |
| --- | --- |
| 开始写代码 | M0 冻结 |
| 宣称「层 6 可用」 | M1 PASS |
| 宣称「GEO 可用」 | M2 PASS |
| 宣称「三期完成」 | M3 PASS 或 CONDITIONAL PASS 且缺口列表公开 |

**两阶段验收（继承二期）：**  
① 夹具/矩阵（不依赖外网）  
② 真站手工（GSC 导出文件 + 人工粘贴回答）

---

## 风险登记（执行视角）

| 风险 | 缓解 |
| --- | --- |
| 评审仍要求 GSC API 自动同步 | 保持 P0=`gsc_export`；P1 单列；拒绝虚假承诺 |
| 运营不愿贴 GEO 回答 | 缩小问题库；平台先 2 个；强调基准报告价值 |
| R4 与「缺外链」误归因 | limitations + 因果链上层未清时建议降权（配置） |
| 范围膨胀到 outreach/付费库 | 总文档「明确不做」；变更须改 D 决策表 |
| 与一期半捆绑争论 | 设计 §1.1 已排除；另立项 |

---

## 给第三方评审 Agent 的检查清单

请输出结构化评审意见（P0 必须修 / P1 建议 / 可接受风险）：

1. **范围一致性：** 是否与 D1–D7、设计「不做什么」一致？有无偷加自动执行？  
2. **可行性：** `gsc_export` 主路径是否说清楚？有无仍暗示不存在的 Links API？  
3. **与二期兼容：** 层 6 占位移除是否保留历史 run 语义？GEO 是否污染因果链层序？  
4. **数据契约：** write-once / 幂等 / 跨站 FK 是否足够硬？  
5. **指标口径：** 三指标分母/分子是否可实现、可测试？  
6. **里程碑门禁：** M1/M2 独立验收是否成立？  
7. **遗漏：** 安全（上传 CSV）、保留期、i18n、配额（若解析用 LLM）？  
8. **OQ1–OQ4：** 是否必须在开工前关闭？有无遗漏开放问题？  

评审结论格式建议：

```
VERDICT: APPROVE | APPROVE_WITH_CHANGES | REJECT
P0_CHANGES: ...
P1_SUGGESTIONS: ...
OPEN_QUESTIONS_LEFT: ...
```

---

## 修订历史

| 版本 | 日期 | 说明 |
| --- | --- | --- |
| v0.1 | 2026-12-15 | 初稿 |
| v0.2 | 2026-12-15 | 二轮：generation / potential_gap / Mention Rate / 覆盖率 / 测量环境 / D9 |

---

## 附录 A — 与二期「三期候选」对照

| 二期原文范围外项 | 三期处置 |
| --- | --- |
| GEO Citation Gap / AI 可见度 | **纳入 M2**（人工采集 + 三指标；Citation Gap 经规则/清单） |
| 外链诊断层 6 | **纳入 M1** |
| 自动执行 / 自动发布 / 外链建设自动化 | **仍禁止** |
| CRM / 多租户计费 | **仍禁止** |

## 附录 B — 决策追溯

| 用户选择 | 映射 |
| --- | --- |
| 范围 C | D1 |
| 外链数据 D | D2（并诚实降级为 gsc_export P0） |
| GEO 采集 D | D4 |
| 外链深度 B | D3 |
| GEO 指标 B | D5 |
| 文档方案 2 | D6 |
