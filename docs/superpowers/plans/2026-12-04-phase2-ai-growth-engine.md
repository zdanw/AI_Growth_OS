# AI Growth Engine（二期：SEO 诊断 + AI Chat + Agent 编排）Implementation Plan

> **Version:** v1.15（2026-12-04）——v1.1–v1.14 采纳前十四轮外部评审、记忆对照审计与收尾核验；v1.15 采纳第十五轮评审（**T2 额度判定必须 `READ COMMITTED` 且加锁与 COUNT 为两条顺序命令**、**Redis 额度键统一为唯一模板 `llm_quota:{site_id}:{purpose}:{quota_bucket}`**、**`cache_state` 改为写前未知（加一前先落 `unknown`）**），见文末「第十五轮评审采纳记录」。**当前状态：M0 未冻结（0/11 已评审），禁止启动 T1。**  
> **For agentic workers:** 延续一期 `2026-11-30-data-foundation.md` 的执行纪律。  
> **禁止**单 Agent 跑完 T1–T16；按四里程碑验收。  
> **禁止**在一期冻结语义（LPV rankable / head stale 409 / 快照不可变 / coverage / 审计）之上重新定义或绕过；二期只能消费与扩展。  
> **流程硬门禁：** **M0 二期设计冻结包（11 份文档：8 份设计冻结 + 3 份运维增量）**全部评审合并后，才允许开始 **任何实现**（含 T1）。本计划内表摘要 ≠ 字典完成。

**Goal:** 在一期 Website Intelligence 数据基础层之上交付 AI Growth Engine：SEO 诊断引擎（因果链规则、不可变证据）→ AI Chat（结构化引用、有据问答）→ Agent 建议/审批编排（Human-in-the-loop，只建议不执行）。

**Architecture:** 完全复用一期栈（FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL 16 + Redis 7 + ARQ + React 18/Vite/TS），新增：DeepSeek LLM Provider 层、诊断规则引擎（ARQ 异步 run、租约+fencing）、Chat 会话（SSE 流式、结构化 claims 校验）、Agent 建议任务状态机（只建议、不执行）。**三个模块职责严格二分：诊断引擎判断问题、Chat 解释数据、Agent Manager 把问题组织成可审批任务——互不越权。**

**Tech Stack:** 同一期 + DeepSeek API（Chat Completions，唯一 LLM 供应商，禁止接入 OpenAI）。

**Spec:** M0 任务 T0 已产出 `docs/superpowers/specs/2026-12-04-ai-growth-engine-design.md`（整体产品范围/架构/数据流/模块职责/业务规则）。  
**战略来源：** `docs/superpowers/计划.md`（30 Moves 诊断因果链、Agent 分工、Human-in-the-loop 三警告）与一期计划「仍开放」节。

## 二期范围定义

| 能力 | 内容 | 对应一期数据基础 |
| --- | --- | --- |
| **SEO 诊断引擎** | 因果链规则（技术可达 → 关键词内耗 → 意图/CTR → 内容薄弱 → 内链），产出带**冻结证据**引用的 findings | `page_value_snapshots` / `gsc_*_daily` / `ga4_conversion_daily` / `crawl_urls` / `url_relation_versions`（**不可变版本，非运行时图**）/ `source_date_coverage` |
| **AI Chat** | 站点数据上下文问答，回答以结构化 claims 输出并经服务端证据校验，数据不足必须明示 | 全部可读表 + 诊断 findings + 冻结证据快照 |
| **Agent 建议编排** | 诊断结果 → 汇总去重 → 生成建议任务 → 人工审批 → **人工完成确认**；**AI 永不直接修改站点数据或对外发布** | `audit_events` / `site_config_versions` |
| **成本治理** | LLM 用量计量（token/成本/定价版本）与每站点每日限额（fail-closed） | Redis + PostgreSQL（权威） |

**明确不做（范围外，三期候选）：** GEO Citation Gap / AI 可见度监测；外链诊断（因果链层 6，报告中标注 `not_implemented` 而非「没有问题」）；自动执行站内修改、自动发布、外链建设自动化；CRM/多租户计费。

## 设计原则（M0 文档必须逐条落实）

1. **Human-in-the-loop：** AI 仅产出建议（finding → 建议 brief → 审批 → 人工完成确认）。`completed` 的唯一语义是「用户确认已人工完成」，**不代表 AI 执行了修改**；系统内不存在任何「AI 输出直接写站点业务数据」的代码路径；所有状态变更留痕 `audit_events`（批量审批也逐条留痕）。
2. **因果链诊断顺序固定：** 每条 finding 必须归属因果链层（1 技术可达 → 2 内耗 → 3 意图/格式 → 4 内容 → 5 内链 → 6 外链）；报告按层排序，禁止跳层建议；层 6 显示 `not_implemented` 占位。
3. **规则可执行规格：** 每条规则必须具备完整定义（rule_id / causal_layer / required_sources / input_fields / query_semantics / time_window / threshold / threshold_config / **minimum_sample** / **data_quality_gate** / severity / evidence_schema / **finding_identity** / suggestion_template / **limitations**）；阈值全部配置化且落独立版本表，禁止硬编码。
4. **风险信号措辞：** 规则引擎只能输出「可能存在的问题 / 风险信号」，禁止把相关性表述为确定因果（如「内容薄弱≠字数少」）；每规则 `limitations` 字段明确「无法判断的情况」。
5. **证据不可变：** 诊断 run 落**冻结 `evidence_snapshot_json`**（钉住全部版本），历史报告只读冻结证据，**禁止**重新查询当前来源行替代历史数值；入度等图计算使用 `url_relation_versions` 钉版本，不使用运行时 `url_relations`。
6. **分级数据门禁（非一刀切阻断）：** 使用 LPV 的规则必须满足 `site_value_head` fresh；仅用 GSC 的规则按 GSC coverage 判断；仅用 crawl 的规则按 crawl 数据有效性判断；不满足数据条件的规则输出 `blocked` / `insufficient_data` 状态，**不因单一数据源 stale 阻断全部诊断**；Chat 查询 LPV 数据时必须通过 LPV freshness 检查。
7. **AI 是研究/执行工具，不是第一手经验替代者：** 建议模板要求「证据字段必填 + 用户补充真实经验字段」。
8. **反编造（结构化）：** Chat 模型先输出结构化 claims JSON（断言+数值+evidence_refs）再渲染 answer；服务端逐条校验（引用存在/归属本站/归属当前快照/数值可由证据复算/币种一致/数据完整/证据未失效），校验通过才作为可信回答展示。
9. **成本治理口径明确：** 限额维度冻结为**调用次数**（Token/成本为监控对账指标，不设强制限额；如需上限须回 M0 补策略）；一次 logical_request 只占一次额度，物理重试不重复占用；unknown（已发请求）消耗额度、未发请求失败释放额度；Redis 故障 **fail-closed**（拒绝调用而非放行）；**额度判定与 Redis 缓存重建统一使用 `OCCUPIED`（含 reserved，防超卖），报表消耗用 `CONSUMED`，退款仅 `REFUNDABLE`；所有恢复/对账以 `llm_reservations`（+墓碑）为权威，`llm_usage_events` 不参与额度恢复**；`pricing_version` 保证价格变更后历史成本可追溯。
10. **LLM 失败降级：** DeepSeek 超时/限流/宕机时，诊断规则部分照常出报告（**诊断引擎不调用 LLM——方案 A**），仅「建议生成/Chat」降级为不可用，并写审计；**诊断完成不依赖建议生成成功，Manager 编排独立异步触发。**

## 二期新增数据模型（**9 张**；仅分层摘要；权威字段级定义以 M0 冻结字典增量为准）

| 表 | 层 | 说明 |
| --- | --- | --- |
| `llm_usage_events` | 治理 | 每次实际发往 Provider 的请求一行：site、purpose（**仅 chat/suggestion——诊断引擎不调用 LLM，方案 A**）、model、prompt/completion/total tokens、cost、currency、**pricing_version**、**prompt_version**、**`logical_request_id`（一次业务层调用）+ `provider_attempt_id`（一次物理请求）+ attempt_no**、duration_ms、status（ok/failed/unknown）；按 (site_id,purpose,logical_request_id) 聚合可得业务成功率，按行对账可得真实费用；append-only |
| `llm_reservations` | 治理 | **权威预留账本**（第九轮评审新增）：UK `(site_id,purpose,logical_request_id)`（一个 ID 永久代表一次业务调用，无 TTL 复用）、fingerprint、`quota_bucket`（退款回原桶）、状态机 `reserved→dispatched→succeeded/failed/unknown`（**写前提交 dispatched**）、attempt_count、`result_ref`、error_code、terminal_at；Redis inflight 仅为可丢失缓存；对账与恢复以账本为权威 |
| `llm_reservation_tombstones` | 治理 | **永久幂等墓碑**（第十轮评审新增）：账本行归档后永久保留的最小记录（site/purpose/logical_request_id/fingerprint/quota_bucket/terminal_state/result_ref），UK 与账本一致、**INSERT-only**；保证「一个 logical_request_id 永久代表一次业务调用」在账本清理后仍成立；仅随站点删除 CASCADE |
| `diagnosis_rule_config_versions` | 诊断配置 | **不可变规则配置版本**：每规则阈值、启用开关、适用页面类型、品牌词过滤、统计窗口、config hash、创建人/时间；每次诊断 run 必须记录所用版本 |
| `diagnosis_runs` | 诊断 | 一次诊断 run：状态机（queued/running/complete/failed）、**`evidence_snapshot_json`（不可变，含版本钉住清单；不可变性由数据库契约强制，见下）**、ruleset_version、**rule_config_version 双引用**（见双版本管理）、**任务可靠性字段**（lease_owner / lease_token / lease_until / attempt_count / max_attempts / next_attempt_at / last_error / payload_version / completed_at） |

**证据快照不可变的数据库契约（M0 字典必须冻结，仅应用层承诺不构成强契约）：**
- **Write-once 语义：** 快照列只能从 NULL 写入一次；写入后**任何状态下**（含 queued/running）都不能修改或清空；终态后快照及其版本钉住清单一并冻结。触发器必须执行 write-once 规则（`OLD.value IS NULL AND NEW.value IS NOT NULL` 才放行），**不是**仅检查 run 当前状态。
- 证据装配失败需重新装配时，**创建新 run**，不得覆盖已有快照。
- findings 的证据引用必须能在对应 run 的快照中定位（服务层校验 + 定位失败即写入失败）。
- 历史报告只读冻结证据，禁止以当前 GSC/GA4/crawl/URL 关系数据重算替代。
- 快照引用的全部版本必须真实存在且可恢复（版本钉住清单中的每个 version 引用必须有对应存量行；字典以 FK 或启动校验保证「只存版本号却无法恢复内容」不成立）。
| `diagnosis_findings` | 诊断 | 单条发现：因果链层、规则 ID、severity、证据引用（数值+统计区间+来源标识，取自冻结证据）、**finding_identity（site+rule+page/query+scope）**、状态（open/acknowledged/dismissed/**blocked/insufficient_data**/superseded）；run 不可变，重跑产生新 findings 并按 identity 把旧 open 项置 superseded |
| `chat_sessions` / `chat_messages` | 对话 | 会话与消息；消息带 **claims JSON（结构化断言+校验结果）**、citations JSON、上下文装配指纹 |
| `agent_tasks` | 编排 | 建议任务：来源 finding（**同 site 复合 FK，数据库层阻断跨站引用**）、类型枚举。**生成状态与人工任务状态严格二分**：<br>① `generation_status`（LLM 建议生成过程）：`pending / running / succeeded / failed`——生成失败仅置此字段，**不进入人工任务终态**；<br>② 任务状态机 `proposed → approved → completed / dismissed / blocked`（`completed`=人工完成确认；`blocked`=已批准但暂无法推进的人工处理状态；reopen 合法迁移在 M0 冻结），审批人/审批时间/拒绝原因、审计引用；<br>**同 finding 同类型仅一条有效未完成建议（部分唯一索引）**。统计口径因此可分：建议生成成功率 / 任务完成率 / 人工执行情况互不混淆 |

