# QUEUE_CONTRACTS_PHASE3（编制稿 · PRE-REVIEW · r4）

**状态：** PRE-REVIEW DRAFT — append-only 相对二期。

## 队列

| 队列 | 用途 | 并发 | payload |
| --- | --- | --- | --- |
| `backlink_import` | CSV→published/failed | 全局≤2；每站 1 | `{job_id, site_id}` |
| `geo_parse` | close 后解析 citation/metrics | 每站 1 | `{run_id, site_id}` |

## 租约 / 重试

- 领取：`UPDATE … SET lease_owner, lease_token, lease_until WHERE lease_until < now() OR null`（同二期 fencing）。  
- max_attempts=3；退避 30s × 2^attempt。  
- 入队失败：job/run → failed + last_error；写 audit。  
- 死信：attempt≥max → failed；告警指标 `phase3_job_dead_total`。

## 删站

- 站点 CASCADE 后，worker 见到 site missing → ack 丢弃任务并 audit。  
- Redis：删除 `bl:imp:{site_id}:*` / `geo:parse:{site_id}:*` 键（若使用）。

## GEO suggestion

仅 `geo_tasks_enabled`（迁移步 F 后）才入二期 suggestion 队列。
