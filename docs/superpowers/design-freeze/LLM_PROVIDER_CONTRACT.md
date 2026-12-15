# LLM_PROVIDER_CONTRACT（M0 权威 · 二期）

**日期：** 2026-12-09  
**状态：** **已冻结** v0.2（2026-12-09）——方案 A：无墓碑；Redis 可选；`redis_synced`；API 限流 Redis 不可用 fail-open。  
**评审记录：** 2026-12-09 — 用户授权交叉审查通过（接入对齐 + 生产级收敛方案 A）；阻塞项已关闭（egress 矩阵 47、R1 快照字段名、API rate_limit fail-open、路径 `/api/v1`、诊断分级门禁）。  
**配套：** 主 Spec §5；字典增量 `DATA_DICTIONARY_PHASE2.md`（`llm_usage_events` / `llm_reservations`）

## 1. 供应商与模型

| 项 | 冻结值 |
| --- | --- |
| 供应商 | **DeepSeek**（唯一，禁止接入 OpenAI 或其他供应商） |
| 模型 | `deepseek-chat`；temperature：suggestion 0.3 / chat 0.5；max_tokens：suggestion 2000 / chat 3000 |
| 超时 | 连接 10s / 读取 60s |
| 重试 | 指数退避（2s/8s），最多 2 次重试（共 ≤3 次物理请求）；仅对 429/5xx/网络错误重试；4xx 参数错误不重试 |

## 2. 双 ID 计量（P0）

- `logical_request_id`：一次业务层调用（一次 Chat 消息 / 一批建议生成）；**必须为新 UUID**（业务层生成）。
- `provider_attempt_id`：每次实际发往 Provider 的物理请求；`llm_usage_events` **每次物理请求一行**（attempt_no 1..3）。
- 业务成功率 = 按 logical_request_id 聚合；费用对账 = 按物理请求行求和。

### 2.1 额度计数与用量记录流程（口径=调用次数；Token/成本仅记录不参与限额）

Provider 接口签名（冻结）：`complete(site_id, purpose, logical_request_id, messages, ...) -> LLMResult`——**`logical_request_id` 是显式入参**。

**预留协议（权威=PostgreSQL 账本 `llm_reservations`；Redis 仅为可选加速缓存，可丢失且不参与准入决策）：**

```
1. 幂等查重：SELECT 账本 WHERE (site_id, purpose, logical_request_id)
   ├─ 命中 → 按「同 ID 再次提交」表处理（不占额、不重发）
   └─ 未命中 → 进入 2
2. 线性化预留（先 PG；Redis 可选、锁外、可跳过）：
   a) 事务 T1：INSERT 账本行 {state='reserved', quota_bucket=预留时刻北京日, fingerprint, redis_synced=false}
      —— UK 竞争定唯一胜者；T1 内**不执行任何 Redis 操作**
   b) 败者（UK 冲突）→ 读胜者行 → 按同 ID 语义返回；**败者从未触碰 Redis**
   c) **T2 额度判定（唯一准入权威 · READ COMMITTED）**：
      BEGIN ISOLATION LEVEL READ COMMITTED
      → 命令 1：pg_advisory_xact_lock(hashtextextended(site_id||'|'||purpose||'|'||quota_bucket, 0))
      → 命令 2（另起一条语句）：COUNT(OCCUPIED)（含自身 reserved）
      → 允许条件 COUNT(OCCUPIED) <= limit（禁写成 >= limit）
      → 拒绝：UPDATE state='failed' + 审计 llm.quota_rejected → COMMIT（不碰 Redis）
      → 允许：COMMIT
      —— 禁 RR/SERIALIZABLE；禁把加锁与 COUNT 合并为单条语句
   d) **锁外 · 可选** Redis 加速（失败不阻断调用）：
      尝试 INCRBY llm_quota:{site_id}:{purpose}:{quota_bucket} +1
      → 成功 → UPDATE redis_synced=true
      → 失败/超时/不可用 → **保持 redis_synced=false，继续调用**（PG 已准入）
3. 写前提交：发出首个 Provider 请求之前 UPDATE state='dispatched' 并提交（attempt_count+1）
4. 物理请求（attempt_no 1..3）→ 每次写 llm_usage_events
5. 终态：UPDATE state ∈ (succeeded|failed|unknown) + result_ref/error_code
```

