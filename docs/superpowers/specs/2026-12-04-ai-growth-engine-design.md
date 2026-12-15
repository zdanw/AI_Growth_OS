# AI Growth OS — AI Growth Engine（第二期）设计规格

**日期：** 2026-12-09  
**状态：** **已冻结** v0.12（2026-12-09）
**评审记录：** 2026-12-09 — 用户授权交叉审查通过（接入对齐 + 生产级收敛方案 A）；阻塞项已关闭（egress 矩阵 47、R1 快照字段名、API rate_limit fail-open、路径 `/api/v1`、诊断分级门禁）。  
**范围：** 子项目 B — AI Growth Engine（SEO 诊断 + AI Chat + Agent 建议编排）  
**上游依据：** 实施计划 `plans/2026-12-04-phase2-ai-growth-engine.md`（v1.16）；一期冻结包 `design-freeze/`（v1.0，已冻结，本文不得修改其语义）  
**配套冻结文档（M0 一并评审，共 11 份）：** `AI_DIAGNOSIS_RULES.md` · `CHAT_CONTEXT_CONTRACT.md` · `AGENT_TASK_CONTRACT.md` · `LLM_PROVIDER_CONTRACT.md` · `DATA_DICTIONARY_PHASE2.md` · `OPENAPI_PHASE2.md` · `AI_GROWTH_RELIABILITY_MATRIX.md` · 运维增量 `docs/ops/egress-firewall-phase2.md` · `docs/ops/QUEUE_CONTRACTS_PHASE2.md` · `docs/ops/retention-and-site-delete-phase2.md`  
**修订说明（历史记录）：**  
- v0.1–v0.10：见 git 历史（限额账本、墓碑、三口径、advisory lock、READ COMMITTED 等历轮演进）。  
- **v0.11（2026-12-09 · 生产级收敛方案 A）：** 取消 `llm_reservation_tombstones`（**8 张表**）；Redis 降为可选加速（不可用时 **PG 仍准入**）；`redis_synced` 二态取代 `cache_state` 三态；矩阵 **47**（C15）；§5 规则编号重排；Agent 双入口优先级冻结。  
- **v0.12（2026-12-09 · 一期接入对齐）：** API 前缀统一 `/api/v1/sites/{site_id}`；诊断触发**不**因 head stale 整 run 409（LPV 规则 `blocked`）；补 `brand_name` 写入路径与 R1↔一期 crawl 枚举映射。

## 1. 背景与目标

一期 Website Intelligence 已交付可信数据基础层（LPV 主榜 / GSC / GA4 / Crawl / Coverage / 不可变快照）。第二期在此之上交付**诊断系统**：稳定地发现问题、证明问题、解释问题，并把问题转化为**可人工审批的任务**。不追求自动化执行。

### 1.1 阶段边界（锁定）

```
1 Website Intelligence（一期，已完成）
2 AI Growth Engine（本期）：SEO Diagnostic Engine + AI Chat + Agent Manager + Human Approval
3 GEO / Citation Gap 监测（三期候选，本文不做）
4 Automated Growth（远期，本文不做）
```

### 1.2 决策与交付（摘要）

多站点单管理员沿用一期；技术栈不变（FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL 16 + Redis 7 + ARQ + React 18/Vite/TS）；唯一 LLM 供应商为 **DeepSeek**（禁止接入 OpenAI）；新增两页前端（Diagnosis / Assistant）；新增 **8 张表**（含 LLM 预留账本，**无永久墓碑**）；全部新端点以 OpenAPI 增量冻结。

### 1.3 成功标准（P0）

1. 真实站点走通「诊断 → 建议 → 审批 → 人工完成确认」闭环，AI 全程零站点写入。
2. 每条 finding 的证据可由其 run 的冻结 `evidence_snapshot_json` 复算；历史报告重开数值不变。
3. Chat 回答的站点事实断言逐条带 citations 且经服务端校验；无据断言显著标注 `unverified`。
4. 诊断任务具备租约/fencing/幂等/恢复，可靠性矩阵场景全绿。
5. LLM 用量按 site/purpose/model 在 `llm_usage_events` 可对账；限额以 **PG 账本**真实生效；Redis 故障**不阻断**已准入调用。
6. 规则逻辑夹具验收与真实站点数据验收**分开计**；无数据的规则输出 `insufficient_data`。

### 1.4 优先级

**P0：** 本文全部必须项 + **11 份**冻结文档（8 设计 + 3 运维增量）。  
**P1（不阻塞冻结，进计划）：** 定时自动诊断、诊断报告导出、Suggestion 批量生成 UI 优化、诊断结果订阅通知。  
**P2：** 外链诊断（因果链层 6）、GEO 监测、自动执行。

