# Task 4 Report: 诊断 ARQ 任务（租约 + fencing + 幂等）

**Status:** DONE  
**Branch:** `SEO_Growth`  
**Commits:** none（按用户政策未 commit）  
**Date:** 2026-12-09  
**TEST_DATABASE_URL:** `postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test`  
**Migration head:** includes `20261209_0007`

## Deliverables

| Path | Role |
| --- | --- |
| `apps/api/app/workers/tasks_diagnosis.py` | `claim_diagnosis_lease` / `run_diagnosis_job` / fencing writes / stub engine |
| `apps/api/app/workers/enqueue.py` | `enqueue_diagnosis_job`（`_job_id=diagnosis:{run_id}`） |
| `apps/api/app/workers/settings.py` | 注册 `diagnosis_job` |
| `apps/api/tests/test_diagnosis_job.py` | A1–A5 + 数据门禁验收（8 cases） |

未实现：T5–T8 规则本体、Manager、Chat、诊断 HTTP 路由。

## API（实现口径）

```python
claim_diagnosis_lease(db, *, run_id, owner, now=None, lease_seconds=60) -> DiagnosisRun | None
# 条件 UPDATE：queued 或过期 running（attempt_count < max_attempts）

run_diagnosis_job(db, *, run_id, owner, lease_token, rule_engine=None, evidence_snapshot=None, ...)
# 证据 write-once → RuleEngine.evaluate → findings（fence）→ complete（fence）

create_diagnosis_run(...)  # 同站未终态 → DiagnosisRunningError(code=diagnosis_running)
create_and_queue_diagnosis_run(..., enqueue=...)  # 入队失败 → failed(enqueue_failed)

class RuleEngine(Protocol):
    def evaluate(*, run, snapshot) -> Sequence[FindingSpec]: ...

class StubRuleEngine:  # 无 R1–R3；读 availability.lpv → blocked(lpv_stale) / insufficient_data
```

## 矩阵覆盖

| # | 场景 | 测试 | 结果 |
| --- | --- | --- | --- |
| A1 | 双 worker 并发领取 | `test_a1_concurrent_claim_only_one_lease` | 仅一 token |
| A2 | 崩溃后过期重领 | `test_a2_expired_lease_reclaim_increments_attempt` | attempt_count 0→1 |
| A3 | 旧 token 写入 | `test_a3_stale_token_write_is_fenced` | findings/finalize → `fenced` |
| A4 | 重复入队 / 领取幂等 | `test_a4_duplicate_*` + `test_a4_claim_is_idempotent_*` | 409 code + 二次 claim None |
| A5 | Redis 入队失败 | `test_a5_enqueue_failure_marks_run_failed` | `failed` / `enqueue_failed` |
| 验收 | 门禁 / LPV stale | `test_acceptance_*` | `complete` + blocked/insufficient_data |

## TDD Evidence

### RED

**Command:**

```text
$env:TEST_DATABASE_URL='postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test'
cd c:\SEO\apps\api
python -m pytest tests/test_diagnosis_job.py -q --tb=line
```

**Output (excerpt):**

```text
8 failed … ModuleNotFoundError: No module named 'app.workers.tasks_diagnosis'
```

完整日志：`docs/superpowers/plans/phase2-execution/task-4-red.txt`

### GREEN

**Command:**（同上 `TEST_DATABASE_URL`）

```text
........                                                                 [100%]
8 passed, 1 warning in 3.87s
```

完整日志：`docs/superpowers/plans/phase2-execution/task-4-green.txt`

## Plan checkboxes

- [x] 矩阵失败测试 → 实现 → 绿（A1–A5）
- [x] 验收：门禁 → complete + blocked/insufficient_data；LPV stale 不整 run failed

（已勾选 `task-4-brief.md` 与 `2026-12-04-phase2-ai-growth-engine.md` Task 4。）

## Notes / Concerns

- 规则引擎为可注入 `StubRuleEngine` / `FindingSpec`；真实 R1–R3 留给 T5–T8。
- 证据装配走 T2 `build_evidence_snapshot`；注入 `evidence_snapshot=` 仅用于门禁单测隔离。
- `POST /diagnosis/runs` HTTP 层未做（T4 范围是 worker/enqueue）；`DiagnosisRunningError` / `create_and_queue_diagnosis_run` 供后续路由复用。

---

## Review fix round (REQUEST_CHANGES → addressed)

**Date:** 2026-12-09  
**Commits:** none

### Fixes

1. **Atomic findings fencing** — `persist_findings_fenced` 使用 `begin_nested()` savepoint；写入后 `SELECT … FOR UPDATE` 校验 `lease_token`；丢租约 → raise → savepoint rollback。`diagnosis_job` 对 `fenced`/`missing` **rollback**（不 commit）。
2. **max_attempts 耗尽** — `sweep_diagnosis_leases`：过期且 `attempt_count >= max_attempts` → `failed(max_attempts_exceeded)` 清 lease；否则 requeue。cron `diagnosis_lease_sweeper_job` 每 60s（`second={0}`）已注册。
3. **next_attempt_at 退避** — `backoff_seconds = min(300, 2**attempt)`（对齐 value worker）；sweeper 恢复与 `mark_diagnosis_retryable` 均写入 `next_attempt_at`；claim 尊重该字段。

### New tests (TDD)

| Test | RED → GREEN |
| --- | --- |
| `test_findings_mid_write_lease_steal_rolls_back` | assert `ok`/`fenced` → savepoint rollback |
| `test_sweep_exhausted_attempts_marks_failed_not_stuck_running` | ImportError → `failed` |
| `test_sweep_recoverable_writes_next_attempt_at_backoff` | ImportError → queued + backoff |

### Verification

```text
$env:TEST_DATABASE_URL='postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test'
python -m pytest tests/test_diagnosis_job.py -q
# 11 passed, 1 warning in 3.41s
```