**规则双版本管理（M0 必须冻结）：** `ruleset_version`（**规则代码语义版本**，随规则引擎代码发布演进）与 `diagnosis_rule_config_version`（**站点可配置阈值版本**，阈值/启用开关/品牌词过滤/窗口）二者独立演进、诊断 run 同时记录两者；规则代码升级不改变历史 run 的语义解释（历史报告按其记录的 ruleset_version 语义呈现）；配置变更需显式发布生效（不静默覆盖，配置版本不可修改只能新增）；禁用规则后旧 open findings 的处置策略（保留并标注 rule_disabled）在 `AI_DIAGNOSIS_RULES.md` 冻结。

**状态组合合法性（M0 必须冻结）：** `generation_status` 与人工任务状态存在依赖关系——**人工任务仅在 generation_status=succeeded 后才可存在并进入 proposed；approved 及之后的任何状态要求 generation_status=succeeded**；非法组合（如生成失败却有 approved 任务）由数据库 CHECK/触发器阻断，不能仅靠 API 层。

**Evidence Snapshot 版本钉住清单（写入 `evidence_snapshot_json`，缺一不可）：** `site_id`、`page_value_snapshot_id`、`input_manifest`、`input_fingerprint`、GSC coverage generation、GA4 coverage generation、crawl 数据版本/指纹、`config_version`、`identity_rules_version`、`normalization_algorithm_version`、`url_relation_version`、`calculation_version`、`diagnosis_rule_config_version`、`ruleset_version`、诊断时间与数据截止日期。

## 里程碑

| M | Tasks | 验收 | 进度 |
| --- | --- | --- | --- |
| **M0** | T0 设计冻结包 | **11 份**二期冻结文档（8 设计 + 3 运维增量）评审通过；一期冻结语义未被修改；可靠性矩阵已冻结（测试场景不得留到 T16 才设计） | 待开始 |
| M1 | T1–T4 | LLM Provider 可用且限额生效（fail-closed）；**诊断任务具备租约/fencing/恢复/幂等**；证据快照含完整版本钉住；迁移可空库升级 | 待开始 |
| M2 | T5–T8 | **每条规则有可执行规格与夹具**（含 minimum_sample / data_quality_gate / 品牌词过滤 / 自身历史基线）；findings 证据可复算；重跑幂等 | 待开始 |
| M3 | T9–T12 | Chat **结构化 claims 服务端校验**；Agent 状态机与审批语义冻结；AI 零站点写入 | 待开始 |
| M4 | T13–T16 | 编排闭环（诊断与编排解耦）；**历史报告复现**；跨站隔离；新增两页双语 UI；验收夹具 + 手工清单 | 待开始 |

**并行（M0 通过后）：**  
T1（Provider+限额+用量采集**接口**）、T2（证据装配，无新表可先行）、T3（ORM/迁移）三者在 T3 完成前互不阻塞；**T1 的 `llm_usage_events` 持久化适配器集成验收必须在 T3 迁移完成后进行**。T4←T2+T3+T1；T5←T4；T6/T7/T8←T5 可并行。T9←T3+T1；T10←T9；T11←T5+T8+T1；T12←T3+T11。T13←T12；T14←T13+T11；T15←T14（对照冻结 OpenAPI）；T16←T15+T9 合入，最后收口。

## 页面范围

现五页工作台不变；**新增两页**：`Diagnosis`（诊断报告：因果链分组 findings + 证据展开 + `blocked/insufficient_data` 标注 + 建议/审批区 + Agent 任务清单）与 `Assistant`（AI Chat：SSE 流式、claims 校验徽标、unverified 显著提示、数据不足态）。请求与缓存 key 必须含 `siteId`；i18n 中英双语遵循一期方案。

## 文件结构（增量）

```
apps/api/app/llm/{deepseek_client,usage_limits,prompts}.py
apps/api/app/models/{llm,diagnosis,chat,agent_ops}.py
apps/api/app/schemas/{diagnosis,chat,agent}.py
apps/api/app/api/routes_{diagnosis,chat,agent}.py
apps/api/app/services/{evidence_builder,diagnosis_engine,rules_*.py,chat_context,chat_verify,agent_orchestrator}.py
apps/api/app/workers/tasks_diagnosis.py
apps/web/src/pages/{DiagnosisPage,AssistantPage}.tsx
docs/superpowers/specs/2026-12-04-ai-growth-engine-design.md
docs/superpowers/design-freeze/{AI_DIAGNOSIS_RULES,CHAT_CONTEXT_CONTRACT,AGENT_TASK_CONTRACT,LLM_PROVIDER_CONTRACT,AI_GROWTH_RELIABILITY_MATRIX}.md
docs/superpowers/design-freeze/{DATA_DICTIONARY_PHASE2,OPENAPI_PHASE2}.md   # 二期增量（一期字典/契约零修改）
docs/superpowers/specs/2026-12-04-ai-growth-engine-design.md
docs/qa/manual-ai-checklist.md
```

---

## M0 — 二期设计冻结包（T0，实现前强制）

| 文档 | 内容要求 |
| --- | --- |
| `2026-12-04-ai-growth-engine-design.md`（specs/） | 整体产品范围、架构、数据流、模块职责边界（诊断判断/Chat 解释/Agent 组织）、业务规则 |
| `AI_DIAGNOSIS_RULES.md` | R1/R2/R3 全部规则按 15 字段规格逐条定义（含公式、阈值默认值、**minimum_sample、data_quality_gate、finding_identity、limitations**）；**ruleset_version 与 rule_config_version 双版本定义**（代码语义版本 vs 站点阈值版本、配置显式发布生效、版本不可覆盖修改、禁用规则后旧 open findings 处置策略）；R1 必须区分五种爬取状态（未爬取/任务失败/页面不可达/robots 禁止/SSRF 拦截），不得混为一谈；R2 必须含**品牌词过滤**（取自 business_profiles 品牌名+配置）、**自身历史 CTR 基线**（禁止行业均值）、query→URL 归并口径、最低展示量；R3 内容薄弱必须结合字数+标题结构+页面类型+自身页面群体表现，内链入度按 `url_relation_versions` 钉版本计算；LPV partial 数据不参与判断 |
| `CHAT_CONTEXT_CONTRACT.md` | 上下文装配清单与 token 预算、**支持的问题类型与数据范围**（明确 Chat 不是任意 SQL 查询工具）、**claims JSON Schema**、SSE 事件协议（事件类型/持久化/断连恢复/错误/结束）、反编造约束、**Prompt Injection 防护**（crawl 页面内容只作不可信数据，不得成为系统指令） |
| `AGENT_TASK_CONTRACT.md` | 任务类型枚举、**完整状态机迁移表（含 reopen 合法路径）**、`completed`=人工完成确认语义、审批/拒绝原因/完成确认审计字段、「禁止自动执行」边界（产品描述不得暗示自主执行能力）、批量审批逐条留痕 |
| `LLM_PROVIDER_CONTRACT.md` | DeepSeek 模型/参数/超时/重试、**限额口径（唯一强制维度=调用次数；仅 chat/suggestion 两用途——诊断引擎不调用 LLM；Token/成本仅监控对账；北京时间重置）**、**计量与对账：`logical_request_id`（业务层一次调用，**显式入参**）与 `provider_attempt_id`（每次物理请求）双 ID，每次物理请求一行用量；**幂等预留（权威=`llm_reservations` 账本 + `llm_reservation_tombstones` 永久墓碑：**先 PG 后 Redis 线性化**——账本/墓碑查重 → T1 仅 INSERT 账本行由 UK 定唯一胜者（败者不触碰 Redis）→ 胜者提交后做 **PG COUNT 额度判定（权威）** + Redis 计数（缓存）；写前提交 dispatched；终态 succeeded/failed/unknown 幂等且账本行不删除、到期归档为墓碑（唯一性依据永久保留）；请求指纹防同 ID 异内容；重入按状态返回 in_progress/复用结果/原失败/result_expired）**；仅 reserved 且 attempt_count=0 可退款且回原桶；Redis 故障 fail-closed（丢计数一律拒绝）；对账以账本为权威按 (site_id,purpose,logical_request_id) 聚合回正计数；**三口径：Redis 重建=OCCUPIED（含 reserved，防超卖）、报表=CONSUMED、退款=REFUNDABLE；`llm_usage_events` 不参与额度恢复**；密钥管理（**本期仅环境变量注入，不落库**）、`pricing_version` 成本追溯、失败降级 |
| `DATA_DICTIONARY_PHASE2.md` | **9 张新表**字段级完整定义（一期字典零修改；含 `llm_reservations` 权威预留账本与 `llm_reservation_tombstones` 永久幂等墓碑）：字段/类型/NULL/枚举、UK/部分唯一索引、**同站复合 FK（findings→runs、agent_tasks→findings、runs/findings→rule_config、superseded_by_run_id 全部同站；SET NULL 用列列表语法）**、chat_messages seq 唯一 + **幂等键 (site_id, session_id, client_request_id) 复合唯一**、规则配置**内容不可变+状态迁移列白名单+并发发布协议**、状态迁移约束、**generation_status × 任务状态组合 CHECK**、**证据快照 write-once 触发器**、租约并发谓词 |
| `OPENAPI_PHASE2.md` | 全部新端点契约（请求/响应/错误码/SSE 事件；路径前缀 `/api/sites/{site_id}`；一期契约零修改） |
| `AI_GROWTH_RELIABILITY_MATRIX.md` | 每个异常场景必须**冻结预期结果**（实现验收直接对照，不得在 T16 才决定故障行为）。必覆盖场景及其冻结预期：双 worker 领取同一 run → 仅一个获得有效 lease；租约过期旧 worker 恢复 → 旧 worker 写入被 fencing 拒绝；PG 提交成功但 Redis 入队失败 → 任务可恢复不丢失；Redis 丢失额度预留 → fail-closed 拒绝无额度调用；两人同时审批同一任务 → 仅一个合法状态迁移；Chat 引用他站证据 → 服务端拒绝或标记不可信；历史证据版本无法恢复 → 历史报告明确失败，不得以当前数据代替；建议生成失败重试 → 不产生重复任务或错误终态；LLM 超时但 Provider 已收到 → 按 unknown 计量可对账；**同一 logical_request_id 并发重入 → 仅一次占额**；**LLM 出口解析到私有地址 / base_url 被改 → 拒绝且不发请求**；**站点删除时在途 run 与 Redis 键处置**；另有任务崩溃恢复、重复入队幂等、证据失效、审批竞态、限额超限等场景。**总数 48（A7/B5/C16/D7/E5/F8）** |
| `docs/ops/egress-firewall-phase2.md` | DeepSeek 出站策略：独立 LLM 通道（不经 SafeHttp）、base_url 仅来自环境变量、DNS 钉住 + 公网地址校验、TLS 强制、禁跨主机重定向、部署放行清单、`llm.egress_blocked` 审计与告警 |
| `docs/ops/QUEUE_CONTRACTS_PHASE2.md` | `diagnosis_queue`（租约领取/入队失败释放/退避/死信）、`suggestion_generation`（幂等键、每站并发 1、与诊断解耦）、4 个 cron（租约清扫、额度对账、inflight GC、保留清理）、资源与并发上限、观测告警 |
| `docs/ops/retention-and-site-delete-phase2.md` | **9 张新表**保留期（usage 365d / 账本 ≥365d 后归档为墓碑 / 墓碑永久 / chat 180d / runs+tasks 365d / 规则配置永久 / 审计永久）、**被引用一期版本行豁免 TTL**（否则历史报告显式失败）、站点删除时在途 run/任务/会话/Redis 键处置与审计 payload、恢复后 Redis 状态失效按 fail-closed |