## 2. 产品范围与边界

### 2.1 做什么

| 能力 | 交付 |
| --- | --- |
| SEO 诊断引擎 | 因果链规则（层 1–5）产出带冻结证据的 findings；报告按因果链排序；数据门禁不满足的规则输出 `blocked/insufficient_data` |
| AI Chat | 站点数据上下文问答（SSE），结构化 claims + 服务端证据校验，数据不足必须明示 |
| Agent 建议编排 | findings → 汇总去重 → 建议 brief（LLM）→ 人工审批 → 人工完成确认；全链审计 |

### 2.2 不做什么（范围外）

- 外链诊断（因果链层 6）：报告中标注 `not_implemented`，**不得**显示为「没有问题」。
- GEO Citation Gap / AI 可见度监测（三期）。
- 任何自动执行：不自动修改站点业务数据、不自动发布、不自动外链；**产品文案与 API 描述不得暗示自主执行能力**。

### 2.3 产品语义红线

「Agent」在产品语境中的含义是**建议与审批编排系统**：AI 负责提出，人类负责批准与执行确认。`completed` 的唯一语义是「用户确认已人工完成」。

## 3. 架构与模块职责（严格三分）

```
React（五页 + Diagnosis + Assistant）
   │
FastAPI ──┬── Diagnosis API ──┐
          ├── Chat API ───────┼── DeepSeek LLM Provider（唯一出口：usage_limits + deepseek_client）
          └── Agent API ──────┘
   │
PostgreSQL（权威状态） + Redis（队列唤醒 + 限额计数） + ARQ Worker（诊断 run / 编排）
   │ 只读消费
一期数据层（GSC / GA4 / Crawl / LPV 快照 / Coverage / url_relation_versions）
```

### 3.1 模块职责与越权禁止矩阵（P0）

| 模块 | 允许 | 禁止 |
| --- | --- | --- |
| **Diagnostic Engine**（判断问题） | 读冻结证据；执行规则；写 runs/findings | 调用 LLM；生成建议文案；写任何站点业务表；读运行时 `url_relations`（只用钉版本的 `url_relation_versions`） |
| **Chat**（解释数据） | 读一期事实表/LPV 快照/findings；调 LLM 生成 claims+answer | 产生或修改 findings；创建 agent_tasks；执行任何写操作工具；绕过 freshness 检查返回 LPV 数据 |
| **Agent Manager**（组织任务） | 按 finding_identity 去重合并排序；生成建议 brief（经 LLM）；写 agent_tasks 草稿 | 判断问题真伪（不否决 findings）；批准任务；把 LLM 输出写入站点业务表 |
| **Human Approval** | 唯一有权 approve / dismiss / complete / block / reopen | ——（人工操作，经审计） |

**全局禁令：** 仓库内不存在任何「AI 输出直接写 `site_config_versions` / `business_profiles` / `money_pages` / `identity_rule_versions` / `url_relation_versions`」的代码路径；验收时以代码检索证明。

### 3.2 与一期模块的关系

只读消费清单：`page_value_snapshots` / `page_value_rows` / `site_value_head` / `gsc_*_daily` / `ga4_conversion_daily` / `crawl_jobs` / `crawl_urls` / `source_date_coverage`（含 history generation）/ `url_relation_versions` / `identity_rule_versions` / `site_config_versions` / `business_profiles` / `money_pages` / `audit_events`（追加写）。一期 head stale 409、coverage、快照不可变语义原样继承，本文不得重新定义。

## 4. 核心数据流

### 4.1 诊断流

```
用户触发 POST /api/v1/sites/{id}/diagnosis/runs（二期仅手动触发；定时自动诊断为 P1）
→ 入队失败置 failed（复用一期入队语义）
→ ARQ worker 条件 UPDATE 租约领取（lease_owner/token/until）
→ Evidence Builder 装配 evidence_snapshot_json（write-once，钉住 15 项版本清单）
→ 规则引擎按冻结证据只读评估（规则级数据门禁：LPV fresh / GSC coverage / crawl 有效性）
→ findings 落库（含 blocked/insufficient_data）→ run 终态 complete
```

规则抛异常不炸整 run；证据装配失败需重装时**新建 run**；诊断完成不依赖任何 LLM 调用。

### 4.2 建议流（生成与人工任务二分）

```
用户/编排器选定 findings → LLM 生成建议 brief（purpose=suggestion）
  generation_status: pending → running → succeeded / failed（失败仅置此字段，可重试，不产生任务终态）
→ succeeded 后创建 agent_tasks(proposed)
→ Manager 汇总：因果链排序、finding_identity 去重（同页面同问题合并）、优先级草稿
→ 人工任务状态机: proposed → approved → completed / dismissed / blocked（reopen 按 M0 冻结表）
→ 每次迁移写 audit_events（批量操作逐条留痕）
```