**额度准入串行化（冻结）：** 额度桶 `(site_id, purpose, quota_bucket)` 在事务级 advisory lock 内判定；锁在 T2 提交时释放；Redis 在锁外、best-effort。

**T2 隔离级别（冻结）：** 必须显式 `BEGIN ISOLATION LEVEL READ COMMITTED`；加锁与 COUNT 为两条顺序命令；测试断言 `SHOW transaction_isolation = read committed`。

**Redis 额度键（冻结，唯一模板）：** `llm_quota:{site_id}:{purpose}:{quota_bucket}`
- `quota_bucket` = 账本列，**8 位 `yyyyMMdd`** = 预留时刻 Asia/Shanghai 自然日；
- **只允许一个 Key 构造函数**；跨日退款必须回原桶，禁止用「当前日期」重算 Key；
- `llm_inflight:{site_id}:{purpose}:{logical_request_id}` 为独立缓存键（TTL 24h），不参与额度计数。

**Redis 可用性语义（生产级 · 相对 v0.1 变更）：**

| 场景 | 行为 |
| --- | --- |
| Redis 不可用 / INCR 失败 | **不拒绝 LLM 调用**；PG 已准入则继续；`redis_synced=false` |
| Redis 计数偏高 | **不得据此拒绝**；唯一拒绝依据 = PG 锁内 `COUNT(OCCUPIED) > limit` |
| Redis 计数偏低 | **不得据此放行**；最终准入仍须 PG |
| Redis 全部丢失 | 由账本重建缓存；**重建期间 PG 继续准入**（非 fail-closed） |
| API 层 `rate_limited`（非 LLM 额度） | 仍可沿用 Redis 计数；Redis 不可用时该层 **fail-open 放行请求**（与一期 `login_throttle` 一致），并写审计 `api.rate_limit_degraded`；**不得**与 LLM 额度混为一谈，**不得**因此拒绝 LLM 调用 |

**`redis_synced` 二态（取代原 `cache_state` 三态）：**

| 值 | 含义 | 退款时 Redis |
| --- | --- | --- |
| `false` | 从未成功加一（含拒绝路径、跳过/失败的 Redis） | **不减一** |
| `true` | INCR 已成功落账 | 退款时原桶 **减一一次** |

**三口径（冻结）：**

| 集合 | 定义 | 用途 |
| --- | --- | --- |
| **OCCUPIED** | `state ∈ {reserved, dispatched, succeeded, failed[attempt_count>0], unknown}` | 额度判定 + Redis 缓存重建 |
| **CONSUMED** | `OCCUPIED \ {reserved}` | 报表/成本（不用于额度） |
| **REFUNDABLE** | `state=reserved AND attempt_count=0` | 退款判据；是否 Redis 减一由 `redis_synced` 决定 |

- `reserved` 退款前始终占额；退款是唯一移出 OCCUPIED 的操作。
- 恢复与对账权威 = **`llm_reservations`**；`llm_usage_events` 不参与额度恢复。
- **二期不设永久墓碑表**；幂等唯一性在账本 UK 生命周期内保证（见 §2.2 保留）。

**终态语义（冻结）：**

| 终态 | 是否退款 | 同 ID 再次提交 |
| --- | --- | --- |
| `reserved → failed`（attempt 未发出） | **退款一次**（移出 OCCUPIED；`redis_synced=true` 时原桶减一） | 返回原失败；业务重试用**新** logical_request_id |
| `dispatched → failed` | 不退款 | 返回原失败 |
| `succeeded`（`result_ref` 可用） | 不退款 | 返回原结果 |
| `succeeded`（`result_ref` 不可用） | 不退款 | **409 `llm_result_expired`** |
| `unknown` | 不退款 | 返回 unknown；业务重试用新 ID |

- 账本行**不因失败删除**；到期按保留策略删除（见 ops 保留文档），删除后同 UUID 若再出现视为新调用（客户端必须每次生成新 UUID，碰撞可忽略）。
- 结果持久化失败 → state 保持 `unknown`（不得标 succeeded）。
- fingerprint 不一致 → **409 `llm_request_conflict`**。