**冻结声明条件：**
1. **11 份**文档（8 份设计冻结 + 3 份运维增量）全部真实存在并提交到 `SEO_Growth` 分支。
2. 每份文档有明确版本号、状态（草案/已评审/已冻结）与评审记录。
3. 字典、OpenAPI、规则字典、任务状态机、可靠性矩阵之间交叉一致，无冲突。
4. 无「待定 / 同理 / 后续实现时再决定」类关键设计空白。
5. 一期冻结文件未被二期修改或绕过；`design-freeze/README.md` 增加二期索引小节，明确标注二期为 **M0 进行中/未冻结**，避免与一期「已冻结」状态混淆。
6. 人工评审通过后才允许开始 T1。
**一致性检查项：** 增量字典不得修改一期既有表定义；新表引用 `site_value_head` / `page_value_snapshots` / `url_relation_versions` 只读；findings 与 agent_tasks 对 site 归属用复合 FK + API 层双重校验。

---

### Task 0: 二期设计冻结包

**目标：** 产出并评审上表 11 份文档（8 设计 + 3 运维增量）；确认一期冻结包零改动。  
**建议撰写顺序（依赖根优先）：** ① 主 Spec（模块职责/数据流/边界）→ ② `AI_DIAGNOSIS_RULES.md`（R1–R3 可执行规格）→ ③ Agent / Chat / LLM 三份独立契约 → ④ 字典 7 表增量 → ⑤ OpenAPI 增量 → ⑥ 可靠性矩阵 → ⑦ README 二期索引 + 逐份交叉评审 → 冻结。  
**不做：** 任何代码。

- [ ] 撰写 11 份文档（8 设计 + 3 运维增量） → 人工评审 → 合入 `docs/superpowers/design-freeze/`（spec 落 `specs/`、运维增量落 `docs/ops/`）并同步实现期副本
- [ ] 验收：评审清单全勾；`git diff` 确认一期冻结文档未变更

---

### Task 1: DeepSeek LLM Provider 层

**目标：** 统一 LLM 入口：客户端（超时/指数退避/限流识别）、每站点每日限额（**调用次数维度**：**先 PG 后 Redis 线性化预留**——账本/墓碑查重 → T1 仅 INSERT 账本行由 UK 定胜者 → **T2 在额度桶 advisory lock 内做 `COUNT(OCCUPIED)` 判定（`BEGIN ISOLATION LEVEL READ COMMITTED`；加锁与 COUNT 为两条顺序命令；允许条件 `<= limit`，禁 `>= limit`）** → 锁外 Redis 计数（缓存，**唯一键模板 `llm_quota:{site_id}:{purpose}:{quota_bucket}`**；`cache_state` **写前未知**：加一前先落 `unknown`，成功置 `applied`）；**写前提交 `dispatched`**；终态幂等且账本行不删除、到期归档为**永久墓碑**；退款仅 `REFUNDABLE` 且**仅 `cache_state='applied'` 执行原桶减一**；Redis 故障 fail-closed；每站并发 ≤2）、用量采集接口（落 `llm_usage_events` 的字段契约：**logical_request_id/provider_attempt_id 双 ID**、tokens/cost/pricing_version/prompt_version/duration_ms/status）、外发数据白名单裁剪、密钥经**环境变量注入（本期不落库）**。  
**不做：** Chat/诊断业务逻辑；多供应商抽象。  
**依赖顺序说明：** 本任务交付 Provider、限额与用量采集**接口**；`llm_usage_events` 表由 T3 迁移创建，**持久化适配器的集成验收在 T3 完成后进行**（不新增 Task）。

**Files:** `apps/api/app/llm/{deepseek_client,usage_limits}.py`, `apps/api/app/config.py` 增量, `apps/api/tests/test_llm_provider.py`

**依赖：** M0（字典增量）
**接口：** `complete(site_id, purpose, logical_request_id, messages, ...) -> LLMResult`（**logical_request_id 显式入参**，幂等预留见 `LLM_PROVIDER_CONTRACT.md` §2.1）；限额超限 → `LLMQuotaExceeded`
- [ ] 写失败测试 → 实现 → 绿（限额计数原子性/unknown 消耗与未发请求释放/重试不重复占用/429 降级/Redis 宕机 fail-closed）
- [ ] 验收：断网/错 key 时调用失败且不产生脏用量行；限额次日按冻结时区自动恢复

---

### Task 2: 诊断证据装配层（Evidence Builder）

**目标：** `site_id → evidence_snapshot_json`（**不可变，含完整版本钉住清单**）：LPV 快照行（含 rankable 过滤与 partial 排除）、GSC 页面/查询时序（28 日窗口）、GA4 转化、crawl 摘要（终态/fetched）、**`url_relation_versions` 钉版本的内链入度**、coverage 完整性。  
**不做：** 判定逻辑（属规则引擎）；LLM；使用运行时 `url_relations`。

**Files:** `apps/api/app/services/evidence_builder.py`, `apps/api/tests/test_evidence_builder.py`

**依赖：** 一期模型（无新表，可与 T1 并行）  
**接口：** 按规则数据门禁输出各来源可用性（LPV fresh / GSC coverage / crawl 有效性），供规则级 `blocked/insufficient_data` 判定；LPV head stale 仅标记 LPV 来源不可用
- [ ] 写失败测试 → 实现 → 绿（含缺 GSC 日/unknown 状态/缺行≠0 语义透传；同输入同指纹；任一来源或版本变更指纹变化）
- [ ] 验收：快照 JSON 可独立还原全部规则输入数值（历史报告复现的唯一依据）

---

### Task 3: 二期增量 ORM + Migration（9 张表）

**目标：** 严格按 M0 字典增量实现 `llm_usage_events` / **`llm_reservations`（权威预留账本）** / **`llm_reservation_tombstones`（永久幂等墓碑）** / `diagnosis_rule_config_versions` / `diagnosis_runs` / `diagnosis_findings` / `chat_sessions` / `chat_messages` / `agent_tasks` 模型与 Alembic 迁移；**含证据快照不可变数据库契约（触发器/约束）、账本状态机触发器、墓碑 INSERT-only 触发器与复合 FK**。  
**不做：** 发明字典外字段。

**闸门：** 偏离字典 → 拒绝；缺口 → 回 M0。  
**Files:** `apps/api/app/models/{llm,diagnosis,chat,agent_ops}.py`, `alembic/versions/0006_*.py`, `apps/api/tests/test_migrations_phase2.py`

**依赖：** M0
- [ ] 空库 `alembic upgrade head` 全链通过；`Base.metadata` vs `information_schema` 全表 diff 零缺失（**必须覆盖 `llm_reservations` 与 `llm_reservation_tombstones`**）
- [ ] 迁移验收显式包含：账本 UK `(site_id,purpose,logical_request_id)`、墓碑 UK 与 INSERT-only 触发器、账本状态机触发器、归档 DELETE 条件
- [ ] 验收：一期 23 个测试模块不回归

---

### Task 4: 诊断 ARQ 任务（租约 + fencing + 幂等）

**目标：** `run_diagnosis_job`：入队 → **条件 UPDATE 租约领取（lease_owner/lease_token/lease_until）** → 证据装配 → 规则引擎 → findings 落库 → 终态。可靠性冻结：**PostgreSQL 是任务状态权威，ARQ/Redis 只负责唤醒分发**；过期租约可恢复但旧 worker 必须 fencing（lease_token 校验）；重复执行不产生重复 findings；失败可恢复（attempt_count/max_attempts/next_attempt_at 退避），不永久停留 running；整 run 失败时已生成部分 findings 的保留策略按 M0 矩阵执行。  
**不做：** 规则本体（T5–T8 注入）；Manager 编排（诊断完成不依赖编排）。

**Files:** `apps/api/app/workers/tasks_diagnosis.py`, `apps/api/app/workers/enqueue.py` 增量, `apps/api/tests/test_diagnosis_job.py`（对照 `AI_GROWTH_RELIABILITY_MATRIX.md` 场景）

**依赖：** T2+T3（T1 仅建议生成需要，可后接）
- [ ] 按可靠性矩阵写失败测试 → 实现 → 绿（双 worker 并发零重领；崩溃租约过期恢复且旧 worker fencing；重复入队幂等）
- [ ] 验收：数据门禁不满足的 run 终态 complete 但 findings 为 `blocked/insufficient_data`（非 failed）；head 语义符合分级门禁原则

---

### Task 5: 诊断规则引擎框架

**目标：** 规则注册表（15 字段规格：ID/因果链层/输入/查询语义/窗口/阈值/minimum_sample/data_quality_gate/finding_identity/severity/模板/limitations）、执行器（按冻结证据快照只读评估、规则级数据门禁）、findings 写入（按 finding_identity 把旧 open 项置 superseded）、阈值配置读取（`diagnosis_rule_config_versions` 版本化）。  
**不做：** 具体规则实现；LLM。

**Files:** `apps/api/app/services/{diagnosis_engine,rules_base}.py`, `apps/api/tests/test_diagnosis_engine.py`

**依赖：** T4
- [ ] 写失败测试 → 实现 → 绿（规则抛异常不炸整 run；重跑幂等/superseded 按 identity 语义；minimum_sample 不足输出 insufficient_data 而非误报）
- [ ] 验收：findings 因果链层必填且合法；证据引用可由冻结快照复算

---

### Task 6: 规则集 R1 — 技术可达（因果链层 1）

