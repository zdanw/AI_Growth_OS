# 手工 AI 验收清单（二期 P0）

真实站点走通「诊断 → 建议 → 审批 → 人工完成确认」闭环的人工核对表。无可用 LLM Key 或真实站点数据时，请改用正式延期单：`docs/qa/manual-deferral-template.md`（勿伪造签字）。

对照规格与冻结契约：

- 计划：`docs/superpowers/plans/2026-12-04-phase2-ai-growth-engine.md`
- `docs/superpowers/design-freeze/AGENT_TASK_CONTRACT.md`（状态机 / completed 语义 / 编排 §7）
- `docs/superpowers/design-freeze/CHAT_CONTEXT_CONTRACT.md`（claims / SSE / 反编造）
- `docs/superpowers/design-freeze/OPENAPI_PHASE2.md`（端点与限流）
- `docs/superpowers/design-freeze/AI_DIAGNOSIS_RULES.md`（规则规格 / limitations 措辞）

**进度备注：** 待真实站点验收时填写。禁止伪造签字。

## 环境前置

- [ ] API + Web + PostgreSQL + Redis + ARQ Worker 均可启动
- [ ] `DEEPSEEK_API_KEY` 已配置（仅 Chat 与建议生成使用；诊断引擎不调用 LLM）
- [ ] 夹具站点已创建（见文末「验收夹具」节），或真实站点（bebcare 或等价）已完成 Google 绑定与至少一次 GSC/GA4 同步
- [ ] Business Profile 已发布规则配置版本（诊断触发要求 published config）

## A. 诊断（Diagnosis 页）

- [ ] 触发诊断：按钮入队 → run `queued → running → complete`；重复触发返回 **409 `diagnosis_running`**
- [ ] 报告按因果链层 1→6 分组排序；层 6 显示 `not_implemented` 占位（**不得**显示为「没有问题」）
- [ ] 数据门禁分支：LPV stale 站点触发诊断 → 依赖 LPV 的规则 findings 标 `blocked(lpv_stale)`，其余规则照常，run 仍可 `complete`（无整 run 409）
- [ ] 无数据站点：GSC/GA4/crawl 无数据的规则输出 `insufficient_data`，措辞为「可能存在的问题 / 风险信号」
- [ ] 证据展开：点击展开冻结快照证据；**历史 run 打开时数值与该 run 冻结快照一致**（重新同步数据后重开历史报告不变化）
- [ ] finding acknowledge / dismiss 可操作且状态持久；run 未终态时操作返回 409

## B. 建议生成与审批链（Agent 任务清单）

- [ ] 对单条 open finding 生成建议：任务出现且 `generation_status` 走 `pending → running → succeeded`，任务 `proposed`
- [ ] brief 内容：证据字段为服务端自动填充（与冻结证据一致）；**user_experience_field 留空给用户**
- [ ] 同 finding 同类型已有有效任务时再生成 → **409 `suggestion_conflict`**
- [ ] 审批迁移：`proposed → approved → complete（人工完成确认）`；`block` 必填原因；`dismiss` 必填原因；`reopen` 仅 dismissed 可达；非法迁移 422
- [ ] `completed` 仅能由人工确认触达；UI 文案为「确认已人工完成」；**全程 AI 零站点写入**（审批/完成后站点业务数据无任何变化）
- [ ] 生成失败路径（可临时断网/撤销 Key 验证）：`generation_status=failed` + 失败提示，任务不进入任何终态；重试后成功
- [ ] 批量审批：多条 proposed 一起批准，逐条状态更新且审计逐条留痕（audit_events 每任务一条）

## C. Manager 编排（与诊断解耦）

- [ ] run complete 后任务清单自动出现（编排草稿，全部 proposed，按因果链层有序）
- [ ] 已由人工入口生成建议的 finding 被编排跳过（不覆盖、不重复）
- [ ] 编排幂等：重复触发/worker 重启后同 run 不重复产出清单（审计 `agent.orchestration_batch` 每 run 一条）
- [ ] 编排失败不影响诊断终态：run 仍 complete；审计有 `agent.orchestration_failed`；重试后恢复

## D. Chat（AI 助手页）

- [ ] 新建会话 → 提问 → SSE 流式渲染（`message_start → delta* → claims → done`，心跳不中断）
- [ ] 断言徽标：`verified` 显示绿色「已校验（N 条数据断言）」；断言被服务端证据复算通过
- [ ] 反编造：诱导编造数值（如问「点击数是 9999 吗」）→ 数值断言被标 `unverified`，页面出现**显著警告**「包含未经证据校验的数据断言」
- [ ] 数据不足：问站点没有的数据 → 回答明示数据不足，不编造
- [ ] LPV freshness：head stale 站点问 LPV 相关问题 → **409 `head_stale`**；非 LPV 问题不受影响
- [ ] 限额：耗尽当日 chat 额度 → 429 `llm_quota_exceeded`，UI 显示「今日 AI 用量已达上限」；`reset_at` 为 Asia/Shanghai 次日 0 点
- [ ] 降级：停用 DeepSeek（错误 Key）→ SSE `error` 事件，UI 显示「AI 服务暂时不可用」；**诊断功能不受影响**

## E. 成本治理与安全

- [ ] `llm_usage_events` 每次实际调用一行（purpose=chat/suggestion；诊断 run 零 LLM 调用）
- [ ] `llm_reservations` 与 usage 对账一致；一次 logical_request 只占一次额度（物理重试不重复扣）
- [ ] 限额超限（PG 账本）→ 429；Redis 停止时：LLM 调用不被误拒（fail-open），API 层限流退化不阻断业务
- [ ] 站点切换隔离：两站点交替提问/看诊断，缓存与回答不串站（缓存 key 均含 siteId）
- [ ] 审计可追溯：`audit_events` 含建议请求/生成/失败/审批/拒绝/完成/reopen/编排触发/批次全链

## 验收夹具（无真实数据时的最小闭环）

| 项 | 内容 |
| --- | --- |
| 夹具站点 | 临时站点 `qa-ai-<日期>.example`（时区 UTC，币种 USD） |
| 预置数据 | Business Profile 最小配置 + 一条 money page + published 规则配置（默认阈值） |
| 预置 findings | 通过一次无数据 run 产出 `insufficient_data`/`blocked` findings（验证门禁文案），或使用测试库夹具（`tests/test_orchestrator.py`）验证编排顺序与去重 |
| 预期报告 | 层 1–5 无风险信号时显示「本层没有风险信号（不代表没有问题）」；层 6 固定 `not_implemented` 占位 |
| 预期闭环 | 手动对任一 finding 生成建议 → 审批 → 人工完成确认，审计链完整 |

> 注：夹具验证覆盖 UI 与编排语义；真实数据验收（B/C/D/E 全部）仍需在 bebcare 或等价真实站点执行一次，二者分开计，不可互相替代。
