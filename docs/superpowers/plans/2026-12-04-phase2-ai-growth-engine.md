# AI Growth Engine（二期：SEO 诊断 + AI Chat + Agent 编排）Implementation Plan

> **For agentic workers:** 延续一期 `2026-11-30-data-foundation.md` 的执行纪律。  
> **禁止**单 Agent 跑完 T1–T16；按四里程碑验收。  
> **禁止**在一期冻结语义（LPV rankable / head stale 409 / 快照不可变 / coverage / 审计）之上重新定义或绕过；二期只能消费与扩展。  
> **流程硬门禁：** **M0 二期设计冻结包**全部评审合并后，才允许开始 **任何实现**（含 T1）。本计划内表摘要 ≠ 字典完成。

**Goal:** 在一期 Website Intelligence 数据基础层之上交付 AI Growth Engine：SEO 诊断引擎（因果链规则）→ AI Chat（有据问答）→ Agent 建议/审批编排（Human-in-the-loop）。

**Architecture:** 完全复用一期栈（FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL 16 + Redis 7 + ARQ + React 18/Vite/TS），新增：DeepSeek LLM Provider 层、诊断规则引擎（ARQ 异步 run）、Chat 会话（SSE 流式）、Agent 建议任务状态机（只建议、不执行）。

**Tech Stack:** 同一期 + DeepSeek API（Chat Completions，唯一 LLM 供应商，禁止接入 OpenAI）。

**Spec:** M0 冻结后落 `docs/superpowers/specs/2026-12-xx-ai-growth-engine-design.md`（M0 任务 T0 产出）。  
**战略来源：** `docs/superpowers/计划.md`（30 Moves 诊断因果链、Agent 分工、Human-in-the-loop 三警告）与一期计划「仍开放」节。

## 二期范围定义

| 能力 | 内容 | 对应一期数据基础 |
| --- | --- | --- |
| **SEO 诊断引擎** | 因果链规则（技术可达 → 关键词内耗 → 意图/CTR → 内容薄弱 → 内链 → 外链），产出带证据引用的 findings | `page_value_rows` / `gsc_*_daily` / `ga4_conversion_daily` / `crawl_urls` / `url_relations` / `source_date_coverage` |
| **AI Chat** | 站点数据上下文问答，回答必须引用数据行（反编造），数据不足必须明示 | 全部可读表 + 诊断 findings |
| **Agent 建议编排** | 诊断结果 → 汇总去重 → 生成建议任务 → 人工审批；**AI 永不直接修改站点数据或对外发布** | `audit_events` / `site_config_versions` |
| **成本治理** | LLM 用量计量与每站点每日限额 | Redis（沿用 INCRBY 限额模式） |

**明确不做（范围外，三期候选）：** GEO Citation Gap / AI 可见度监测（需外部 AI 平台探测基建，一期无此数据源）；自动执行站内修改、自动发布、外链建设自动化；CRM/多租户计费。

## 设计原则（源自 计划.md 三警告 + 一期约束，M0 文档必须逐条落实）

1. **Human-in-the-loop：** AI 仅产出建议（finding → 建议 brief → 审批），系统内不存在任何「AI 输出直接写站点业务数据」的代码路径；所有建议变更留痕 `audit_events`。
2. **因果链诊断顺序固定：** 每条 finding 必须归属因果链层（1 技术可达 → 2 内耗 → 3 意图/格式 → 4 内容 → 5 内链 → 6 外链）；报告按层排序，禁止跳层建议（如未排除收录问题就先建议外链）。
3. **AI 是研究/执行工具，不是第一手经验替代者：** 建议模板要求「证据字段必填 + 用户补充真实经验字段」，禁止建议含编造数据。
4. **反编造：** Chat 每个数据断言必须带 citation（表/行 ID/快照指纹）；无对应数据行时必须回答「数据不足」，禁止用 LLM 参数记忆填充站点事实。
5. **成本可控：** 每站点每日 LLM 调用限额（Redis INCRBY），超限返回明确错误；全部调用记录 token 用量与成本；诊断/建议/Chat 分开计数。
6. **阈值可配置：** 诊断规则阈值（如 CTR 低于 X、内链少于 Y、query 竞争 URL 数 ≥ Z）全部配置化，禁止硬编码；阈值变更记入 config 版本。
7. **复用一期一致性语义：** `site_value_head` stale 时诊断与 Chat 数据断言一律 409 `head_stale`；诊断 run 落不可变快照（evidence 指纹），输入变更后旧报告标注过期而非篡改。
8. **LLM 失败降级：** DeepSeek 超时/限流/宕机时，诊断规则部分照常出报告（规则不依赖 LLM），仅「建议生成/Chat」降级为不可用，并写审计。