**目标：** 区分五种状态输出不同 findings：页面未爬取 / 爬取任务失败 / 页面不可达 / robots 禁止 / SSRF 拦截；GSC 有行但从未成功抓取的 money page 清单；coverage 缺日提示。**「无 crawl 数据」不得等同于「页面不可达」。**  
**Files:** `apps/api/app/services/rules_tech.py`, `apps/api/tests/test_rules_tech.py`  
**依赖：** T5
- [ ] 夹具覆盖五状态命中与未命中两态；minimum_sample/data_quality_gate 生效
- [ ] 验收：证据引用含 crawl_url 行 ID 与终态原因；真实站点验收需先具备有效 crawl 数据（见「与一期遗留项的关系」）

---

### Task 7: 规则集 R2 — 关键词内耗与 CTR（因果链层 2–3）

**目标：** 同 query 多 URL 竞争（`gsc_query_page_daily`，含窗口、归并口径、最低展示量）；**低 CTR 判定用自身历史基线**（禁止行业均值），并经**品牌词过滤**（brand query 剔除）；排名 11–20 机会位清单。  
**Files:** `apps/api/app/services/rules_keywords.py`, `apps/api/tests/test_rules_keywords.py`  
**依赖：** T5
- [ ] 内耗/低 CTR（自身基线）/品牌词剔除/机会位各至少 1 命中夹具 + 1 未命中夹具
- [ ] 验收：阈值改配置后结果变化且 `diagnosis_rule_config_versions` 新版本被 run 记录

---

### Task 8: 规则集 R3 — 内容与内链（因果链层 4–5）

**目标：** 内容风险信号（**字数+标题结构+页面类型+自身页面群体表现综合**，不单看字数；仅同页面类型可比）；内链不足（**`url_relation_versions` 钉版本的入度** vs 同层页面中位数）；价值掉榜页面时序归因提示（rankable→掉榜窗口的来源日缺失检查）。所有结论措辞为「风险信号」。  
**Files:** `apps/api/app/services/rules_content.py`, `apps/api/tests/test_rules_content.py`  
**依赖：** T5
- [ ] 夹具覆盖薄内容/低入度/掉榜三场景 + LPV partial 不参与判断
- [ ] 验收：外链层（6）规则不在二期实现，报告显示 `not_implemented` 占位而非「没有问题」

---

### Task 9: Chat 会话 API + SSE（结构化 claims）

**目标：** 会话/消息 CRUD + 流式问答；上下文装配器按 `CHAT_CONTEXT_CONTRACT.md`（站点摘要 + Top LPV 快照行 + 相关 findings 检索），token 预算裁剪；**模型输出结构化 claims JSON（断言+数值+evidence_refs）后渲染 answer**；`chat_messages` 落 claims、citations 与装配指纹；SSE 协议含事件类型/持久化/断连恢复/错误/结束；**crawl 页面内容仅作不可信数据注入，防 Prompt Injection**。  
**不做：** 直接执行任何写操作工具。

**Files:** `apps/api/app/api/routes_chat.py`, `apps/api/app/services/chat_context.py`, `apps/api/app/llm/prompts.py`, `apps/api/tests/test_chat_api.py`  
**依赖：** T3+T1
- [ ] SSE 事件协议对照冻结契约测试；claims JSON Schema 校验；限额超限 → 明确 4xx
- [ ] 验收：Chat 明确支持的问题类型清单落地；LPV 数据断言经 freshness 检查（409 仅限 LPV 依赖路径）

---

### Task 10: 服务端 claims 证据校验

**目标：** 逐条校验 claims：引用存在/归属本站/归属当前诊断或快照/**数值可由证据复算**/未使用不完整数据/币种一致/证据未失效；校验通过的回答标记可信，未通过的数值断言打标 `unverified` 并在 UI 显著提示；「数据不足」路径为受支持返回格式。  
**Files:** `apps/api/app/services/chat_verify.py`, `apps/api/tests/test_chat_verify.py`  
**依赖：** T9
- [ ] 编造数值/跨站引用/失效证据/币种不一致四类必被拦截；纯解释性文本不误报
- [ ] 验收：校验失败不阻断回答但必须降级标注（审计留痕）

---

### Task 11: 诊断建议生成（finding → 建议 brief）

**目标：** 对 open finding 批量生成建议 brief（DeepSeek，purpose=suggestion 独立计数）；brief 含「证据（自动填充自冻结证据）+ 真实经验补充位（留空给用户）」；产出落 `agent_tasks(proposed)`；**生成失败仅置 `generation_status=failed`（可重试），人工任务不创建或保持不存在，绝不产生 failed 终态任务**；诊断完成与建议生成解耦。  
**Files:** `apps/api/app/api/routes_diagnosis.py`（生成端点）, `apps/api/app/services/agent_orchestrator.py` 部分, `apps/api/tests/test_suggestion_generation.py`  
**依赖：** T5+T8+T1
- [ ] 写失败测试 → 实现 → 绿（生成失败重试后成功；失败不产生任务终态记录）
- [ ] 验收：brief 模板无编造数据字段；每站点每日 suggestion 限额生效；生成成功率可独立统计

---

### Task 12: 审批工作流（状态机冻结）

**目标：** `agent_tasks` 人工任务状态机端点：approve / dismiss / **complete（人工完成确认）/ block（标记暂无法推进）/ reopen（合法迁移按 M0 冻结表）**；迁移合法性校验（非法直跳 422）；全部写 `audit_events`（含审批人/时间/拒绝原因；批量审批逐条留痕）；**仓库内不存在任何将 agent_tasks 变更直接应用于站点业务表的代码路径**。  
**Files:** `apps/api/app/api/routes_agent.py`, `apps/api/tests/test_agent_approval.py`  
**依赖：** T3+T11
- [ ] 状态机全迁移表测试（含 reopen/block 合法与非法路径）
- [ ] 验收：`completed` 仅能由人工确认触达；任务状态机中不存在 LLM 生成失败触达的终态；全链审计可追溯

---

### Task 13: Agent 任务模型 API 收口

**目标：** 任务列表（按 site/状态/因果链层过滤）、详情（含来源 finding 与冻结证据展开）、**同 finding 同类型仅一条有效未完成建议（部分唯一索引）**、复合 FK + API 层双重的跨站归属校验。  
**Files:** `apps/api/app/api/routes_agent.py` 增量, `apps/api/tests/test_agent_api.py`  
**依赖：** T12
- [ ] 去重约束与跨站 401/404 测试；分页排序对照 OpenAPI
- [ ] 验收：产品文案与 API 描述均为「建议与审批编排」，无自主执行暗示

---

### Task 14: Manager 编排器（与诊断解耦）

**目标：** 诊断 run complete 后**独立异步触发**（独立重试、幂等，失败不影响诊断终态）：findings 按因果链排序、跨规则去重（finding_identity 同页面同问题合并）、产出「本轮优先级任务清单草稿」（仅 proposed，待人工批准）。  
**Files:** `apps/api/app/services/agent_orchestrator.py`, `apps/api/tests/test_orchestrator.py`  
**依赖：** T13+T11
- [ ] 混合 findings 夹具 → 清单因果链有序、无重复；编排失败重试幂等
- [ ] 验收：编排触发/失败/重试均有审计事件

---

### Task 15: 前端 Diagnosis 页

**目标：** 诊断报告视图：run 状态、因果链分组 findings（severity 色阶）、**`blocked/insufficient_data` 与层 6 `not_implemented` 标注**、证据展开（读冻结快照，历史报告可复现，引用行跳转 Pages/Data Sources 对应数据）、建议/审批操作、Agent 任务清单区块；LPV 相关 409 复用一期提示组件。  
**Files:** `apps/web/src/pages/DiagnosisPage.tsx`, 路由/i18n/api hooks 增量, 组件测试  
**依赖：** T14（对照冻结 OpenAPI）
- [ ] vitest 覆盖渲染/操作/409/insufficient_data 分支；双语 key 完整
- [ ] 验收：siteId 缓存隔离与一期一致；历史 run 打开时数值与冻结快照一致

---

### Task 16: 前端 Assistant 页 + 验收收口

**目标：** Chat 页（SSE 流式渲染、claims 校验徽标、unverified 显著提示、数据不足态）；i18n；`docs/qa/manual-ai-checklist.md`（限额/降级/审批链/反编造/历史复现人工核验项）与验收夹具（夹具站点 + 预置 findings + 预期报告）。  
**Files:** `apps/web/src/pages/AssistantPage.tsx`, `docs/qa/manual-ai-checklist.md`, `docs/qa/manual-deferral-template.md` 增量  
**依赖：** T15+T9 合入，最后收口
- [ ] vitest 全绿；后端全测试套回归零失败
- [ ] 验收：手工清单真实站点走通「诊断 → 建议 → 审批 → 人工完成确认」闭环；AI 全程零站点写入

---

## 里程碑验收标准（整体 Definition of Done）

1. 空库迁移链一期+二期全通过，**33+9 表**与字典零偏差（含账本与墓碑）。
2. **规则逻辑夹具验收**与**真实站点数据验收**分开计：夹具全绿后，真实站点（bebcare 或等价）手工清单走通诊断→建议→审批闭环；无数据的规则输出 `insufficient_data`，不得把「没有观察到问题」表述为「没有问题」。
3. **历史报告复现：** 重开历史 run，报告数值全部来自冻结 `evidence_snapshot_json`，与当前来源行无关。
4. 可靠性矩阵场景全绿：双 worker 并发、崩溃恢复 fencing、重复执行幂等、Redis 故障 fail-closed、审批竞态。
5. 全部 LLM 调用可在 `llm_usage_events` 按 site/purpose/model 对账，含 pricing_version；限额真实生效。
6. Chat 回答 claims 可逐条复算；`unverified` 断言在 UI 可辨识。
7. 代码检索证明：无 AI 输出直接写 `site_config_versions` / `business_profiles` / `money_pages` 等站点业务表的路径。

## 评审采纳记录（2026-12-04 外部评审 → v1.1）

| 评审项 | 采纳位置 |
| --- | --- |
| P0-1 表数量不一致 + 缺规则配置版本模型 | 新增 `diagnosis_rule_config_versions`，冻结为 7 张表；T0/T3/DoD 已统一 |
| P0-2 证据必须真正不可变 | 设计原则 5；`evidence_snapshot_json` + 版本钉住清单；T2/T15；内链改用 `url_relation_versions` |
| P0-3 规则未达可执行规格 | 设计原则 3/4；M0 `AI_DIAGNOSIS_RULES.md` 15 字段规格；R1 五状态、R2 品牌词+自身基线、R3 综合判定与风险信号措辞 |
| P0-4 诊断任务可靠性 | T4 租约/fencing/幂等/恢复；`AI_GROWTH_RELIABILITY_MATRIX.md` 在 M0 冻结 |
| P0-5 Chat 引用防编造 + 分级门禁 | 设计原则 6/8；T9 结构化 claims、T10 服务端复算；head stale 仅约束 LPV 依赖规则 |
| P0-6 Agent 状态机语义 | 设计原则 1；`completed`=人工完成确认；T12 迁移表冻结；T13 去重与跨站校验 |
| P0-7 LLM 成本计量口径 | 设计原则 9；T1 原子预留/fail-closed/pricing_version；字典增量含计量字段 |
| P1（finding 身份/幂等/SSE 协议/Prompt Injection/页面权限/Manager 触发/层 6 标注/T1-T3 依赖） | 分别落 M0 各契约、T9/T13/T14、并行依赖说明、设计原则 2 |

