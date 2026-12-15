# Task 14 Report — Manager 编排器（与诊断解耦）

**日期：** 2026-12-12 · **分支：** SEO_Growth · **计划依据：** 主计划 L297–L303；AGENT_TASK_CONTRACT §7/§7.1

## 交付

1. [agent_orchestrator.py](../../apps/api/app/services/agent_orchestrator.py) 新增：
   - `run_manager_orchestration(db, run_id=…)`：run `complete` 后编排——open findings 按因果链层 asc / severity 降序排序 → `dedup_by_identity`（finding_identity 跨规则合并，纯函数可单测）→ 服务端模板草稿（evidence 自动填充 + `suggestion_template` + `limitations` + `user_experience_field` 留空，**零 LLM、零编造**）→ 全部 `proposed`
   - 幂等账：同 `run_id` 批次以审计 `agent.orchestration_batch`（含 batch_fingerprint）为权威账，重入返回 `already_batched`
   - §7.1 优先级：人工入口已生成（pending/running/succeeded）的 finding 跳过，不覆盖不重复；已 approved/completed/dismissed/blocked 的任务绝不重置
   - 失败独立重试：异常 → rollback → 审计 `agent.orchestration_failed` → 返回 failed；不触碰 run 终态；重入幂等
2. 独立异步触发接线：
   - [enqueue.py](../../apps/api/app/workers/enqueue.py)：`enqueue_manager_job`（job_id `manager:{run_id}` 幂等）
   - [tasks_suggestion.py](../../apps/api/app/workers/tasks_suggestion.py)：`manager_orchestration_job` ARQ 入口
   - [tasks_diagnosis.py](../../apps/api/app/workers/tasks_diagnosis.py)：`diagnosis_job` 完成后 best-effort 唤醒；入队失败仅审计，**不影响诊断终态**
   - [settings.py](../../apps/api/app/workers/settings.py)：worker functions 注册

## 测试（[tests/test_orchestrator.py](../../apps/api/tests/test_orchestrator.py)，9 passed）

- 混合 findings 夹具：blocked/insufficient_data 不产建议；因果链有序（审计 `ordered_layers=[1,2,3,3]`、层内 high 优先）；真实规则的 action_steps 来自 `suggestion_template`、risk_notes 来自 `limitations`、证据服务端填充
- 全部 proposed（禁止跳过审批直达 approved）；人工入口 finding 跳过且 pending 任务未被重置
- 幂等：二次调用 `already_batched`、无重复任务、批次审计仅一条
- 失败重试：monkeypatch 崩溃 → failed + 审计 + run 仍 complete + 无半批任务；解除后重试成功，失败审计保留
- run 非 complete → skipped；run 不存在 → missing_run
- `dedup_by_identity` 纯函数单测（同 identity 跨规则合并保优先级）

## 设计说明

- 编排草稿不走 LLM：诊断已完成（冻结证据在手），草稿由服务端模板生成（§7「产出优先级任务清单草稿」），LLM 深度生成留给人工单条入口（purpose=suggestion），与「AI 是研究/执行工具，不是第一手经验替代者」一致。
- 幂等账选审计而非新表：contract 未要求新表（计划 Files 仅 orchestrator + tests），audit_events append-only 即权威账。

## 验收对照

- [x] 混合 findings 夹具 → 清单因果链有序、无重复；编排失败重试幂等
- [x] 编排触发/失败/重试均有审计事件
