# Task 15 Report — DiagnosisPage（诊断报告视图）

**日期：** 2026-12-12 · **分支：** SEO_Growth · **计划依据：** 主计划 L305–L311；OPENAPI_PHASE2 §1/§7；一期 409 语义复用

## 前置：补齐 OPENAPI §1 缺口

计划任务列表未显式包含诊断 run 触发/列表/详情端点，但冻结 OpenAPI §1 已定义且前端页面必需。本任务一并交付（[routes_diagnosis.py](../../apps/api/app/api/routes_diagnosis.py)）：

- `POST /diagnosis/runs`：要求站点有 published 规则配置（无则 422）；非终态 run 存在 → **409 `diagnosis_running`**；限流 10 次/小时/站点；入队失败 → run `failed(enqueue_failed)` + 503 `llm_unavailable`（A5 语义）
- `GET /diagnosis/runs`：created_at desc + cursor 分页；`finding_counts` 按状态聚合
- `GET /diagnosis/runs/{id}`：findings 按因果链排序 + `evidence_readonly`（fingerprint/versions，**不回原始 snapshot_json**）；跨站 404
- `POST /diagnosis/findings/{id}/acknowledge|dismiss`：run 非终态 409；dismissed 不可再 acknowledge；审计留痕
- 测试：[tests/test_diagnosis_api.py](../../apps/api/tests/test_diagnosis_api.py)（9 passed）

## 前端交付

1. [DiagnosisPage.tsx](../../apps/web/src/pages/DiagnosisPage.tsx)
   - run 列表 + 报告视图；**因果链层 1→6 分组**；层 6 固定显示「外链诊断暂未实现（not_implemented 占位，非『没有问题』）」
   - severity 色阶（high/medium/low 徽标 + finding 左边框）；`blocked(blocked_reason)` / `insufficient_data` 徽标
   - 证据展开：只读展示冻结快照 evidence
   - 建议/审批区：单条 finding 生成建议（409 conflict 复用一期错误提示组件 `apiErrorMessage`）+ finding acknowledge/dismiss
   - Agent 任务清单：brief action_steps 渲染、approve/dismiss（必填原因）/complete（人工完成确认）/block/reopen；`generation_error` 显示生成失败
   - 缓存 key 全部含 siteId（`diagnosis-runs:` / `diagnosis-run:` / `agent-tasks:`）
2. 路由 `/diagnosis` + 导航；i18n zh-CN/en 全量 key；errors.json 增 `diagnosis_running` / `suggestion_conflict` / `invalid_state_transition`
3. 样式：[styles.css](../../apps/web/src/styles.css) 增 badge/finding/task/chat 组件
4. 类型：[types.ts](../../apps/web/src/api/types.ts) 增 Diagnosis*/AgentTask* 类型（对照后端 schema）

## 测试（[DiagnosisPage.test.tsx](../../apps/web/src/pages/DiagnosisPage.test.tsx)，6 passed）

- 因果链分组渲染 + blocked/insufficient_data 标注；层 6 not_implemented 占位
- 证据展开
- 409 diagnosis_running / suggestion_conflict 错误提示
- 任务清单 proposed 渲染 + approve 请求断言
- 修复过程发现并修正：POST 请求漏传 `method`（页面 bug）；RTL 自动 cleanup 未启用（globals:false）需显式 cleanup + 清缓存

## 构建验证

`npm run build` 通过（tsc + vite）；全站 vitest 34 passed。