## 评审采纳记录（第二轮，2026-12-04 → v1.2）

| 评审项 | 判断 | 采纳位置 |
| --- | --- | --- |
| P0-1 八份冻结文件未产出、字典/OpenAPI 仍是一期内容 | **属实，属 T0 待办而非计划缺陷**；同时采纳「二期文档标注 M0 草稿、不与一期已冻结状态混淆」建议 | 冻结声明条件 1–6；T0 交付物增加 design-freeze README 二期索引小节 |
| P0-2 agent_tasks 的 failed 状态语义冲突 | **采纳**：生成状态与人工任务状态二分（generation_status: pending/running/succeeded/failed；任务状态机 proposed→approved→completed/dismissed/blocked）；T12 移除 fail 端点；T11 生成失败不产生任务终态 | 数据模型 agent_tasks 行、T11/T12 |
| P0-3 证据不可变需落库契约 | **采纳**：触发器/约束方案（仅 queued/running 可改快照列）、版本引用必须可恢复、服务层定位校验 | 数据模型「证据快照不可变的数据库契约」、M0 字典增量要求、T3 |
| P0-4 7 张表字段级设计缺失 | **属实，属 T0 交付标准**：字典增量要求已细化为字段/枚举/复合 FK/状态迁移/JSON 结构/并发谓词/触发器 | M0 `DATA_DICTIONARY.md` 增量行 |
| P0-5 可靠性矩阵未形成 | **属实，属 T0 交付**；评审列举的 9 类场景并入 `AI_GROWTH_RELIABILITY_MATRIX.md` 必覆盖清单 | M0 可靠性矩阵行 |
| 细节 1：LLM 失败用量计量口径 | **采纳**：未发出请求不计费不记录；已到达 Provider 的超时/中断按 status=unknown 记录并消耗预留；重试不重复预留；Redis 预留与 PG 终态对账规则 | M0 `LLM_PROVIDER_CONTRACT.md` 行 |
| 细节 2：ruleset_version 与 rule_config_version 混淆 | **采纳**：双版本独立演进、run 同时记录、配置显式发布生效且不可覆盖、禁用规则后旧 findings 处置策略 | 数据模型「规则双版本管理」、M0 `AI_DIAGNOSIS_RULES.md` 行 |

## 评审采纳记录（第三轮，2026-12-04 → v1.3）

| 评审项 | 判断 | 采纳位置 |
| --- | --- | --- |
| P0-1 快照 write-once 规则矛盾（「queued/running 可更新」vs「写入后禁止 UPDATE」） | **采纳**：统一为 write-once——仅允许从 NULL 写入一次，任何状态不得修改/清空；重装证据=新建 run；触发器按 `OLD IS NULL` 判定而非状态检查 | 数据模型「证据快照不可变的数据库契约」、M0 字典行 |
| P0-2 LLM 计量缺 logical/physical 请求区分 | **采纳**：`logical_request_id` + `provider_attempt_id` 双 ID，每次物理请求一行；限额口径后续在第四/五轮评审中收敛为「仅调用次数」（见第五轮记录） | 数据模型 `llm_usage_events` 行、M0 `LLM_PROVIDER_CONTRACT.md` 行 |
| P0-3 七表复合约束清单 | **采纳**：findings (site_id, run_id) 复合唯一+FK、agent_tasks (site_id, finding_id) 复合 FK、chat_messages seq 唯一+client_request_id 幂等键、规则配置版本 INSERT-only+发布指针、**generation_status × 任务状态合法组合 CHECK/触发器** | M0 `DATA_DICTIONARY.md` 增量行、数据模型「状态组合合法性」 |
| P0-4 矩阵须冻结每个场景的预期结果 | **采纳**：评审 9 场景连同预期结果逐条写入矩阵交付要求；T16 仅执行冻结场景 | M0 `AI_GROWTH_RELIABILITY_MATRIX.md` 行 |
| 建议的 T0 撰写顺序 | **采纳**：Spec → 规则字典 → 三契约 → 字典增量 → OpenAPI → 矩阵 → README 索引+交叉评审 | T0 任务说明 |

## 评审采纳记录（第四轮，2026-12-04 → v1.4）

| 评审项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| P0-1 LLM 限额口径不统一 | **采纳（决策：仅调用次数限额）** | 计划要求明确维度但契约未答 → 限额维度冻结为调用次数；Token/成本为监控对账指标，如需上限回 M0 | 计划与契约治理口径一致 |
| P0-2 规则配置同站复合 FK | **采纳** | runs.config_version_id / findings.rule_config_version_id 为普通 FK → 加 `diagnosis_rule_config_versions` UK (site_id,id) 并改复合 FK；superseded_by_run_id 同样改复合 FK | 数据库层阻断跨站引用 |
| P0-3 client_request_id 幂等作用域 | **采纳** | 全局 UK → 复合唯一 (site_id, session_id, client_request_id) | 多会话/多站点隔离与重试安全 |
| P0-4 SSE 未验证内容展示策略 | **采纳** | 仅事件顺序 → 增加 UI 展示策略：delta 校验前为未验证临时内容，按 verified/partial/unverified 逐条更新，失败清结论展示 | 校验前不得呈现可信结论 |
| P1-1 场景计数不一致 | **采纳** | README 30 → 统一 32（以矩阵逐项 A7/B5/C5/D6/E5/F4 为准），矩阵头部标注总数 | 避免覆盖率统计错误 |
| P1-2 API 路径前缀 | **采纳** | Spec `/sites/{site_id}` → 统一 `/api/sites/{site_id}`（与 OpenAPI 一致） | 前后端路径唯一来源 |
| P1-3 爬虫状态枚举映射 | **采纳** | 五状态为自造语义 → 增加映射表（一期 status ∈ {skipped,failed,fetched} + error 细分），并诚实声明一期无法区分「任务失败 vs 页面不可达」 | 不另造状态语义 |
| P1-4 文档名与交叉引用 | **采纳** | Spec/计划中「DATA_DICTIONARY.md 增量 / openapi-frozen.md 增量」→ 统一为 `DATA_DICTIONARY_PHASE2.md` / `OPENAPI_PHASE2.md` | 消除引用歧义 |

## 跨文档一致性检查清单（M0 冻结前逐项核对）