## 二期新增数据模型（仅分层摘要；权威字段级定义以 M0 冻结字典增量为准）

| 表 | 层 | 说明 |
| --- | --- | --- |
| `llm_usage_events` | 治理 | 每次 LLM 调用：site、用途（diagnosis/chat/suggestion）、tokens、成本、模型、耗时；append-only |
| `diagnosis_runs` | 诊断 | 一次诊断 run：evidence 指纹、状态（queued/running/complete/failed）、规则集版本 |
| `diagnosis_findings` | 诊断 | 单条发现：因果链层、规则 ID、severity、证据引用（JSON：表+行 ID+数值）、状态（open/acknowledged/dismissed/superseded）；run 不可变，重跑产生新 findings 并把旧的同规则 open 项置 superseded |
| `chat_sessions` / `chat_messages` | 对话 | 会话与消息；消息带 citations JSON 与上下文装配指纹 |
| `agent_tasks` | 编排 | 建议任务：来源 finding、类型（建议 brief / 更新计划 / 竞品观察清单）、状态机 `proposed → approved → dismissed / done / failed`、审批人、审计引用 |

## 里程碑

| M | Tasks | 验收 | 进度 |
| --- | --- | --- | --- |
| **M0** | T0 设计冻结包 | 6 份二期冻结文档评审通过；一期冻结语义未被修改 | 待开始 |
| M1 | T1–T4 | LLM Provider 可用且限额生效；诊断证据装配含 head_stale 门禁；迁移可空库升级 | 待开始 |
| M2 | T5–T8 | 三组规则集在夹具站点全绿；findings 带可追溯证据；重跑幂等 | 待开始 |
| M3 | T9–T12 | Chat 有据回答（citation 校验）；建议任务全走审批；AI 零站点写入 | 待开始 |
| M4 | T13–T16 | 编排闭环；新增两页双语 UI；验收夹具 + 手工清单 | 待开始 |

**并行（M0 通过后）：**  
T1∥T2∥T3 串行依赖：T3←M0 字典；T1、T2 可并行开发（T2 依赖一期模型，无新表）；T4←T2+T3+T1。T5←T4；T6/T7/T8←T5 可并行。T9←T3+T1；T10←T9；T11←T5+T8+T1；T12←T3+T11。T13←T12；T14←T13+T11；T15←T14（对照冻结 OpenAPI）；T16←T15+T9 合入，最后收口。

## 页面范围

现五页工作台不变；**新增两页**：`Diagnosis`（诊断报告：因果链分组 findings + 证据展开 + 建议/审批区 + Agent 任务清单）与 `Assistant`（AI Chat）。请求与缓存 key 必须含 `siteId`；i18n 中英双语遵循一期方案。

## 文件结构（增量）

```
apps/api/app/llm/{deepseek_client,usage_limits,prompts}.py
apps/api/app/models/{diagnosis,chat,agent_ops}.py
apps/api/app/schemas/{diagnosis,chat,agent}.py
apps/api/app/api/routes_{diagnosis,chat,agent}.py
apps/api/app/services/{evidence_builder,diagnosis_engine,rules_*.py,chat_context,agent_orchestrator}.py
apps/api/app/workers/tasks_diagnosis.py
apps/web/src/pages/{DiagnosisPage,AssistantPage}.tsx
docs/superpowers/design-freeze/{AI_DIAGNOSIS_RULES,CHAT_CONTEXT_CONTRACT,AGENT_TASK_CONTRACT,LLM_PROVIDER_CONTRACT}.md
docs/qa/manual-ai-checklist.md
```

---

## M0 — 二期设计冻结包（T0，实现前强制）

