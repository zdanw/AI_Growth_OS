# QUEUE_CONTRACTS_PHASE3（编制稿 · PRE-REVIEW · r6）

**状态：** PRE-REVIEW DRAFT — append-only 相对二期。  
**对齐：** D30 `geo_parse_jobs` 与 Run 状态分离。

## 队列

| 队列 | 表 | 用途 | 并发 | payload | 入队 |
| --- | --- | --- | --- | --- | --- |
| `backlink_import` | `backlink_import_jobs` | CSV→publish/fail | 全局≤2；每站 1 | `{job_id,site_id}` | job.status=`queued` |
| `geo_parse` | **`geo_parse_jobs`** | close 后 citation/metrics | 每站 1 | `{parse_job_id,run_id,site_id}` | close 事务内插 `queued` |

**禁止**对 `geo_runs` 使用 queued/running 或领取协议。

## 合法状态

| 实体 | 状态 |
| --- | --- |
| backlink_import_jobs（队列段） | `queued`→`running`→（成功路径进发布）/`failed`；published/rolled_back **不可领取** |
| geo_parse_jobs | `queued`→`running`→`succeeded`\|`failed`；失败退避可回 `queued` |
| geo_runs | `open`\|`closed`\|`failed` — **不进本队列领取** |

## 领取（fencing · WHERE 必须含 status）

可领取谓词（全部）：

1. **`status IN ('queued','running')`**（终态不可领；running 仅租约过期可夺）  
2. `next_attempt_at IS NULL OR next_attempt_at <= now()`  
3. `lease_until IS NULL OR lease_until < now()`  
4. `attempt_count < max_attempts`

```sql
UPDATE geo_parse_jobs   -- 或 backlink_import_jobs
SET lease_owner = :worker,
    lease_token = :new_token,
    lease_until = now() + interval '5 minutes',
    status = 'running',
    attempt_count = attempt_count + 1
WHERE id = :id
  AND site_id = :site_id
  AND status IN ('queued', 'running')
  AND (lease_until IS NULL OR lease_until < now())
  AND (next_attempt_at IS NULL OR next_attempt_at <= now())
  AND attempt_count < max_attempts
RETURNING *;
```

完成 / 心跳：`WHERE id=? AND lease_token=:token`。  
退避：失败 → `status='queued'`（或保持 failed 直至运维），`next_attempt_at = now() + 30s * 2^attempt`。  
死信：attempt≥max → `failed`；`phase3_job_dead_total`。

## 删站

见 retention：站点锁下禁入队；worker 见 missing/deleting → ack + audit。

## GEO suggestion

仅 `geo_tasks_enabled` 后入二期 suggestion 队列。