| # | 检查项 | 涉及文档 | 状态 |
| --- | --- | --- | --- |
| 1 | LLM 限额维度：计划原则 9 = Provider 契约 §3（仅次数） | 计划 ↔ LLM_PROVIDER_CONTRACT | ✅ 已统一 |
| 2 | 规则配置版本同站复合 FK：字典 §2 UK(site_id,id) ↔ §3/§4 复合 FK | DATA_DICTIONARY_PHASE2 内部 | ✅ 已统一 |
| 3 | 幂等键作用域：字典 §5 复合唯一 ↔ Chat 契约 §4 ↔ OpenAPI §3 | 字典 ↔ Chat ↔ OpenAPI | ✅ 已统一 |
| 4 | SSE 展示策略：Chat 契约 §4 ↔ OpenAPI §4 事件序 | Chat ↔ OpenAPI | ✅ 已统一 |
| 5 | 场景计数**当前值**核对：矩阵头部 = README = ops 文档 = **48**（A7/B5/C16/D7/E5/F8） | 矩阵 ↔ README ↔ ops | ✅ 已统一 |
| 6 | 路径前缀 /api/sites/{site_id}：Spec §7 ↔ OpenAPI 头部 | Spec ↔ OpenAPI | ✅ 已统一 |
| 7 | 爬取状态映射：规则 R1 ↔ 一期 crawl_urls 实际枚举 | AI_DIAGNOSIS_RULES ↔ 一期字典/代码 | ✅ 已映射 |
| 8 | 文档名：Spec 头部 ↔ 计划 M0 表 ↔ README 索引 ↔ 实际文件名 | 全部 | ✅ 已统一 |
| 9 | 状态机迁移表：Agent 契约 §4 ↔ OpenAPI §2 端点集 | Agent ↔ OpenAPI | ✅ 已核对 |
| 10 | 快照 write-once：主 Spec §4.1 ↔ 字典 §8 触发器 ↔ 矩阵 B1 | Spec ↔ 字典 ↔ 矩阵 | ✅ 已核对 |
| 11 | 复合 FK SET NULL 语义：superseded_by_run_id 用列列表语法（PG15+），不触碰 site_id NOT NULL | 字典 §4 | ✅ 已统一 |
| 12 | 规则配置发布闭环：字典状态机（draft→published→superseded）↔ 触发器 §8 ↔ OpenAPI publish ↔ 规则字典 §1.1 | 字典 ↔ OpenAPI ↔ 规则 | ✅ 已统一 |
| 13 | 限额计数口径：计划原则 9 ↔ LLM 契约 §2.1/§3 ↔ 矩阵 C 组 ↔ Spec 规则 9 | 计划 ↔ LLM ↔ 矩阵 ↔ Spec | ✅ 已统一 |
| 14 | 版本号与文件名交叉引用：计划/Spec/README 无 `12-xx` 占位、上游版本号一致 | 全部 | ✅ 已统一 |
| 15 | 规则配置「内容不可变 vs 状态迁移」二分 + 并发发布协议 | 字典 §2/§8 ↔ 规则 §1.1 ↔ OpenAPI §5 | ✅ 已统一 |
| 16 | LLM purpose 仅 chat/suggestion（方案 A）：字典 CHECK ↔ LLM 契约 §3 ↔ Spec 规则 10 ↔ 矩阵 C4 ↔ 模块职责矩阵 | 全部 | ✅ 已统一 |
| 17 | 密钥口径：本期仅环境变量，不落库 | LLM 契约 §4 ↔ 计划 T1/M0 行 | ✅ 已统一 |
| 18 | logical_request_id 幂等预留：Provider 接口显式入参 + **账本权威预留状态机**（写前提交 dispatched、终态不删行、原桶退款）+ 释放/恢复规则 + 矩阵 C6–C12 | 字典 §10 ↔ LLM 契约 §2.1 ↔ 计划 T1 ↔ 矩阵 | ✅ 已统一 |
| 19 | Spec 与字典配置版本语义一致（无 INSERT-only 残留） | Spec §5/§6 ↔ 字典 §2 | ✅ 已统一 |
| 20 | 规则发布锁类型与 PG 类型匹配（站点行锁 SELECT...FOR UPDATE，非 UUID advisory lock） | 字典 §2 ↔ OpenAPI publish | ✅ 已统一 |
| 21 | 场景计数**当前值**核对（与检查项 5 同一断言，矩阵头部为准；**本清单不保留历史演进数字**，历史仅见各轮采纳记录） | 矩阵 ↔ README ↔ ops | ✅ 已统一 |
| 36 | 三口径统一：`OCCUPIED`（额度判定 + Redis 重建，含 reserved）/ `CONSUMED`（报表）/ `REFUNDABLE`（退款） | LLM §2.1 ↔ 字典 §10 ↔ 队列 cron ↔ 保留 §5 ↔ 计划原则 9 ↔ Spec 规则 9 | ✅ 已统一 |
| 37 | 恢复与对账权威 = 账本（+墓碑）；`llm_usage_events` 不参与额度恢复/退款判定 | LLM ↔ 字典 ↔ 队列 ↔ 保留 ↔ 计划 | ✅ 已统一 |
| 38 | 运维文档覆盖新场景：队列验收 C1–C16、出站文档计数 48、README 9 表 | ops 三文档 ↔ 矩阵 ↔ README | ✅ 已统一 |
| 39 | 额度准入：T2 额度桶 advisory lock 内判定、**允许条件 `COUNT(OCCUPIED) <= limit`**（禁 `>= limit`）、锁外更新 Redis | LLM §2.1 ↔ 字典 §10 ↔ 计划 T1 ↔ 矩阵 C15 | ✅ 已统一 |
| 40 | 退款与缓存语义：`cache_state`（not_applied/applied/unknown）决定是否 Redis 减一；**禁止未加一却减一** | 字典 §10 ↔ LLM §2.1 ↔ 审计 §9 ↔ 矩阵 C8/C15/C16 | ✅ 已统一 |
| 31 | 永久幂等：账本 UK + **墓碑 UK（INSERT-only、永久）**；归档流程校验行数一致；墓碑命中语义（result_expired） | 字典 §10/§11 ↔ LLM §2.1 ↔ 保留文档 ↔ 矩阵 C14 | ✅ 已统一 |
| 32 | 并发线性化：**先 PG 后 Redis**（T1 仅 INSERT 账本，败者不触碰 Redis）；额度判定在**额度桶 advisory lock 内**以 PG COUNT 为权威（允许条件 `<= limit`），Redis 仅缓存 | 字典 §10 ↔ LLM §2.1 ↔ 计划 T1 ↔ 矩阵 C13/C15 | ✅ 已统一 |
| 33 | T3 迁移覆盖 **9 张表**（含账本与墓碑）及其触发器/UK/归档 DELETE 条件 | 计划 T3 ↔ 字典 ↔ DoD 33+9 | ✅ 已统一 |
| 34 | Chat 单一权威映射字段：`chat_messages.logical_request_id`（**移除第二个 logical ID 字段**） | 字典 §5 ↔ Chat §4 ↔ LLM §2.1 | ✅ 已统一 |
| 35 | 版本与计数引用：ops 三文档上游 = **v1.15**；矩阵计数 = **48**；表数 = **9**（**只核对当前值**，历史演进链仅保留在各轮采纳记录中） | 全部 | ✅ 已统一 |
| 41 | Redis 计数**非权威**：不得独立作出最终准入/拒绝决定（偏高不得拒绝、偏低不得放行），唯一拒绝依据 = PG 锁内 `COUNT(OCCUPIED) > limit`；阈值表述全库统一为「仅 `> limit` 才拒绝」 | LLM §2.1 ↔ 字典 §10 ↔ 矩阵 C15 | ✅ 已统一 |
| 42 | **T2 隔离级别 = `READ COMMITTED`**（显式声明，禁 RR/SERIALIZABLE），且加锁与 `COUNT(OCCUPIED)` 为两条顺序命令（禁合并为单条语句/函数）；C15 断言 `SHOW transaction_isolation` 与生产一致 | LLM §2.1 ↔ 字典 §10 ↔ 矩阵 C15 | ✅ 已统一 |
| 43 | **Redis 额度键唯一模板** `llm_quota:{site_id}:{purpose}:{quota_bucket}`（`quota_bucket` = 8 位 `yyyyMMdd` Asia/Shanghai 预留日；单一 Key 构造函数；禁在读写侧用当前日期重算）；预留/退款/重建/清理同一 Key | LLM §2.1·§3 ↔ 字典 §10 ↔ 队列 cron ↔ 保留 §4/§5 ↔ 矩阵 C8/C15 | ✅ 已统一 |
| 44 | `cache_state` **写前未知**：加一前先落 `unknown` 并提交，成功置 `applied`，失败/超时/进程中断保持 `unknown`；`not_applied` 仅表示「从未尝试加一」；`unknown` 永不盲目减一 | LLM §2.1 ↔ 字典 §10 ↔ 队列 cron ↔ 矩阵 C8/C16 | ✅ 已统一 |
| 27 | LLM 预留权威：账本 `llm_reservations`（UK/状态机/写前提交/quota_bucket/result_ref）↔ LLM 契约 §2.1 ↔ 队列对账 cron ↔ 保留期 | 字典 §10 ↔ LLM ↔ 队列 ↔ 保留 | ✅ 已统一 |
| 28 | 审计事件命名统一为 `llm.egress_blocked`（LLM 契约 §4.1/§6 ↔ 字典 §9 ↔ 出站文档 §5 ↔ 矩阵 F5/F6/F8） | 四处一致 | ✅ 已统一 |
| 29 | Chat 幂等映射：`client_request_id` → 持久化 `logical_request_id`（复用、并发占位、重试须新 ID） | Chat §4 ↔ 字典 §5 ↔ LLM §2.1 ↔ 矩阵 D7 | ✅ 已统一 |
| 30 | 会话删除能力：本期**不提供**手动删除（无软删字段/无端点），保留文档已移除该承诺 | 保留文档 §2 ↔ 字典 §5 ↔ OpenAPI §3 | ✅ 已统一 |
| 22 | 品牌词来源：`business_profiles.profile_json.brand_name`（一期无独立列），缺失时 R2 `blocked` | 规则 §1.2 ↔ 一期字典 | ✅ 已修正 |
| 23 | 出站策略：DeepSeek 独立通道、base_url 仅环境变量、DNS 钉住、禁跨主机重定向 | `egress-firewall-phase2.md` ↔ LLM 契约 ↔ 矩阵 F5/F6 | ✅ 已统一 |
| 24 | 队列与 cron：租约领取、退避/死信、4 个 cron、并发上限 | `QUEUE_CONTRACTS_PHASE2.md` ↔ 字典租约字段 ↔ 矩阵 A/C | ✅ 已统一 |
| 25 | 保留与站点删除：**9 表**保留期（账本归档→永久墓碑）、被引用版本豁免 TTL、Redis 键显式清理 | `retention-and-site-delete-phase2.md` ↔ 一期 site_delete/backup-retention ↔ 矩阵 F7 | ✅ 已统一 |
| 26 | 口径七项：时区（站点时区日）、生成内容语言、审计事件契约、资源并发上限、观测告警、端点限流、外发数据清单 | 规则/Chat/字典 §9/LLM §3·§4.1·§6/OpenAPI §6/队列契约 | ✅ 已统一 |

> 未解决问题清单：**无未决 P0/P1**——历轮评审项与记忆对照审计项已全部关闭；最终冻结仍待人工评审（README 保持 0/11 已评审状态，文档修订完成不等于冻结通过，更不代表可开始 T1）。

## 评审采纳记录（第六轮，2026-12-04 → v1.6）

| 评审项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| P0-1 规则配置 INSERT-only 与状态迁移矛盾 | **采纳** | 「INSERT-only」→ 二分定义：①配置内容不可变（config_json/hash/version 等列禁改）②status 仅 draft→published→superseded；触发器列白名单；新增并发发布协议（advisory lock 串行化、部分唯一索引冲突→409 `config_publish_conflict`、发布失败事务回滚旧 published 保持有效） | 四项条件同时成立且可执行 |
| P0-2 logical_request_id 缺幂等预留 | **采纳** | INCRBY +1 → **SET NX inflight 键幂等预留**；`logical_request_id` 成为 Provider 接口显式入参（计划 T1 接口同步）；重发/重试不重复占额；全部未发出才释放；任一已发出（含 unknown）永不释放；对账按 (site_id,purpose,logical_request_id) 聚合 | 每业务请求恰占一次额度 |
| P1-1 diagnosis purpose 与模块职责冲突 | **采纳方案 A** | 删除 diagnosis LLM purpose：字典 CHECK、LLM 契约 §3（chat 50 / suggestion 20）、Spec 规则 10、矩阵 C4、计划原则 10/数据模型 全部同步 | 诊断引擎保持纯规则引擎，避免诊断能力依赖 LLM |
| P1-2 密钥口径不一致 | **采纳** | 「密钥加密存储 / 复用 token_crypto」→ **本期仅 DEEPSEEK_API_KEY 环境变量注入，不新增 LLM 凭证库存储**；token_crypto 仅属一期 Google 凭证 | 实现无歧义 |
| P1-3 交叉引用残留 | **采纳** | Spec §9 v1.3→v1.6；Spec 修订说明标注为历史记录；上游依据→v1.6 | 交叉引用完全一致 |

## 评审采纳记录（第七轮，2026-12-04 → v1.7）

| 评审项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| P0-1 Spec INSERT-only 残留 + 锁类型错误 | **采纳** | Spec §5/§6「INSERT-only」→「内容不可变+状态受控迁移」；字典/OpenAPI `pg_advisory_xact_lock(site_id)` → **站点行锁 `SELECT id FROM sites WHERE id=:site_id FOR UPDATE`** | UUID 不适用 bigint advisory lock；行锁简单可执行 |
| P0-2 SET NX 非完整幂等协议 | **采纳** | SET NX 两步操作 → **Lua 单次 EVAL 原子「检查+占额+建标记」**；预留状态机 reserved→dispatched→succeeded/failed；请求指纹（sha256 purpose+messages）防同 ID 异内容（409 `llm_request_conflict`）；重入按状态返回 in_progress/复用结果；reserved 可退款/dispatched 永不退款；崩溃恢复与 TTL 过期语义冻结；矩阵新增 C6–C10 五个并发/故障场景（总数 32→37） | 幂等从标记升级为可执行、可测试的状态机契约 |
| P1 README 版本引用 | **采纳** | v1.5 → v1.7 | 当前上游引用一致 |

## 评审采纳记录（第八轮 · 项目记忆对照审计，2026-12-04 → v1.8）

> 本轮不是外部评审，而是对照**项目记忆中的一期事实与运维契约**（`project_memory.md`、`DATA_DICTIONARY.md`、`docs/ops/*`、`site_delete.py`、`business_profiles` 实际结构）做的遗漏审计。