| 文档 | 内容要求 |
| --- | --- |
| `AI_DIAGNOSIS_RULES.md` | 规则字典：每规则 ID、因果链层、输入表与查询语义、判定逻辑、可配置阈值默认值、severity 分级、建议模板、去重/superseded 规则 |
| `CHAT_CONTEXT_CONTRACT.md` | 上下文装配清单与 token 预算、citation JSON 格式、反编造约束（system prompt 契约）、SSE 事件协议 |
| `AGENT_TASK_CONTRACT.md` | 任务类型枚举、状态机迁移合法性、审批门禁、「禁止自动执行」白名单表述、审计字段 |
| `LLM_PROVIDER_CONTRACT.md` | DeepSeek 模型/参数/超时/重试、限额与降级行为、密钥管理（复用 `token_crypto` 加密）、成本计量口径 |
| `DATA_DICTIONARY.md` 增量 | 上表 5 张新表字段级定义 + 索引/UK/FK/ON DELETE |
| `openapi-frozen.md` 增量 | 新端点契约（见各任务接口） |

**冻结声明条件：** 与一期 M0 相同（无「同理/待定」缺口、人工评审勾选）。  
**一致性检查项：** 增量字典不得修改一期既有表定义；新表引用 `site_value_head` / `page_value_snapshots` 只读。

---

### Task 0: 二期设计冻结包

**目标：** 产出并评审上表 6 份文档；确认一期冻结包零改动。  
**不做：** 任何代码。

- [ ] 撰写 6 份文档 → 人工评审 → 合入 `docs/superpowers/design-freeze/` 并同步实现期副本
- [ ] 验收：评审清单全勾；`git diff` 确认一期冻结文档未变更

---

### Task 1: DeepSeek LLM Provider 层

**目标：** 统一 LLM 入口：客户端（超时/指数退避/限流识别）、每站点每日限额（Redis INCRBY，超限明确报错）、`llm_usage_events` 落库、密钥加密存储。  
**不做：** Chat/诊断业务逻辑；多供应商抽象（只有一个 DeepSeek）。

**Files:** `apps/api/app/llm/{deepseek_client,usage_limits}.py`, `apps/api/app/config.py` 增量, `apps/api/tests/test_llm_provider.py`

**依赖：** M0（字典增量）  
**接口：** `complete(site_id, purpose, messages, ...) -> LLMResult`；限额超限 → `LLMQuotaExceeded`
- [ ] 写失败测试 → 实现 → 绿（限额/超时/429 降级/用量落库）
- [ ] 验收：断网/错 key 时调用失败且不产生脏用量行；限额次日自动恢复

---

### Task 2: 诊断证据装配层（Evidence Builder）

**目标：** `site_id → EvidenceSnapshot`：LPV head 行（含 rankable 过滤）、GSC 页面/查询时序（28 日窗口）、GA4 转化、crawl 摘要（终态/fetched）、url_relations 入度、coverage 完整性；输出内容指纹（不可变证据快照）。  
**不做：** 判定逻辑（属规则引擎）；LLM。

**Files:** `apps/api/app/services/evidence_builder.py`, `apps/api/tests/test_evidence_builder.py`

**依赖：** 一期模型（无新表，可与 T1 并行）  
**接口：** head stale → 抛 `HeadStale`（上层映射 409 `head_stale`）
- [ ] 写失败测试 → 实现 → 绿（含缺 GSC 日/unknown 状态/缺行≠0 语义透传）
- [ ] 验收：同输入同指纹；任一来源变更指纹变化

---

### Task 3: 二期增量 ORM + Migration

**目标：** 严格按 M0 字典增量实现 `llm_usage_events` / `diagnosis_runs` / `diagnosis_findings` / `chat_sessions` / `chat_messages` / `agent_tasks` 模型与 Alembic 迁移。  
**不做：** 发明字典外字段。

**闸门：** 偏离字典 → 拒绝；缺口 → 回 M0。  
**Files:** `apps/api/app/models/{llm,diagnosis,chat,agent_ops}.py`, `alembic/versions/0006_*.py`, `apps/api/tests/test_migrations_phase2.py`

**依赖：** M0；T1/T2 仅需 models 之外部分先行
- [ ] 空库 `alembic upgrade head` 全链通过；`Base.metadata` vs `information_schema` 全表 diff 零缺失
- [ ] 验收：一期 23 个测试模块不回归

---

### Task 4: 诊断 ARQ 任务

**目标：** `run_diagnosis_job`：入队 → 领取（条件 UPDATE 防并发重领）→ 证据装配 → 规则引擎 → findings 落库 → 状态机终态；入队失败置 failed；复用一期 worker 注册/会话模式。  
**不做：** 规则本体（T5–T8 注入）。

**Files:** `apps/api/app/workers/tasks_diagnosis.py`, `apps/api/app/workers/enqueue.py` 增量, `apps/api/tests/test_diagnosis_job.py`

