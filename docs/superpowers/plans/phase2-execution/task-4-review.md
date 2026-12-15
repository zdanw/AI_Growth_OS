# Task 4 Review: 诊断 ARQ（租约 + fencing + 幂等）

**Reviewer role:** Task-scoped gate (not merge review)  
**Base:** WORKING_TREE vs `HEAD`（uncommitted）  
**Artifacts reviewed:** `task-4-brief.md`, `task-4-report.md`, `AI_GROWTH_RELIABILITY_MATRIX.md` A1–A5, `QUEUE_CONTRACTS_PHASE2.md`, `tasks_diagnosis.py`, `enqueue.py`（diagnosis 增量）, `settings.py`, `test_diagnosis_job.py`  
**Date:** 2026-12-09

---

## 1. Spec compliance: **FAIL**

A1–A5 与门禁验收有对应用例且报告宣称 8 passed；条件 UPDATE 领取、lease_token fencing finalize、入队失败 `enqueue_failed`、stub 门禁 → `complete`+blocked/insufficient_data、无 R1–R3 本体——主体方向正确。  
**FAIL 原因：** brief 硬目标「失败可恢复（含 next_attempt_at 退避）、**不永久停留 running**」与队列契约（退避/死信、`diagnosis_lease_sweeper`）未闭环；findings 写入路径的 fencing 在丢租约后仍可能提交。

### Findings

#### Critical
（无）— 未发现真实 R1–R3 规则、Manager/Chat 越界、或 LPV stale 整 run `failed`。

#### Important

1. **`persist_findings_fenced` 丢租约后仍可能落库 findings**  
   - **Where:** `tasks_diagnosis.py` `persist_findings_fenced`（flush 后若 `_lease_matches` 失败仍 `return "fenced"`）；`diagnosis_job` 对 fenced 结果仍 `db.commit()`  
   - **Spec:** 矩阵 A3 / 队列「fencing 校验 lease_token」；旧 token 写入必须拒绝  
   - **Why:** 插入仅靠会话内读校验，非 `INSERT … WHERE lease_token=`；中途被重领后 flush 已写入的 findings 会随 commit 留下，旧 worker 实际突破 fencing。  
   - **Fix:** findings 写入与 lease 校验同事务且失败即 rollback（或 SQL 条件插入）；`diagnosis_job` 对 `fenced`/`missing` **禁止 commit**（rollback）。补「写入中途被 reclaim」并发测。

2. **`max_attempts` 耗尽后 run 可永久停在 `running`**  
   - **Where:** `claim_diagnosis_lease` 仅 `attempt_count < max_attempts` 拒绝重领；无 failed/dead 终态路径；无 `diagnosis_lease_sweeper`  
   - **Spec:** brief「不永久停留 running」；队列 cron `diagnosis_lease_sweeper`（60s 回收过期租约）+ 退避/死信语义  
   - **Why:** 过期且 attempts 用尽时 claim 永远返回 None，状态仍为 `running`，站点也被 A4 锁死。崩溃后若 ARQ 不再唤醒，即使未用尽 attempts 也无人调用 claim。  
   - **Fix:** sweeper（或等价路径）：过期可恢复则重入队；`attempt_count >= max_attempts` → `failed`（明确 last_error）并清 lease；注册 cron；补耗尽终态测。

3. **`next_attempt_at` 退避只读不写**  
   - **Where:** claim SQL 检查/清空 `next_attempt_at`；失败/崩溃恢复路径从未赋值  
   - **Spec:** brief「attempt_count/max_attempts/next_attempt_at 退避」；队列「退避重试」  
   - **Why:** 相对一期 `tasks_value._mark_failed`/`_backoff_seconds`，诊断侧退避字段形同未实现，与可恢复语义不符。  
   - **Fix:** 可重试失败时设 `next_attempt_at`（指数退避），claim/sweeper 尊重该字段；补测。

#### Minor

1. **同站「每站 ≤1」仅应用层 SELECT**：无部分唯一索引；并发双 `create_diagnosis_run` 可双 queued（A4 弱于真实竞态）。字典未强制 partial UK，但队列「每站 ≤1」在并发下不可靠。  
2. **矩阵「重复执行不产生重复 findings」无显式重跑断言**：依赖 UK + skip；建议 reclaim 后再跑并断言 finding 行数不变。  
3. **全局 diagnosis workers ≤2**：`WorkerSettings` 未设 `max_jobs`/并发上限（可后续运维配置，本任务未证）。

---

## 2. Code quality: **PASS**（附条件）

结构清晰：claim / write-once snapshot / fenced finalize / 可注入 `RuleEngine`+`StubRuleEngine`；`enqueue_diagnosis_job` 用 `_job_id=diagnosis:{run_id}`；settings 已注册 `diagnosis_job`；测试覆盖 A1 真并发与门禁验收。

### Findings

#### Important
（与合规重叠：fenced 仍 commit、无 sweeper/死信——见上。）

#### Minor

1. **`create_and_queue_diagnosis_run` 入队失败后 re-raise**：调用方若 rollback 整段事务会抹掉 `failed(enqueue_failed)`；需 API 层约定「catch 后仍 commit」或文档/辅助函数保证 A5 语义。  
2. **Stub `GATE-LPV`**：T4 stub 可接受；勿升格为字典正式 rule_id（真规则在 T5+）。

### Strengths

- A1 条件 UPDATE + 双会话 barrier 测；A3 finalize/findings 旧 token 拒绝（稳态路径）。  
- A5 `enqueue_failed` + completed_at；A4 `DiagnosisRunningError.code`。  
- LPV stale → stub `blocked`/`lpv_stale`，run `complete`（非整 run failed）。  
- 证据 write-once 与 T2 `build_evidence_snapshot` 衔接；无字典外表/字段发明。  
- RED/GREEN 日志与 8 cases 对齐。

---

## 3. Overall: **REQUEST_CHANGES**

**Reasoning:** A1–A5 表层测试与 stub 门禁达标，但 fencing 在 findings 写入路径不原子、attempts 耗尽/无 sweeper 可导致永久 `running`、退避字段未落地——与 T4 brief 可靠性硬目标及队列契约冲突。修完 Important 并补测后再过闸。

**Suggested next steps (implementer):**
1. 修复 findings fencing（条件写或 fenced→rollback）+ 中途 reclaim 测；`diagnosis_job` 非成功不 commit。  
2. 实现耗尽 → `failed` + `diagnosis_lease_sweeper`（回收/重入队/指标）并注册 cron。  
3. 失败可恢复路径写入 `next_attempt_at` 退避并测。  
4. （可选）同站非终态 partial unique / 并发 create 测；重跑幂等 findings 计数断言。  
5. 重跑 `tests/test_diagnosis_job.py` 后更新 report。
