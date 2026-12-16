# QUEUE_CONTRACTS_PHASE3（编制稿 · PRE-REVIEW · r7）

**状态：** **M0 FROZEN**  
**对齐：** D30/D34；两 Job 表均有 `max_attempts NOT NULL DEFAULT 3`。

## 队列

| 队列 | 表 | 用途 | 并发 | payload | 入队 |
| --- | --- | --- | --- | --- | --- |
| `backlink_import` | `backlink_import_jobs` | CSV→publish/fail | 全局≤2；每站 1 | `{job_id,site_id}` | status=`queued` |
| `geo_parse` | `geo_parse_jobs` | close 后解析 | 每站 1 | `{parse_job_id,run_id,site_id}` | close 事务内 `queued` |

**禁止**对 `geo_runs` 领取。

## 合法状态与失败机（冻结 · 无二选一）

| 实体 | 路径 |
| --- | --- |
| backlink_import_jobs | `queued`→`running`→（成功→发布路径）/ 失败处理见下；`published`/`rolled_back`/`failed` **不可领取** |
| geo_parse_jobs | `queued`→`running`→`succeeded`；失败见下 |
| geo_runs | `open`\|`closed`\|`failed` — 不进队列 |

**失败后（两表统一）：**

```
IF attempt_count < max_attempts:
    status = 'queued'
    next_attempt_at = now() + 30s * 2^(attempt_count)   -- 已含本次失败前递增后的 count
ELSE:
    status = 'failed'   -- 终态；仅显式运维 requeue 可恢复
```

禁止在失败路径上使用未定义的模糊分支；仅允许上表 if/else。

## 领取 SQL

```sql
UPDATE <backlink_import_jobs|geo_parse_jobs>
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

完成/心跳：`lease_token` 匹配。死信指标：`phase3_job_dead_total`。

## 删站 / GEO suggestion

删站：见 retention **ERRATA-1**（`409 site_busy`，无 `sites.lifecycle`）。  
GEO suggestion：仅 `geo_tasks_enabled` 后入二期 suggestion 队列。
