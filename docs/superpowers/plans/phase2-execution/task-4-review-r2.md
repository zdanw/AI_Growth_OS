# Task 4 Review R2（fix_CHANGES 复审）

**Reviewer role:** Scoped re-review after must-fix  
**Prior:** `task-4-review.md` → REQUEST_CHANGES  
**Fix notes:** `task-4-report.md` § Review fix round  
**Artifacts:** `tasks_diagnosis.py`, `test_diagnosis_job.py`, `settings.py`（cron）, enqueue 未改语义  
**Date:** 2026-12-09

---

## Must-fix verification

| # | Item | Verdict | Evidence |
| --- | --- | --- | --- |
| 1 | Findings fencing 原子 + fenced/missing 不 commit | **PASS** | `persist_findings_fenced`：`begin_nested()` → flush → `SELECT … FOR UPDATE` lease；丢租约 `_FenceLost` → savepoint 回滚。`diagnosis_job` 对 `fenced`/`missing` `db.rollback()`。测：`test_findings_mid_write_lease_steal_rolls_back` |
| 2 | max_attempts 耗尽 → failed + sweeper cron | **PASS** | `sweep_diagnosis_leases`：过期且 `attempt_count >= max_attempts` → `failed(max_attempts_exceeded)` 清 lease；否则 requeue。`diagnosis_lease_sweeper_job` + `settings` `cron(..., second={0})`。测：`test_sweep_exhausted_attempts_marks_failed_not_stuck_running` |
| 3 | `next_attempt_at` 退避写入并被 claim 尊重 | **PASS** | `backoff_seconds = min(300, 2**attempt)`；sweeper / `mark_diagnosis_retryable` 写字段；claim SQL `next_attempt_at IS NULL OR <= :now`。测：`test_sweep_recoverable_writes_next_attempt_at_backoff` |

报告宣称 **11 passed**；本轮以代码+测试对齐为准，未重跑 pytest。

---

## Residual（非阻断）

R1 Minor 仍在：同站「每站 ≤1」无 partial UK；幂等 findings 行数断言可加强；workers ≤2 未在 `WorkerSettings` 固化。可选，不挡 T4 闸。

---

## Overall: **APPROVE**

三项 Important must-fix 均已落地并有对应用例；brief「失败可恢复 / 不永久 running」与队列 sweeper+退避语义闭合。可过 Task 4 闸。
