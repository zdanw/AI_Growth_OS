### Task 12 报告：审批工作流（状态机冻结）

**日期：** 2026-12-11　**状态：** DONE（12 passed）

## 交付物

| 文件 | 内容 |
| --- | --- |
| `apps/api/app/services/agent_orchestrator.py`（增量） | `LEGAL_TRANSITIONS` 冻结迁移表 + `transition_task`（条件更新 fencing + 逐条审计）+ `TaskTransitionError` |
| `apps/api/app/api/routes_agent.py` | approve/dismiss/complete/block/reopen 五端点 + batch-approve（逐条迁移逐条审计）+ 审批类限流 60/min |
| `apps/api/tests/test_agent_approval.py` | 12 个测试 |

## 冻结 §4.1 迁移表实现

```
proposed  → approved | dismissed
approved  → completed | blocked | dismissed
blocked   → completed | approved | dismissed
dismissed → proposed        （唯一 reopen 路径，记 reopened_by/at）
completed → 终态（任何迁移 422）
```

- 非法直跳 / unknown action / 生成未完成行（status NULL：pending/running/failed）→ 422 `invalid_state_transition`（分 reason 码：`invalid_state_transition` / `generation_not_succeeded` / `dismissed_reason_required` / `blocked_reason_required` / `task_not_found`）
- `completed` 仅能由人工确认触达（complete 动作），状态机中不存在 LLM 生成失败触达的终态——生成失败路径止步于 generation_status=failed（T11 测试断言）
- dismiss/block 必填 reason（422 缺失）；审计 payload 含 from_status/to_status/reason/task_id
- approve 记 approved_by/at；reopen 记 reopened_by/at
- 批量：单条失败不阻断批次，逐条审计（测试断言 2 条成功 → 恰 2 条 approve 审计）
- 限流：审批类每用户 60 次/分钟（Redis fail-open，OPENAPI §6）

## 红线检索（§1 全局禁令）

`grep` 全后端：`site_config_versions / business_profiles / money_pages / identity_rule_versions / url_relation_versions` 的写入路径全部位于一期代码（routes_business/site_config/url_identity/url_relations/evidence_builder/rules_*）；二期新增模块（routes_chat/routes_agent/routes_diagnosis/agent_orchestrator/chat_context/chat_verify）**仅写** agent_tasks、audit_events、chat_sessions/chat_messages、llm_* 表。**AI 零站点写入成立。**

## 测试证据

```
pytest tests/test_agent_approval.py -q → 12 passed
```
覆盖：全部合法迁移链（含 blocked↔approved、reopen、人工完成终态）、五类非法直跳、终态不可迁、生成行不可迁移、reason 必填、审计字段、批量逐条、API 契约与 422。
