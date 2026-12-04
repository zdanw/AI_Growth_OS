# 队列与定时任务契约 — 二期增量

**状态：** 草案 v0.1（M0 评审中，**未冻结**）  
**上游依据：** 实施计划 v1.15、`DATA_DICTIONARY_PHASE2.md`（租约字段 + 预留账本/墓碑 + `cache_state`）、`AGENT_TASK_CONTRACT.md`（生成状态）  
**一期关系：** 一期 `docs/ops/QUEUE_CONTRACTS.md` **零修改**；本文件定义二期新增队列与周期任务。

## 1. 一期既有语义（继承）

- 表队列 + ARQ 唤醒 + worker cron 兜底消费（`value_recompute_queue`，cron 每 20 秒）。
- 入队失败 → 任务置 `failed` 并**释放锁**，不遗留悬挂锁。
- PostgreSQL 为状态权威；Redis/ARQ 只负责唤醒与分发。

## 2. 二期队列

| 队列 | 权威状态表 | 触发 | 领取方式 | 并发上限 |
| --- | --- | --- | --- | --- |
| `diagnosis_queue` | `diagnosis_runs` | 手动 `POST /diagnosis/runs` | **租约**（`lease_owner`/`lease_token`/`lease_until`）+ 条件 UPDATE（`WHERE status='queued' AND (lease_until IS NULL OR lease_until < now())`） | 全局 ≤ 2；**每站点 ≤ 1 在途 run**（API 层 409 `diagnosis_running`） |
| `suggestion_generation` | `agent_tasks.generation_status` | 诊断 `completed` 后**异步触发**（独立于诊断成功） | 幂等键 `(site_id, run_id)`；同 run 重复触发不产生重复任务 | 每站点 ≤ 1 |

规则：
1. **入队失败**：run 置 `failed`（`last_error='enqueue_failed'`）并清空租约字段；不阻塞用户重试。
2. **fencing**：worker 每次写入必须校验 `lease_token` 与 `lease_until > now()`；旧 worker 在租约过期后的写入一律被拒绝（矩阵 A2/A3）。
3. **重试**：`attempt_count < max_attempts` → 退避（`next_attempt_at` = now + 30s × 2^attempt，上限 30 分钟）；超出 → `failed` + `last_error` + 审计，**不无限重试**。
4. **死信**：无独立死信队列；`failed` 终态即死信，用户可手动重跑（新建 run）。
5. **诊断与建议解耦**：建议生成失败**不回滚、不影响**诊断结果（原则 10）；诊断完成不依赖编排成功。
6. **只读一期数据**：诊断**不触发** value recompute、不写任何一期表；如需重算由用户触发同步。

## 3. 定时任务（cron）

| 任务 | 频率 | 职责 | 失败处置 |
| --- | --- | --- | --- |
| `diagnosis_lease_sweeper` | 每 60 秒 | 回收过期租约：`status='running' AND lease_until < now()` → 未超 `max_attempts` 回 `queued`（`next_attempt_at`），超出置 `failed` | 记日志 + 指标；不阻塞 worker |
| `llm_quota_reconcile` | 每日 00:30（Asia/Shanghai） | 以 **`llm_reservations`（+墓碑）账本为唯一权威**回正 Redis 计数：**Redis 计数 = `COUNT(OCCUPIED)`（含 reserved，防超卖）**，写入**唯一键模板** `llm_quota:{site_id}:{purpose}:{quota_bucket}`（`quota_bucket` 取账本列值，禁止用当前日期重算）；报表消耗另按 `CONSUMED` 统计；退款仅 `REFUNDABLE`（`reserved` 且 `attempt_count=0`）且**仅 `cache_state='applied'` 时执行原桶减一**（`not_applied`/`unknown` 不减，由重建覆盖；`unknown` 含「加一已成功但 `applied` 未落账」）；按 `site_id+purpose+logical_request_id` 聚合（同 ID 多 attempt 计 1 次）；`llm_usage_events` 仅用于成本，不参与额度恢复 | fail-closed 保持拒绝；告警 |
| `llm_inflight_gc` | 每 5 分钟 | 清理 TTL 过期的 Redis inflight **缓存**键（**不退款**：退款只由账本状态决定；dispatched 永不退款） | 记指标 |
| `phase2_retention` | 每日 03:00 | 按 `retention-and-site-delete-phase2.md` 执行保留清理；**账本归档**：`terminal_at` 超 365 天的账本行 → 同事务写墓碑 + 删除账本行（校验行数一致，失败整批回滚） | 单表失败不阻塞其他表；告警 |

## 4. 资源与并发上限（冻结）

> 依据用户长期约束：限制资源消耗、放缓处理速度、避免设备高负载。

| 项 | 上限 |
| --- | --- |
| 诊断 worker 并发 | ≤ 2（全局） |
| 每站点在途诊断 run | 1 |
| 建议生成并发 | 每站点 1 |
| LLM 在途调用 | 每站点 ≤ 2、全局 ≤ 8（见 `LLM_PROVIDER_CONTRACT.md` §3） |
| 证据快照体积 | 单 run ≤ 2MB（裁剪规则见 `AI_DIAGNOSIS_RULES.md` §10） |

## 5. 观测与告警

| 指标 | 告警条件 |
| --- | --- |
| `diagnosis_run_duration_ms` | p95 > 10 分钟 |
| `diagnosis_run_failed_total` | 单站单日 > 3 |
| `diagnosis_queue_depth` | 持续 > 10 且 30 分钟无消费 |
| `diagnosis_lease_recovered_total` | > 0 即记录（连续出现 > 5/小时告警） |
| `suggestion_generation_failed_total` | 单站单日 > 5 |
| `retention_deleted_rows` / `retention_failed` | 失败 > 0 即告警 |

## 6. 验收场景

对应可靠性矩阵 A 组（诊断任务可靠性 A1–A7）与 C 组（限额与用量 **C1–C16**，含 C11 结果未落库、C12 终态重提、C13 同 ID 并发线性化、C14 墓碑归档后重提、C15 异 ID 争抢额度上限与不少放行边界（含 T2 `READ COMMITTED` 与唯一额度键断言）、C16 Redis 加一结果不确定**或加一已成功但 `applied` 未落账即崩溃**）；本文件新增的 cron 任务在矩阵中以 A7（租约回收）、C5/C10（对账与恢复）、C14（归档）覆盖，实现期不得省略任一 cron。