**状态组合合法性（数据库强制）：** 人工任务仅在 generation_status=succeeded 后存在；approved 及之后的任何状态要求 generation_status=succeeded。

### 4.3 Chat 流

```
用户消息 → 上下文装配（站点摘要 + Top LPV 快照行 + 相关 findings 检索，token 预算裁剪）
→ LLM 输出结构化 claims JSON（断言+数值+evidence_refs）+ answer
→ 服务端逐条校验（引用存在/归属本站/归属当前快照/数值可复算/币种一致/数据完整/证据未失效）
→ SSE 流式返回；校验未通过的数值断言打标 unverified 显著展示
→ chat_messages 落 claims、citations、装配指纹；session 内 seq 单调唯一
```

crawl 页面内容仅作不可信数据注入（Prompt Injection 防护，详见 `CHAT_CONTEXT_CONTRACT.md`）。

## 5. 业务规则（P0 硬约束索引）

| # | 规则 | 权威定义位置 |
| --- | --- | --- |
| 1 | Human-in-the-loop：AI 仅建议；completed=人工完成确认；无站点写入路径 | 本文 §2.3/§3.1 + `AGENT_TASK_CONTRACT.md` |
| 2 | 因果链顺序固定（层 1→5 实现，层 6 `not_implemented`）；禁止跳层建议 | `AI_DIAGNOSIS_RULES.md` |
| 3 | 每规则 15 字段可执行规格；结论措辞为「风险信号」 | `AI_DIAGNOSIS_RULES.md` |
| 4 | 双版本 ruleset / rule_config；配置内容不可变；publish 受控迁移 | `AI_DIAGNOSIS_RULES.md` + 字典增量 |
| 5 | 证据快照 write-once；重装=新建 run | 本文 §4.1 + 字典增量 |
| 6 | 分级数据门禁；不满足 → `blocked/insufficient_data` | `AI_DIAGNOSIS_RULES.md` |
| 7 | 反编造：claims 服务端复算；未通过 → `unverified` | `CHAT_CONTEXT_CONTRACT.md` |
| 8 | 生成/人工状态二分 + DB CHECK；reopen/block 冻结 | `AGENT_TASK_CONTRACT.md` |
| 9 | 成本治理：调用次数限额；双 ID；OCCUPIED/CONSUMED/REFUNDABLE；T2 READ COMMITTED + advisory lock + 分条 COUNT；允许 COUNT<=limit；Redis 可选加速（非权威、不可用时 PG 仍准入）；redis_synced 决定是否 DECR；权威=llm_reservations（无墓碑） | `LLM_PROVIDER_CONTRACT.md` |
| 10 | 默认额度 chat 50 / suggestion 20 / 日 / 北京时区；无 diagnosis purpose | `LLM_PROVIDER_CONTRACT.md` |
| 11 | 时区与语言：规则按站点时区日；findings 中文权威模板；Chat 跟随提问语言 | `AI_DIAGNOSIS_RULES.md` · `CHAT_CONTEXT_CONTRACT.md` |
| 12 | 审计事件契约：复用一期 audit_events；同事务；批量逐条 | `DATA_DICTIONARY_PHASE2.md` §9 |
| 13 | 资源并发：诊断 worker≤2、每站 1 run、建议每站 1、LLM 每站≤2/全局≤8、快照≤2MB | `QUEUE_CONTRACTS_PHASE2.md` · `LLM_PROVIDER_CONTRACT.md` |
| 14 | 观测/API 限流/外发白名单；越界 llm.egress_blocked | `LLM_PROVIDER_CONTRACT.md` · `OPENAPI_PHASE2.md` |
| 15 | 安全：crawl 不可信注入；跨站复合 FK；一期 SafeHttp/egress | `CHAT_CONTEXT_CONTRACT.md` |
| 16 | LLM 降级：DeepSeek 故障仅影响建议与 Chat；诊断照常；降级写审计 | `LLM_PROVIDER_CONTRACT.md` |

## 6. 数据模型概览（8 张新表；权威见 `DATA_DICTIONARY_PHASE2.md`）

`llm_usage_events`（双 ID 用量）· **`llm_reservations`（权威预留账本：UK、quota_bucket、写前提交 dispatched、`redis_synced`、终态幂等；PG COUNT 准入权威；Redis 可选加速）** · `diagnosis_rule_config_versions` · `diagnosis_runs` · `diagnosis_findings` · `chat_sessions` / `chat_messages` · `agent_tasks`。**无 `llm_reservation_tombstones`。**