**释放与恢复（冻结）：**
- 退款 = 单事务：校验 REFUNDABLE → 置 `failed`；仅 `redis_synced=true` 时原桶 DECR 一次；写审计 `llm.reservation.refunded`（含 `redis_synced`）。
- `dispatched` 写前提交后**永不退款**；`reserved` 且 `attempt_count=0` 超 10 分钟 → 对账任务退款。
- 对账：Redis 计数重建 = `COUNT(OCCUPIED)`；报表 = `CONSUMED`。

**其余：** 429/5xx 重试同 ID 不重复占额；每次物理请求各写一行 usage（429 行 token=0）；Token/成本仅记录。

### 2.2 幂等保留口径（相对 v0.1）

| 项 | v0.1 | v0.2（本版） |
| --- | --- | --- |
| 永久墓碑表 | `llm_reservation_tombstones` | **取消** |
| 账本保留 | ≥365d 后归档墓碑 | **365d 后删除**；站点 CASCADE 删除 |
| 归档后同 ID | 墓碑命中 / `llm_result_expired` | 账本无行 → **视为新调用**（依赖 UUID 新鲜生成） |

## 3. 限额口径

| 维度 | 冻结值 |
| --- | --- |
| 计数维度 | 调用**次数**（每个 logical_request_id 计 1）——唯一强制限额维度 |
| Token / 成本 | 不设强制限额；监控对账 |
| 用途 | **仅 chat / suggestion**（诊断引擎不调用 LLM） |
| 默认额度 | chat 50 / suggestion 20（次/站点/日，可配置） |
| 重置时区 | Asia/Shanghai，自然日 00:00 |
| 键名 | `llm_quota:{site_id}:{purpose}:{quota_bucket}` |
| 并发上限 | 每站在途 ≤ 2；全局 ≤ 8；超出 → 429 `llm_concurrency_exceeded` |

## 4. 密钥与定价

- 密钥：**仅** `DEEPSEEK_API_KEY` 环境变量；不落库。
- `pricing_version` / `prompt_version`：变更升版本，历史可追溯。

### 4.1 外发数据清单（冻结）

| 允许外发 | 禁止外发 |
| --- | --- |
| 站点业务画像摘要、LPV 榜单聚合行、findings 摘要、规则阈值、用户提问文本 | Google OAuth/凭证、`crawl_urls` 原始 HTML、GA4 用户级数据、邮箱账号、他站数据、`evidence_snapshot_json` 原文 |

越界 → 拒绝调用并写审计 `llm.egress_blocked`。

## 5. 失败降级矩阵

| 故障 | 诊断规则 | 建议生成 | Chat |
| --- | --- | --- | --- |
| DeepSeek 不可用/持续超时 | **照常出报告** | generation_status=failed | SSE error `llm_unavailable` |
| 限额超限（PG COUNT） | —— | 429，不产生任务终态 | 429 附重置时间 |
| Redis 故障 | 照常 | **照常**（PG 准入；缓存跳过） | **照常** |

所有降级事件写 `audit_events`。

## 6. 观测与告警（冻结）

| 指标 | 口径 | 告警条件 |
| --- | --- | --- |
| `llm_calls_total{site,purpose,status}` | 物理请求计数 | —— |
| `llm_latency_ms` | 单次耗时 | p95 > 20s 持续 15 分钟 |
| `llm_quota_rejected_total{site,purpose}` | PG 限额/并发拒绝 | 单站单日 > 20 |
| `llm_reservation_leak` | reserved 且无 usage 超 10 分钟 | > 0 即告警 |
| `llm_redis_sync_failed_total` | Redis INCR/DECR 失败（继续业务） | 单站单日 > 50（提示缓存劣化） |
| `llm_egress_blocked_total` | 出站拦截 | > 0 即告警 |
| `llm_reservation_refund_total` | 未发出请求的退款 | 单站单日 > 10 |
| `llm_reservation_ledger_rows{state}` | 账本各状态 | `reserved` 长期 > 0 告警 |
| `llm_cost_daily{site,pricing_version}` | 成本聚合 | 超预算阈值（可配置） |