**依赖：** T2+T3（T1 仅建议生成需要，可后接）
- [ ] 写失败测试 → 实现 → 绿（双 worker 并发零重领；失败重试上限与终态）
- [ ] 验收：head stale 时任务终态 failed（reason=head_stale）而非半成品报告

---

### Task 5: 诊断规则引擎框架

**目标：** 规则注册表（ID/因果链层/输入/阈值/模板）、执行器（按证据快照只读评估）、findings 写入（同规则旧 open 项置 superseded）、阈值配置读取（site config 版本化）。  
**不做：** 具体规则实现；LLM。

**Files:** `apps/api/app/services/{diagnosis_engine,rules_base}.py`, `apps/api/tests/test_diagnosis_engine.py`

**依赖：** T4
- [ ] 写失败测试 → 实现 → 绿（规则抛异常不炸整 run；重跑幂等/superseded 语义）
- [ ] 验收：findings 因果链层必填且合法；证据引用 JSON 结构校验

---

### Task 6: 规则集 R1 — 技术可达（因果链层 1）

**目标：** crawl 终态 failed/ssrf_blocked/blocked-by-robots 的 money page 清单；GSC 有行但 crawl 0 次；coverage 缺日导致窗口不可排名提示。  
**Files:** `apps/api/app/services/rules_tech.py`, `apps/api/tests/test_rules_tech.py`  
**依赖：** T5
- [ ] 夹具站点触发全部规则命中与未命中两态
- [ ] 验收：证据引用含 crawl_url 行 ID 与终态原因

---

### Task 7: 规则集 R2 — 关键词内耗与 CTR（因果链层 2–3）

**目标：** 同 query 多 URL 竞争（`gsc_query_page_daily`，阈值 Z 起）；高曝光低 CTR（阈值 X，分位数基线可配置）；排名 11–20 机会位清单。  
**Files:** `apps/api/app/services/rules_keywords.py`, `apps/api/tests/test_rules_keywords.py`  
**依赖：** T5
- [ ] 内耗/CTR/机会位各至少 1 命中夹具
- [ ] 验收：阈值改配置后结果变化且 config 版本记录

---

### Task 8: 规则集 R3 — 内容与内链（因果链层 4–5）

**目标：** 薄内容（crawl 字数/结构 vs LPV 排名与价值）；内链不足（url_relations 入度 vs 同层页面中位数）；价值掉榜页面时序归因提示（rankable→掉榜窗口的来源日缺失检查）。  
**Files:** `apps/api/app/services/rules_content.py`, `apps/api/tests/test_rules_content.py`  
**依赖：** T5
- [ ] 夹具覆盖薄内容/低入度/掉榜三场景
- [ ] 验收：外链层（6）规则**不在二期实现**，报告外链区块显示「待三期」占位

---

### Task 9: Chat 会话 API + SSE

**目标：** 会话/消息 CRUD + 流式问答；上下文装配器按 `CHAT_CONTEXT_CONTRACT.md`（站点摘要 + Top LPV 行 + 相关 findings 检索），token 预算裁剪；`chat_messages` 落 citations 与装配指纹。  
**不做：** 直接执行任何写操作工具。

**Files:** `apps/api/app/api/routes_chat.py`, `apps/api/app/services/chat_context.py`, `apps/api/app/llm/prompts.py`, `apps/api/tests/test_chat_api.py`  
**依赖：** T3+T1
- [ ] SSE 事件协议对照冻结契约测试；限额超限 → 明确 4xx
- [ ] 验收：head stale 时上下文数据断言拒绝（409）

---

### Task 10: 引用与反编造校验

**目标：** 回答后置校验器：抽取回答中的站点事实断言 → 与 citations 对账；无 citation 支撑的数值断言 → 打标 `unverified` 并在 UI 显著提示；「数据不足」路径测试。  
**Files:** `apps/api/app/services/chat_verify.py`, `apps/api/tests/test_chat_verify.py`  
**依赖：** T9
- [ ] 编造数值断言必被抓取；纯解释性文本不误报
- [ ] 验收：校验失败不阻断回答但必须降级标注（审计留痕）

---

### Task 11: 诊断建议生成（finding → 建议 brief）