关键复合约束：findings `(site_id, run_id)` 复合唯一+FK；agent_tasks `(site_id, finding_id)` 复合 FK——跨站引用在数据库层即不成立。**一期既有表零修改。**

## 7. API 概览（权威见 `OPENAPI_PHASE2.md`；完整路径前缀 **`/api/v1/sites/{site_id}`**，与一期一致）

| 组 | 端点（相对前缀 `/api/v1/sites/{site_id}`） |
| --- | --- |
| Diagnosis | `POST /diagnosis/runs`（触发）· `GET /diagnosis/runs` · `GET /diagnosis/runs/{run_id}`（含 findings 与冻结证据只读视图）· `POST /diagnosis/findings/{id}/acknowledge` / `dismiss` |
| Suggestions | `POST /diagnosis/findings/{id}/suggestion`（生成 brief）· `GET /agent/tasks` · `GET /agent/tasks/{id}` |
| Agent 审批 | `POST /agent/tasks/{id}/approve` / `dismiss` / `complete` / `block` / `reopen`（非法迁移 422） |
| Chat | `POST /chat/sessions` · `GET /chat/sessions/{id}/messages` · `POST /chat/sessions/{id}/messages`（SSE） |
| 规则配置 | `GET /diagnosis/rule-configs` · `POST /diagnosis/rule-configs`（新增草稿版本）· `POST /diagnosis/rule-configs/{id}/publish` |

错误语义：
- **诊断触发**：`POST /diagnosis/runs` **不**因 head stale 返回 409；LPV 依赖规则 → findings `blocked(lpv_stale)`；整 run 仍可 `complete`（分级门禁）。
- **Chat / 一期 dashboard**：仅在必须返回 LPV 事实时 409 `head_stale`。
- 限额超限 → 429 `llm_quota_exceeded`；证据/样本不足 → findings 级 `insufficient_data`（非 API 错误）。

## 8. 前端范围

新增两页（其余五页不动，i18n 双语、siteId 缓存隔离沿用一期）：

| 页面 | 内容 |
| --- | --- |
| `DiagnosisPage` | run 状态、因果链分组 findings（severity 色阶）、`blocked/insufficient_data` 与层 6 占位、证据展开（读冻结快照，可跳转 Pages/Data Sources）、建议/审批操作、Agent 任务清单 |
| `AssistantPage` | SSE 流式对话、claims 校验徽标、`unverified` 显著提示、数据不足态、限额提示 |

## 9. 可靠性与验收

- 测试场景与预期在 M0 由 `AI_GROWTH_RELIABILITY_MATRIX.md` **冻结**（双 worker 领取、租约过期 fencing、PG/Redis 不一致恢复、审批竞态、跨站证据拒绝、历史证据失效、LLM unknown 计量等）；T16 仅执行冻结场景。
- 验收两阶段分开计：①规则逻辑夹具验收（不依赖真实网络）；②真实站点数据验收（依赖一期遗留项解决，见 §10）。
- Definition of Done 见实施计划 **v1.16**「里程碑验收标准」。

## 10. 与一期遗留项的衔接

一期遗留（Crawl 非 fake-IP 网络重跑、bebcare 重新 OAuth）不阻塞设计/规则开发与夹具验收；但真实站点验收前必须解决：R1 需有效 crawl 数据；GA4 相关路径需有效绑定与新鲜数据。无数据的规则输出 `insufficient_data`，**不得**将「未观察到问题」表述为「没有问题」。

## 11. 风险摘要

| 风险 | 缓解 |
| --- | --- |
| evidence_snapshot_json 体积膨胀 | 快照只存规则所需聚合结果与关键行引用（不复制整表）；裁剪规则与上限在 `AI_DIAGNOSIS_RULES.md` 冻结 |
| LLM 输出漂移导致校验误报/漏报 | claims JSON Schema 强约束 + 服务端复算；校验器失败降级为 `unverified` 而非阻断 |
| 规则阈值配置错误导致误报潮 | 配置显式发布 + 版本可回溯；findings 按 identity superseded 不叠加 |
| DeepSeek 限额/价格变动 | 双 ID 计量 + pricing_version；限额可配置；PG 准入兜底（Redis 可选） |
| 与一期语义冲突 | 冻结声明条件含「一期冻结文件零改动」检查；评审逐份交叉对照 |

## 12. 评审记录

| 轮次 | 评审人 | 结论 | 待办 |
| --- | --- | --- | --- |
| v0.11 生产级收敛 | 待人工评审 | 方案 A 已合入草案 | 11 份文档人工评审后冻结 |
