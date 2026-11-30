# 队列契约：GA4 Outbox 与 Value Recompute

**状态：** 设计冻结稿（与 Implementation Plan 一致）

## 1. 分界

| 队列 | 完成含义 | 可否 CAS `site_value_head` |
| --- | --- | --- |
| `ga4_recompute_outbox` | 定义级归属/conversion 日贡献已按目标 revision 重算 | **否** |
| `value_recompute_queue` | LPV 整页快照已写且 input_manifest CAS 成功 | **是（唯一路径）** |

## 2. Value Recompute

### 2.1 合并键

逻辑范围：`(site_id, channel, window_days)`。事务内对该三元组协调锁后再合并/创建。

### 2.2 状态机

`pending` → `leased` → `processing` → `done` | `failed` →（退避）`pending` | `dead`  
`leased`/`processing` + 新输入 → 后继 `pending`；旧任务在后继入队后 → `superseded`

### 2.3 Pending 合并

合并：`reason_codes` 并集、`trigger_refs` 并集、`blocking_ga4_outbox_ids` 并集；`payload_version++`。

### 2.4 Leased / Processing

禁止修改已领载荷。新输入只进后继任务。

### 2.5 租约与崩溃

默认租约 60s，可续约。`lease_until` 过期可被重领（新 `lease_token`，`attempt_count++`）。

### 2.6 重试

退避 `min(300, 2^attempt)` 秒。`attempt_count >= max_attempts`(默认 8) → `dead`。恢复：`requeue_dead` 或新输入再入 pending。

### 2.7 完成

须同时满足：`lease_token` 匹配、`payload_version` 未变、blocking outbox 均已终态、`manifest` 一致性读取且 fingerprint CAS 成功。重复消费已 `done` → no-op。

## 3. GA4 Outbox → Value 依赖

1. 入队 Value 时写入 `blocking_ga4_outbox_ids`。  
2. Value Worker 若 blocker 未完成 → 等待/短延迟重试，**禁止**用旧 `ga4_conversion_daily` CAS fresh。  
3. Outbox `done` 只唤醒 Value，不 clear head。  
4. Outbox `dead`/`failed` → Value 不得假成功；head 保持 stale。

## 4. 触发原子性

输入变更事务内：`head.is_stale=true` + insert/merge Value Recompute。  
Sync batch：来源+coverage 与 enqueue **同事务**（或 transactional outbox 同事务写入）。
