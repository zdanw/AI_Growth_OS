# QUEUE_CONTRACTS_PHASE3（编制稿 · PRE-REVIEW · r5）

**状态：** PRE-REVIEW DRAFT — append-only 相对二期。

## 队列

| 队列 | 用途 | 并发 | payload | 入队条件 |
| --- | --- | --- | --- | --- |
| `backlink_import` | CSV→publish/fail | 全局≤2；每站 1 | `{job_id,site_id}` | job.status=`queued` |
| `geo_parse` | close 后 citation/metrics | 每站 1 | `{run_id,site_id}` | **仅** `POST …/close` 成功后；run.status=`closed` |

## 领取（fencing）

可领取谓词（全部满足）：

1. `status IN ('queued','running')`（running 仅当租约过期可夺）  
2. `next_attempt_at IS NULL OR next_attempt_at <= now()`  
3. `lease_until IS NULL OR lease_until < now()`  
4. `attempt_count < max_attempts`（默认 3）

原子领取：

```sql
UPDATE <jobs|runs_parse>
SET lease_owner = :worker,
    lease_token = :new_token,          -- uuid；完成/心跳须带回
    lease_until = now() + interval '5 minutes',
    status = 'running',
    attempt_count = attempt_count + 1
WHERE id = :id
  AND site_id = :site_id
  AND (lease_until IS NULL OR lease_until < now())
  AND (next_attempt_at IS NULL OR next_attempt_at <= now())
  AND attempt_count < :max_attempts
RETURNING *;
```

完成 / 心跳：`WHERE id=? AND lease_token=:token`；token 不匹配 → 忽略（旧 worker fencing）。  
退避：失败时 `next_attempt_at = now() + 30s * 2^attempt`；清空或缩短 lease。  
死信：attempt≥max → `failed`；指标 `phase3_job_dead_total`。

## 删站与队列

见 retention：`sites.deleting` 锁下禁入队；worker 见 site missing / deleting → ack 丢弃 + audit。

## GEO suggestion

仅 `geo_tasks_enabled`（迁移 F）后入二期 suggestion 队列。