| 审计项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| **A1 品牌词字段不存在** | **硬错误，已修** | 规则 §1.2「`business_profiles.brand_name`」→ **`profile_json.brand_name` 键契约**（一期 `business_profiles` 仅 id/site_id/profile_json/updated_at）；键缺失且无 `brand_terms_extra` → R2 `blocked`（不得当作无品牌词） | 原写法无法实现 |
| **A2 T1 口径未同步** | **已修** | 计划 T1「SET NX」→ Lua 原子幂等预留状态机（与 LLM 契约 v1.7 一致） | 交叉一致 |
| **B1 DeepSeek 出站未定义** | **新增文档** | 无 → `docs/ops/egress-firewall-phase2.md`：独立通道（不经 SafeHttp）、base_url 仅环境变量、DNS 钉住 + 公网校验、TLS 强制、禁跨主机重定向、放行清单、`llm.egress_blocked` 审计告警；矩阵 F5/F6 | 一期防火墙仅允许站点白名单钉住 IP，DeepSeek 为部署阻塞项 |
| **B2 队列契约未增量** | **新增文档** | 无 → `docs/ops/QUEUE_CONTRACTS_PHASE2.md`：diagnosis_queue（租约/退避/死信/入队失败释放）、suggestion_generation（幂等键、每站 1、与诊断解耦）、4 个 cron（租约清扫、额度对账、inflight GC、保留清理）、资源并发上限、观测告警 | 一期 QUEUE_CONTRACTS 仅覆盖 value_recompute + GA4 outbox |
| **B3 保留策略未定义** | **新增文档** | 无 → `docs/ops/retention-and-site-delete-phase2.md`：7 表保留期、**被引用一期版本行豁免 TTL**（否则历史报告显式失败）、恢复后 Redis 状态失效按 fail-closed | 一期有明确保留口径，二期 7 表无策略 |
| **B4 站点删除语义未定义** | **新增文档** | 无 → 同上文档 §4：在途 run 置 `failed(site_deleted)`、任务/会话 CASCADE、Redis 键显式 SCAN+UNLINK（不依赖 TTL）、审计 payload、Redis 清理失败不回滚事务；矩阵 F7 | 一期 site_delete 有 `allow_site_cascade_delete` + 在途行标记的既有模式 |
| **C1 时区口径** | **已冻结** | 规则窗口未声明 → **按站点时区日**（`sites.timezone` IANA，跨 DST 沿一期映射），run 记录 `data_through_date` | 一期有站点时区语义 |
| **C2 生成内容语言** | **已冻结** | 未定义 → findings/模板**中文权威**（不做模板自动翻译，避免新增翻译 LLM 用途）；Chat 回答跟随提问语言；`users.locale` 仅影响 UI | 一期双语 + locale |
| **C3 审计事件契约** | **已冻结** | 只说「写 audit_events」→ 字典 §9：action 命名表 + payload 必填字段 + 同事务 + 批量逐条 + `site_id_historical` 语义 | 一期审计表结构固定，需冻结命名防漂移 |
| **C4 资源与并发上限** | **已冻结** | 未定义 → 诊断 worker ≤2、每站 1 run、建议每站 1、LLM 每站 ≤2/全局 ≤8、快照 ≤2MB | 用户长期约束：限制资源消耗、放缓处理 |
| **C5 观测与告警** | **已冻结** | 未定义 → LLM 契约 §6（7 项指标 + 告警条件，含预留泄漏与外发拦截）+ 队列契约 §5（run 时长/失败/队列深度/租约回收） | 无既有观测契约可继承 |
| **C6 端点限流** | **已冻结** | 未定义 → OpenAPI §6：触发诊断 10/h/站、Chat 30/min/用户、审批 60/min/用户、配置 20/h/站，429 `rate_limited` | 一期有 login_throttle 先例 |
| **C7 外发数据清单** | **已冻结** | 未声明 → LLM 契约 §4.1：允许/禁止外发清单 + Provider 层白名单裁剪 + 越界写 `llm.outbound_blocked` 并告警 | 站点数据将发往第三方，需 ops 级声明 |

**范围影响：** 冻结包由 8 份扩为 **11 份**（8 设计 + 3 运维增量）；矩阵场景 37 → **40**（新增 F5/F6/F7）。

## 评审采纳记录（第九轮，2026-12-04 → v1.9）

| 评审项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| **P0-1 LLM 失败终态语义不闭合** | **采纳** | failed 时 DEL inflight 键（丢失已消耗额度的身份，同 ID 可二次占额）→ **账本行永不因失败删除**；终态语义表冻结：未发出请求的失败退款一次、已发出请求的失败/unknown/成功均不退款，同 ID 重提返回原状态或 `result_ref`（不占额、不重调）；`result_ref` 指向 `chat_messages.id`/`agent_tasks.id`/错误码，**结果持久化失败 → state 保持 unknown**；业务重试必须使用新 ID | 幂等身份不可随失败丢失 |
| **P0-2A 跨日退款扣错桶** | **采纳** | 退款按当前日期拼 quota key → 账本记录预留时的 **`quota_bucket`**，退款**回原桶** | 跨日退款必须回到预留桶 |
| **P0-2B dispatched 崩溃后对账漏额** | **采纳** | 对账以 `llm_usage_events` 为权威 → **新增 `llm_reservations` PG 权威账本（第 8 张表）**；**写前提交** `dispatched`（发出请求前提交）；对账权威=账本（消耗数 = dispatched/succeeded/failed[attempt_count>0]/unknown）；Redis inflight 降级为**可丢失缓存**，丢失后由账本重建 | 仅靠可丢失的 Redis 键无法保证「dispatched 永不退款」 |
| **P0-2C TTL 到期复用同 ID** | **采纳** | TTL 24h 后同 ID 按新调用处理 → **一个 logical_request_id 永久代表一次业务调用**（账本 UK 保证，无 TTL 复用）；新业务调用必须新 ID；账本保留 ≥365 天覆盖结果恢复/重试/对账窗口 | 额度与用量对账口径必须一致 |
| **P1-1 审计事件命名不一致** | **采纳（统一为 `llm.egress_blocked`）** | `llm.outbound_blocked` / `llm.egress_blocked` 并存 → 全部统一为 **`llm.egress_blocked`**（LLM 契约 §4.1 与 §6 指标 `llm_egress_blocked_total`、字典 §9、出站文档 §5、矩阵 F5/F6/F8） | 审计/告警/指标/测试必须同名 |
| **P1-2 重定向测试预期不准确** | **采纳** | F6「不发出任何请求」→ 拆为 **F6**（base_url 非白名单：**不发出初始请求**）与 **F8**（跨主机重定向：**不跟随、不发第二个请求**，初始请求已发出属正常） | 与真实网络行为一致 |
| **P1-3 Chat 幂等键与 logical ID 映射未冻结** | **采纳** | 未定义 → 首次请求生成并**持久化** `chat_messages.logical_request_id`；同 `client_request_id` 重发**必须复用**；并发以唯一约束事务占位（冲突返回 in_progress/复用），未完成请求不得被第二个请求触发 Provider；业务重试须新 ID；矩阵新增 **D7** | 否则 Chat 表面幂等而 Provider 层重复占额 |
| **P1-4 Spec 版本引用残留** | **采纳** | Spec §9 v1.6 → **v1.9**；Spec 升 v0.4；一致性清单场景计数改为历史演进链（32→37→40→44） | 交叉引用一致 |
| **会话软删除契约缺口** | **采纳（本期不做）** | 保留文档承诺「软删 + 7 天后物理删除」但无字段/端点 → **移除该承诺**，明确本期不提供手动删除会话（如需须回 M0 补字段/接口/状态语义） | 冻结契约不得承诺不存在的能力 |

**范围影响：** 新增第 8 张表 `llm_reservations`（33+7 → **33+8**）；矩阵 40 → **44**（C10 改写 + 新增 C11/C12/D7/F8）。

## 评审采纳记录（第十轮，2026-12-04 → v1.10）

| 评审项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| **P0-1 账本保留期与「永久唯一」冲突** | **采纳方案 1（永久墓碑）** | 账本 ≥365 天后删除即失去唯一性依据 → **新增 `llm_reservation_tombstones`（第 9 张表，INSERT-only、永久保留）**：账本行到期**归档**（同事务写墓碑 + 删账本，校验行数一致，失败整批回滚）；幂等查询顺序 = 账本 → 墓碑；墓碑命中 `succeeded` 且 `result_ref` 不可用 → **409 `llm_result_expired`** | 承诺永久幂等就必须永久保留唯一性依据 |
| **P0-2 并发预留 Redis 计数竞态** | **采纳** | 「账本 UK + 预留事务」未定义线性化 → **先 PG 后 Redis**：T1 仅 INSERT 账本行由 UK 定唯一胜者（**败者从未触碰 Redis**）；胜者提交后做 **PG COUNT 额度判定（权威）** + Redis 计数（**缓存，非权威**）；Redis 失败 → fail-closed + 对账重建；矩阵新增 **C13** | UK 只能阻止重复账本行，不能撤销已发生的 Redis 加一 |
| **P1-1 T3 漏列账本** | **采纳** | T3 仅列 7 表 → **9 表**（补 `llm_reservations` + `llm_reservation_tombstones`），验收清单显式覆盖两表 UK/触发器/归档 DELETE 条件；DoD `33+8` → `33+9` | 权威账本必须进入迁移范围 |
| **P1-2 Chat 两个 logical ID 字段** | **采纳（保留单一权威字段）** | `logical_request_id` 与 `llm_logical_request_id` 并存 → **移除 `llm_logical_request_id`**，唯一权威为 `chat_messages.logical_request_id`（与账本/墓碑 UK 对应） | 避免 Chat 幂等与 LLM 账本使用不同 ID |
| **P1-3 历史引用残留** | **采纳** | ops 三文档上游 v1.8、计划 M0 行「总数 40」→ 统一 **v1.10** 与 **46**（历史演进链显式标注为历史记录） | 冻结包跨文档一致 |

**范围影响：** 新增第 9 张表 `llm_reservation_tombstones`（33+8 → **33+9**）；矩阵 44 → **46**（新增 C13/C14）。

## 评审采纳记录（第十一轮，2026-12-04 → v1.11）

| 评审项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| **P1-1 额度对账权威口径不统一** | **采纳** | 三种表述并存（字典/契约含 reserved；队列 cron 不含 reserved；计划与保留章节仍以 usage 表为权威）→ **冻结三口径**：`OCCUPIED`（额度判定 + **Redis 缓存重建**，含 reserved 防超卖）/ `CONSUMED`（报表与成本，不用于额度判定）/ `REFUNDABLE`（`reserved AND attempt_count=0`，退款唯一判据）；**所有恢复与对账以 `llm_reservations`（+墓碑）为权威，`llm_usage_events` 不参与额度恢复或退款判定**；同步 LLM 契约 §2.1、字典 §10、队列 cron、保留 §5、计划原则 9、Spec 规则 9 | reserved 在退款前是有效预留，口径必须唯一 |
| **P1-2 46 场景未传播到运维文档** | **采纳** | 出站文档「37→44」、队列验收 C1–C10、README 索引「7 表」、保留 §5 以 usage 表恢复 → 统一 **47 场景**（A7/B5/C15/D7/E5/F8）、队列验收 **C1–C15**（含 C11–C14）、README **9 表**、保留 §5 改账本权威 | 运维文档是实现期验收依据，必须覆盖新故障场景 |
| **新增边界测试（异 ID 争抢额度）** | **采纳** | 仅有 C13（同 ID 竞争）→ 新增 **C15**：多个不同 logical ID 并发争抢最后一个名额，**成功预留数 ≤ 上限**，超限者账本置 `failed`（未发出）、不占额、不发请求 | 同 ID 竞态测试不能替代额度边界测试 |

**范围影响：** 矩阵 46 → **47**（新增 C15）；无新增表、无架构变更。

## 评审采纳记录（第十二轮 · 收尾核验，2026-12-04 → v1.12）

