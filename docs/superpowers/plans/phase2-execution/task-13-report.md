# Task 13 Report — Agent 任务模型 API 收口

**日期：** 2026-12-12 · **分支：** SEO_Growth · **计划依据：** 主计划 L287–L293；OPENAPI_PHASE2 §2/§7；AGENT_TASK_CONTRACT §2/§5

## 交付

1. `GET /api/v1/sites/{site_id}/agent/tasks`（[routes_agent.py](../../apps/api/app/api/routes_agent.py)）
   - 过滤：`status` / `task_type` / `causal_layer`（经来源 finding join）；非法值 422
   - 分页：cursor 语义沿一期（created_at desc, id desc, limit≤200）；响应体含 `site_id`
   - `AgentTaskOut` 对照冻结 OpenAPI（finding 摘要 + audit 五字段 + generation_error 供 UI）
2. `GET /agent/tasks/{task_id}`：详情含来源 finding 与**冻结证据展开**（title/detail/evidence/status）；跨站 → 与不存在同样 404
3. 跨站归属双重校验：数据层复合 FK `(site_id, finding_id)` 已由 T3 迁移保证；API 层 `_get_task_or_404` 校验 `task.site_id == site_id`
4. 去重约束（部分唯一索引 `uq_agent_tasks_active_finding_type`）为 T3 交付；本任务补测试证明

## 测试（[tests/test_agent_api.py](../../apps/api/tests/test_agent_api.py)，11 passed）

- 同 finding 同类型第二条 active → IntegrityError；active → dismissed 后允许再次生成
- 跨站 AgentTask（finding 属他站）→ 复合 FK IntegrityError；API 层跨站 GET → 404
- 列表过滤（status/task_type/causal_layer）、排序 created_at desc、AgentTaskOut 形状对照、非法过滤 422
- 详情含 finding + 证据展开
- cursor 分页两页合并不重不漏；非法 cursor 422
- API 文案无自主执行暗示（OpenAPI path 描述检索）

## 修复的存量 bug（T9 遗留）

`(created_at, id) < (cursor.created_at, id)` Python tuple 语法在 SQLAlchemy 只编译出首列比较——同 `created_at`（PG `now()` 事务常量）行会被清空。已改用 `tuple_()` 并补 chat 会话列表同时间戳分页回归测试（[test_chat_api.py](../../apps/api/tests/test_chat_api.py) `test_session_list_cursor_paging_with_identical_created_at`）。

## 验收对照

- [x] 去重约束与跨站 401/404 测试；分页排序对照 OpenAPI
- [x] 产品文案与 API 描述均为「建议与审批编排」，无自主执行暗示