**目标：** 对 open finding 批量生成建议 brief（DeepSeek，用途计数 suggestion）；brief 含「证据（自动填充）+ 真实经验补充位（留空给用户）」；产出直接落 `agent_tasks(proposed)`。  
**Files:** `apps/api/app/api/routes_diagnosis.py`（生成端点）, `apps/api/app/services/agent_orchestrator.py` 部分, `apps/api/tests/test_suggestion_generation.py`  
**依赖：** T5+T8+T1
- [ ] 写失败测试 → 实现 → 绿（限额/失败降级为任务 failed 而非半文本）
- [ ] 验收：brief 模板无编造数据字段；每站点每日 suggestion 限额生效

---

### Task 12: 审批工作流

**目标：** `agent_tasks` 状态机端点：approve / dismiss / reopen；迁移合法性校验；全部写 `audit_events`；**仓库内不存在任何将 agent_tasks 变更直接应用于站点业务表的代码路径**。  
**Files:** `apps/api/app/api/routes_agent.py`, `apps/api/tests/test_agent_approval.py`  
**依赖：** T3+T11
- [ ] 非法迁移（如 dismissed→approved 直跳）422
- [ ] 验收：全链审计事件可追溯（who/when/task/迁移）

---

### Task 13: Agent 任务模型 API 收口

**目标：** 任务列表（按 site/状态/因果链层过滤）、详情（含来源 finding 与证据展开）、批量 propose 去重约束（同 finding 同类型仅一条 open）。  
**Files:** `apps/api/app/api/routes_agent.py` 增量, `apps/api/tests/test_agent_api.py`  
**依赖：** T12
- [ ] 去重约束测试；分页与排序契约对照 OpenAPI
- [ ] 验收：未登录/跨站访问 401/404 语义与一期一致

---

### Task 14: Manager 编排器

**目标：** 诊断 run complete 后汇总：findings 按因果链排序、跨规则去重（同页面同问题合并）、产出「本轮优先级任务清单草稿」（仅 proposed，待人工批准）；不在同轮重复建议。  
**Files:** `apps/api/app/services/agent_orchestrator.py`, `apps/api/tests/test_orchestrator.py`  
**依赖：** T13+T11
- [ ] 混合 findings 夹具 → 清单因果链有序、无重复
- [ ] 验收：编排失败不影响诊断 run 终态

---

### Task 15: 前端 Diagnosis 页

**目标：** 诊断报告视图：run 状态、因果链分组 findings（severity 色阶）、证据展开（引用行跳转 Pages/Data Sources 对应数据）、建议/审批操作、Agent 任务清单区块；head stale 409 复用一期提示组件。  
**Files:** `apps/web/src/pages/DiagnosisPage.tsx`, 路由/i18n/api hooks 增量, 组件测试  
**依赖：** T14（对照冻结 OpenAPI）
- [ ] vitest 覆盖渲染/操作/409 分支；双语 key 完整
- [ ] 验收：siteId 缓存隔离与一期一致

---

### Task 16: 前端 Assistant 页 + 验收收口

**目标：** Chat 页（SSE 流式渲染、citation 徽标、unverified 显著提示、数据不足态）；i18n；`docs/qa/manual-ai-checklist.md`（限额/降级/审批链/反编造人工核验项）与验收夹具（夹具站点 + 预置 findings + 预期报告）。  
**Files:** `apps/web/src/pages/AssistantPage.tsx`, `docs/qa/manual-ai-checklist.md`, `docs/qa/manual-deferral-template.md` 增量  
**依赖：** T15+T9 合入，最后收口
- [ ] vitest 全绿；后端全测试套回归零失败
- [ ] 验收：手工清单真实站点走通「诊断 → 建议 → 审批」闭环；AI 全程零站点写入

---

## 里程碑验收标准（整体 Definition of Done）

1. 空库迁移链一期+二期全通过，33+6 表与字典零偏差。
2. 真实站点（bebcare 或等价）手工清单：诊断报告因果链有序、每条 finding 证据可点开核对、建议审批闭环、Chat 回答 citation 可核对。
3. 断 DeepSeek：诊断规则照常出报告；Chat/建议明确降级；审计留痕。
4. 全部 LLM 调用可在 `llm_usage_events` 按站点/用途对账，限额真实生效。
5. 代码检索证明：无 AI 输出直接写 `site_config_versions` / `business_profiles` / `money_pages` 等站点业务表的路径。

## 与一期遗留项的关系

一期遗留（Crawl 非 fake-IP 网络重跑、bebcare 重新 OAuth）**属于运维收尾，不阻塞二期开发**；但 R1 规则的爬虫证据与 Chat 的数据断言依赖同步数据新鲜度，验收阶段需先解决这两项。
