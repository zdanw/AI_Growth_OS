# 队列与定时任务契约 — 二期增量

**状态：** **已冻结** v0.2（2026-12-09）——无墓碑；C1–C15；Redis 故障不拦 LLM。  
**评审记录：** 2026-12-09 — 用户授权交叉审查通过（接入对齐 + 生产级收敛方案 A）；阻塞项已关闭（egress 矩阵 47、R1 快照字段名、API rate_limit fail-open、路径 `/api/v1`、诊断分级门禁）。  
**上游依据：** 实施计划 v1.16、`DATA_DICTIONARY_PHASE2.md`、`AGENT_TASK_CONTRACT.md`  
**一期关系：** 一期 `docs/ops/QUEUE_CONTRACTS.md` **零修改**。

## 1. 一期既有语义（继承）

- 表队列 + ARQ 唤醒 + cron 兜底；入队失败置 failed 并释放锁；PG 为状态权威。

## 2. 二期队列

| 队列 | 权威状态表 | 触发 | 领取方式 | 并发上限 |
| --- | --- | --- | --- | --- |
| `diagnosis_queue` | `diagnosis_runs` | `POST /diagnosis/runs` | 租约 + 条件 UPDATE | 全局 ≤2；每站 ≤1 |
| `suggestion_generation` | `agent_tasks.generation_status` | 诊断 completed 后异步 | 幂等键 `(site_id, run_id)` | 每站 ≤1 |

规则：入队失败 → run failed；fencing 校验 lease_token；退避重试；诊断与建议解耦；诊断不写一期表。

## 3. 定时任务（cron）

| 任务 | 频率 | 职责 | 失败处置 |
| --- | --- | --- | --- |
| `diagnosis_lease_sweeper` | 60s | 回收过期租约 | 日志+指标 |
| `llm_quota_reconcile` | 每日 00:30 Asia/Shanghai | 以 **`llm_reservations` 为唯一权威**重建 Redis：`COUNT(OCCUPIED)` → `llm_quota:{site_id}:{purpose}:{quota_bucket}`；超时 REFUNDABLE 退款且仅 `redis_synced=true` 时减一；usage 不参与额度 | 告警；**不**因 Redis 故障拒绝 LLM |
| `llm_inflight_gc` | 5min | 清理过期 inflight 缓存键（不退款） | 记指标 |
| `phase2_retention` | 每日 03:00 | 按保留文档清理；账本终态行超 365d **直接删除**（无墓碑） | 单表失败不阻塞 |

## 4. 资源与并发上限

| 项 | 上限 |
| --- | --- |
| 诊断 worker | ≤2 |
| 每站在途诊断 | 1 |
| 建议生成 | 每站 1 |
| LLM 在途 | 每站 ≤2、全局 ≤8 |
| 证据快照 | ≤2MB |

## 5. 观测与告警

| 指标 | 告警条件 |
| --- | --- |
| `diagnosis_run_duration_ms` | p95 > 10 分钟 |
| `diagnosis_run_failed_total` | 单站单日 > 3 |
| `diagnosis_queue_depth` | 持续 >10 且 30 分钟无消费 |
| `diagnosis_lease_recovered_total` | 连续 >5/小时 |
| `suggestion_generation_failed_total` | 单站单日 > 5 |
| `retention_failed` | >0 |

## 6. 验收场景

矩阵 A1–A7 与 C1–C15（含 C14 争抢额度、C15 Redis 同步失败继续调用）。
