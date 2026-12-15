# M1 Acceptance Review (T1–T4)

**Date:** 2026-12-09  
**Scope:** Read-only verification vs plan M1 + Tasks 1–4  
**Branch:** `SEO_Growth` @ `7817875` + **uncommitted** working tree  
**Sources:** plan v1.16, `LEDGER.md`, task-2/3/4 reports + r2 reviews, code/tests under `apps/api`

---

## Verdict

### **Can M1 pass now? `YES_WITH_CONDITIONS`**

Core deliverables for Provider+PG quota, evidence version pins, 8-table empty-DB migration, and diagnosis lease/fencing/recovery/idempotency are present and task-gated APPROVE (T2–T4 r2). M1 cannot be declared unconditional PASS while T1→T3 `llm_usage_events` persistence **integration acceptance** remains unclosed, C14 can still skip on the wrong DB URL, and phase-1 “23 modules” regression is only smoke-evidenced.

---

## 1. Checklist

### M1 milestone criteria (plan)

| Criterion | Status | Notes |
| --- | --- | --- |
| LLM Provider 可用且 PG 限额生效（Redis 可选） | **CONDITIONAL** | Provider + `PostgresReservationLedger` 已实现；C1–C13/C15 覆盖。**C14 在 `TEST_DATABASE_URL=…:5433/…_test` 下已实测 PASS**（本审查回合）；默认 5432 仍可能 skip。PG 用量集成见下。 |
| 诊断任务具备租约/fencing/恢复/幂等 | **PASS** | T4 r2 APPROVE: claim, lease_token fencing, findings mid-write rollback, sweeper + `next_attempt_at` backoff, A1–A5 + gate acceptance tests green (logged). |
| 证据快照含完整版本钉住 | **PASS** | `evidence_builder` writes pin checklist + trimmed `input_manifest` / fingerprints; T2 r2 APPROVE. |
| 迁移可空库升级 | **PASS** | `20261209_0007` + `test_migrations_phase2` empty `alembic upgrade head`, 8 tables, no tombstones; T3 r2 APPROVE. |

### Task 1 acceptance bullets

| Bullet | Status | Notes |
| --- | --- | --- |
| 失败测试 → 实现 → 绿（限额原子性 / unknown 消耗 / 重试不重复占额 / 429 / Redis 宕机仍 PG 准入） | **PASS** | `test_llm_provider.py` covers C1–C13/C15 + boundaries (in-memory ledger/sink). |
| 断网/错 key 失败且无脏用量行；限额次日按时区恢复 | **PASS** | `test_wrong_key_or_network_fail_no_dirty_usage_and_terminal` + bucket/timezone helpers. |
| C14 真实 PG 争抢 | **PASS**（本机 5433） | 本审查实测 `test_c14_pg_advisory_lock_last_slot_race` **1 passed**；CI 需固定 `TEST_DATABASE_URL`/`REQUIRE_POSTGRES`。 |
| `llm_usage_events` 持久化适配器 **集成验收（须在 T3 后）** | **FAIL / OPEN** | See §5. |

### Task 2 acceptance bullets

| Bullet | Status | Notes |
| --- | --- | --- |
| 失败测试 → 绿（缺 GSC 日 / unknown / 缺行≠0 / 同输入同指纹 / 变更指纹变） | **PASS** | T2 green + r2. |
| 快照 JSON 可独立还原规则输入（历史复现依据） | **PASS** | Pins + content under snapshot keys; `content_metrics` honestly unavailable. |

### Task 3 acceptance bullets

| Bullet | Status | Notes |
| --- | --- | --- |
| 空库 `alembic upgrade head`；全表 diff 零缺失；覆盖 `llm_reservations`；无 tombstones | **PASS** | |
| 账本 UK、`redis_synced`、状态机触发器、365d 删除条件 | **PASS** | |
| 一期 23 个测试模块不回归 | **CONDITIONAL** | Report only smoke `test_auth`+`test_sites` (15 passed); full 23-module suite not evidenced. Same URL mismatch risk as C14. |

### Task 4 acceptance bullets

| Bullet | Status | Notes |
| --- | --- | --- |
| 矩阵失败测试 → 绿（双 worker 零重领；崩溃恢复 + fencing；重复入队幂等） | **PASS** | A1–A5 + r2 must-fixes. |
| 门禁不满足 → `complete` + findings `blocked`/`insufficient_data`（非 failed）；head 分级门禁 | **PASS** | Stub engine + acceptance tests. |

---

## 2. Blockers / gaps / parked

### Critical blockers
1. **T1 `llm_usage_events` PG persistence integration acceptance still open** after T3: `PostgresUsageSink` exists and table/trigger are migration-tested via raw SQL, but **no** Provider→`PostgresUsageSink` integration test against migrated schema; Provider still defaults to `InMemoryUsageSink`. Plan dependency explicitly requires this post-T3 acceptance (no separate task).

### Important gaps
1. **C14** may skip on wrong/default `DATABASE_URL`/`TEST_DATABASE_URL` (5432 vs evidenced 5433); skip ≠ matrix pass.
2. **Phase-1 “23 modules no regression”** not fully run/logged under unified `TEST_DATABASE_URL`.
3. **Entire M1 tree uncommitted** (process/risk; not a functional defect).

### Acceptable parked items
1. **`content_metrics` unavailable** (`crawl_urls` has no `content_text`) — honest `availability.content_metrics.reason=crawl_content_not_persisted_phase1`; T2 r2 accepted.
2. T2/T4 residual Minors (brand_terms full inline, per-site partial UK, WorkerSettings concurrency cap) — non-blocking for M1.
3. Redis optional / cache non-authoritative — by design.

---

## 3. Conditions to declare M1 PASS (`YES_WITH_CONDITIONS`)

Must **fix or explicitly acknowledge** before calling M1 passed:

1. **Close or waive-with-signoff** the T1 post-T3 usage persistence integration: at minimum one green test that `complete()` (or equivalent) records via `PostgresUsageSink` into post-`0007` `llm_usage_events` (append-only behavior under Provider path), **or** written stakeholder waiver that defers to a named follow-up before any LLM-writing feature (T9/T11).
2. **C14:** run green with reachable project test DB (`TEST_DATABASE_URL` aligned to T3/T4, e.g. `:5433/..._test`) or CI `REQUIRE_POSTGRES=1`; do not accept skip as M1 evidence.
3. **Acknowledge parked** `content_metrics` phase-1 gap.
4. **Acknowledge** work remains uncommitted until user requests commit (optional but recommended before M2).

Recommended (not hard-blocking if 1–3 done): re-run phase-1 module suite under the same `TEST_DATABASE_URL`.

---

## 4. T1 PG persistence integration after T3

| Item | Status |
| --- | --- |
| Table + append-only trigger (T3) | **Done** |
| `PostgresUsageSink` class | **Done** (thin adapter in `usage_limits.py`) |
| Provider wired + **integration acceptance test** | **Still open** |
| Plan note “集成验收必须在 T3 完成后进行” | **Not closed** |

---

## Artifact map (quick)

| Task | Review gate | Uncommitted |
| --- | --- | --- |
| T1 | No `task-1-review*.md` in ledger folder; LEDGER DONE | yes |
| T2 | APPROVE r2 | yes |
| T3 | APPROVE r2 | yes |
| T4 | APPROVE r2 | yes |
