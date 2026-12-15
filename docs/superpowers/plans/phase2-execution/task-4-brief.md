### Task 4: 诊断 ARQ 任务（租约 + fencing + 幂等）

**目标：** `run_diagnosis_job`：入队 → **条件 UPDATE 租约领取（lease_owner/lease_token/lease_until）** → 证据装配 → 规则引擎 → findings 落库 → 终态。可靠性冻结：**PostgreSQL 是任务状态权威，ARQ/Redis 只负责唤醒分发**；过期租约可恢复但旧 worker 必须 fencing（lease_token 校验）；重复执行不产生重复 findings；失败可恢复（attempt_count/max_attempts/next_attempt_at 退避），不永久停留 running；整 run 失败时已生成部分 findings 的保留策略按 M0 矩阵执行。  
**不做：** 规则本体（T5–T8 注入）；Manager 编排（诊断完成不依赖编排）。

**Files:** `apps/api/app/workers/tasks_diagnosis.py`, `apps/api/app/workers/enqueue.py` 增量, `apps/api/tests/test_diagnosis_job.py`（对照 `AI_GROWTH_RELIABILITY_MATRIX.md` 场景）

**依赖：** T2+T3（T1 仅建议生成需要，可后接）
- [x] 按可靠性矩阵写失败测试 → 实现 → 绿（双 worker 并发零重领；崩溃租约过期恢复且旧 worker fencing；重复入队幂等）
- [x] 验收：数据门禁不满足的 run 终态 complete 但 findings 为 `blocked/insufficient_data`（非 failed）；head 语义符合分级门禁原则

---

## 矩阵场景（本任务必须覆盖）

| # | 场景 | 预期 |
| --- | --- | --- |
| A1 | 双 worker 同时领取同一 run | 条件 UPDATE：仅一个获得有效 lease |
| A2 | worker 持租约期间崩溃 | 租约过期后可重领；attempt_count+1 ≤ max_attempts |
| A3 | 租约过期后旧 worker 恢复写入 | 旧 lease_token 写入被 fencing 拒绝 |
| A4 | 重复入队 / 同站并发触发 | 未终态 run → 409 `diagnosis_running`；队列领取幂等 |
| A5 | PG 提交成功但 Redis 入队失败 | run failed(`enqueue_failed`)；无永久 queued 僵尸 |

（A6 属 T5 engine；A7 属 T2 evidence — 可引用既有行为，不必在本文件重复实现规则引擎。）

## 队列契约摘要（`docs/ops/QUEUE_CONTRACTS_PHASE2.md`）
- PG 权威；ARQ 仅唤醒
- 全局 diagnosis workers ≤2；每站 ≤1 run
- fencing 校验 lease_token
- 入队失败 → run failed

## 实现提示
- 规则引擎在 T4 用 **可注入 stub/protocol**（例如返回空 findings 或由测试注入 blocked findings）；真正规则在 T5–T8。
- 证据装配调用 T2 `build_evidence_snapshot`；快照 write-once 写入 `diagnosis_runs.evidence_snapshot_json`。
- LPV head stale → 不整 run failed；规则级/来源级 blocked 或 insufficient_data；run 终态 **complete**。
- 复用一期 worker/enqueue 模式（`apps/api/app/workers/`）。

## 纪律
1. TDD 先红后绿
2. **禁止 commit**
3. 不做 T5+ 规则本体 / Manager / Chat
4. 勾选计划 T4 验收项
5. 报告：`docs/superpowers/plans/phase2-execution/task-4-report.md`