| 评审项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| **1 额度判定流程旧表述** | **采纳** | 契约 §2.1 步骤 2c「COUNT 当日**已消耗**账本行」→ **`COUNT(OCCUPIED)`**（含 reserved） | 避免被误读为只统计 CONSUMED 而导致超卖 |
| **2 Redis 重建/退款混写 + 站点删除旧权威** | **采纳** | 字典 §10「reserved 且未发出 → 退款/不计入消耗」→ **三阶段顺序**：①重建按 `OCCUPIED`（含 reserved）②超时 `REFUNDABLE` 执行一次退款（置 failed、回原桶）③**再次对账**后才移出 OCCUPIED；保留文档站点删除「对账以 usage 行为准」→ **账本权威**（usage 表不参与额度/退款判定） | 缓存重建与退款是两个独立操作；权威必须唯一 |
| **3 旧引用清理** | **采纳** | 清单检查项 5（37）、25（7 表）、35（v1.10/46）与 ops 三文档头部 v1.10 → 统一 **47 场景 / 9 表 / v1.12**（历史演进链仅保留在各轮采纳记录中） | 冻结文档不得把历史数字标为「已统一」 |
| **4 C15 测试条件** | **采纳** | 仅文字预期 → **真实 PostgreSQL 并发事务**（禁 mock/顺序模拟）+ 覆盖提交与判定交错；冻结预期：成功预留数 ≤ 上限、超限行 `failed` 且 `attempt_count=0`、无 Provider 物理请求、Redis 计数 = `COUNT(OCCUPIED)`、无「账本无记录但已发出」与「败者已加计数」 | 真正验证 PG 优先协议而非文字描述 |

**范围影响：** 无新增表、无新增场景（仍 47）；本轮为跨文档一致性收尾，未扩展设计范围。

## 评审采纳记录（第十三轮，2026-12-04 → v1.13）

| 评审项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| **P0-1 额度准入 off-by-one + 缺串行化** | **采纳** | 「`COUNT(OCCUPIED) >= limit` → 拒绝」与「reserved 已计入 OCCUPIED」矛盾（上限 50、已有 49 时新请求被误拒，实际只能占 49）；且不同 ID 并发仅靠各自 COUNT 无法证明准入 → **T2 额度判定在额度桶 `pg_advisory_xact_lock(hashtextextended(site_id|purpose|quota_bucket))` 内执行**（哈希冲突仅导致额外串行化，不影响正确性）；**允许条件 `COUNT(OCCUPIED) <= limit`**（含自身 reserved 行）；**锁外**执行 Redis 缓存更新；Redis 失败仍 fail-closed 并由账本重建 | 准入协议必须可证明「不超卖且不少放行」 |
| **P0-2 未加一却减一** | **采纳** | 额度判定拒绝（从未加一）却可能走退款路径执行 Redis 减一 → **账本新增 `cache_state`（not_applied/applied/unknown）**：拒绝 → `not_applied` **不减一**；加一成功后未发出请求退款 → `applied` **原桶减一**；加一失败/结果不确定 → `unknown` **不得盲目减一**，由对账按账本**重建**（权威覆盖）；REFUNDABLE 语义与审计 payload 同步 | Redis 计数低于真实占用会破坏快速拒绝与对账 |
| **P1-1 清单历史数字残留** | **采纳** | 检查项 21 保留「32→37→40→44→46→47」并标「已统一」→ 改为**当前值核对**（48），历史演进数字仅保留在各轮采纳记录；检查项 5 同步去历史 | 冻结清单不得把历史数字当作当前一致性结果 |
| **C15 断言补强** | **采纳** | 仅验证「不超卖」→ 增加「不少放行」边界（49+1 必须成功、49+2 并发最多 1 成功、50 必须拒绝）、超限行 `cache_state='not_applied'`、**被拒绝请求不得 Redis 减一**；**新增 C16**（Redis 加一结果不确定 → 不盲目减一、对账重建） | 同时验证不超卖与不少放行 |

**范围影响：** 矩阵 47 → **48**（新增 C16）；账本新增 `cache_state` 列（表数仍 9）；无架构变更。

## 评审采纳记录（第十四轮，2026-12-04 → v1.14）

| 评审项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| **P0-1 阈值旧表述残留** | **采纳** | 契约 §2.1 OCCUPIED 行用途仍写「PG COUNT 是否 **≥ 上限**」，与第 38 行「允许条件 `<= limit`」冲突（计数含自身 `reserved` 行，`= limit` 必须放行）→ 同步为**锁内 PG `COUNT(OCCUPIED)`：允许条件 `<= limit`，仅 `> limit` 才拒绝；禁止写成 `>= limit`** | 冻结包内不得存在两套阈值表述 |
| **P0-2 Redis 拒绝权限未封闭** | **采纳** | 「Redis 为**快速拒绝缓存**、允许短暂偏差、PG COUNT 为权威」并存但未回答「Redis 偏高而 PG 仍有额度时能否直接拒绝」→ 改为**非权威加速/提示缓存**，冻结四条：**偏高不得拒绝**（必须回源 PG 在额度桶锁内复核，`<= limit` 则必须放行）、**偏低不得放行**、**唯一拒绝依据 = PG 锁内 `COUNT(OCCUPIED) > limit`**、偏差只由对账重建；显式声明 Redis 不可用/加一不确定的 fail-closed 属基础设施降级而非缓存值判定；字典 §10 同句同步 | 缓存偏差不得造成错误拒绝 |
| **C15 断言改为「恰好一个成功」** | **采纳** | 49+2 并发「最多 1 个成功」→ **恰好 1 个成功、另 1 个被拒绝**（前提：两请求均有效、无基础设施故障），并禁止「两个都成功」（超卖）与「两个都被拒绝」（浪费可用额度）；冻结预期补成功数 `== 1`、被拒方 `cache_state='not_applied'` 且不减一、以及「Redis 偏高但 PG 仍有额度时不得拒绝」 | 同时验证不超卖与不浪费可用额度 |
| **清单检查项 35 旧值残留** | **采纳** | 检查项 35 仍写「ops 上游 = v1.12；矩阵计数 = 47」→ 改为**当前值核对**（v1.14 / 48 / 9 表）；新增检查项 41（Redis 非权威 + 阈值表述统一） | 冻结清单不得把历史数字标为「已统一」 |

**范围影响：** 无新增表、无新增场景（仍 48）；本轮仅封闭阈值表述与缓存拒绝权限，未扩展设计范围。**M0 仍不批准冻结：不启动 T1、不创建二期迁移、不开始业务实现。**

## 评审采纳记录（第十五轮，2026-12-04 → v1.15）

| 评审项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| **P1-1 T2 未明确事务隔离级别** | **采纳** | T2 只写 `BEGIN → advisory lock → COUNT → COMMIT`，未冻结隔离级别 → **T2 必须 `BEGIN ISOLATION LEVEL READ COMMITTED`（显式声明，禁 `REPEATABLE READ` / `SERIALIZABLE`）**，且**加锁与 `COUNT(OCCUPIED)` 必须是两条顺序执行的独立命令**（禁合并为单条语句/函数）；矩阵 C15 增加 `SHOW transaction_isolation` = `read committed` 与生产配置一致、加锁/COUNT 分离的断言 | RR 复用事务快照会把「已被拒绝并提交的 `reserved` 行」仍计入 OCCUPIED，使 49+2 出现「两个都被拒绝」；语句级快照在语句开始时取得，锁等待期间不刷新 |
| **P1-2 Redis 额度键名不统一** | **采纳** | 契约/字典的 INCRBY 写 `quota:{site_id}:{purpose}:{quota_bucket}`，权威说明与 §3 键名写 `llm_quota:{site_id}:{purpose}:{yyyyMMdd}` → **统一唯一模板 `llm_quota:{site_id}:{purpose}:{quota_bucket}`**；`quota_bucket` 固定 8 位 `yyyyMMdd` = 预留时刻 Asia/Shanghai 自然日；**实现只允许一个 Key 构造函数**（预留加一/退款减一/对账重建/运维清理全部调用），**禁止在读写侧用当前日期重算 Key**；契约 §2.1/§3、字典 §10、队列 cron、保留 §4/§5、矩阵 C8/C15、计划 T1、Spec 规则 9 同步 | 键名不一致会让对账修复一个 Key 而流量读写另一个 Key |
| **P1-3 `cache_state` 未覆盖「加一成功但 `applied` 未落账」崩溃窗口** | **采纳** | `not_applied → INCRBY 成功 → applied` 存在「Redis 已加一但账本仍 `not_applied`」窗口（退款据此不减一，缓存偏高）→ **写前未知**：加一前先 `UPDATE cache_state='unknown'` 并提交 → `INCRBY` → 成功置 `applied`；失败/超时保持 `unknown` + fail-closed；**进程中断保持 `unknown`，由超时清扫置 `failed`**；`not_applied` 语义收窄为「从未尝试加一」；`unknown` 永不盲目减一、靠对账重建；矩阵 C16 扩展覆盖该崩溃窗口并断言「不得出现已加一却 `not_applied`」 | 账本字段必须能反映 Redis 实际结果；不推翻本轮 PG 权威准入（Redis 偏高不得拒绝） |

**范围影响：** 无新增表、无新增场景（仍 48，C16 扩展而非新增）；新增一致性检查项 42/43/44；未扩展设计范围。**M0 仍不批准冻结：不启动 T1、不创建二期迁移、不开始业务实现。**

## 评审采纳记录（第五轮，2026-12-04 → v1.5）

| 评审项 | 判断 | 修改前 → 修改后 | 修改原因 |
| --- | --- | --- | --- |
| P0-1 复合 FK `ON DELETE SET NULL` 会触碰 site_id NOT NULL | **采纳（真实迁移风险）** | `ON DELETE SET NULL` → `ON DELETE SET NULL (superseded_by_run_id)` 列列表语法（PostgreSQL 15+） | 删除 run 时仅清本列，不违反 site_id NOT NULL |
| P0-2 规则配置发布机制自相矛盾 | **采纳** | 仅 draft/published + INSERT-only → 引入 `superseded` 状态：publish 事务内旧 published→superseded、新版本 draft→published；触发器放行两种迁移 | 「旧版不可改 + 新版必须 published + 仅一个 published」三个条件同时成立 |
| P1 限额预留残留 Token 口径 | **采纳** | INCRBY 预留 token 折算+结算回冲 → INCRBY 计数 1 次/调用；重试不重复占用；unknown 消耗、未发请求释放；Token/成本仅记录对账；矩阵 C5 改为计数对账场景 | 与「仅调用次数限额」决策一致 |
| P1 交叉引用残留 | **采纳** | README/Spec 的 v1.3 → v1.5；计划 3 处 `2026-12-xx` → `2026-12-04`；T1 的 `request_id` → 双 ID | 交叉引用完全一致 |

## 与一期遗留项的关系

一期遗留（Crawl 非 fake-IP 网络重跑、bebcare 重新 OAuth）**不阻塞二期设计与规则开发**；但影响**真实站点验收**安排：R1 需有效 crawl 数据；GA4 相关 Chat/诊断需有效绑定与新鲜数据。验收按「规则逻辑夹具通过」与「真实站点数据验收通过」两阶段分别记录。
