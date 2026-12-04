# LLM_PROVIDER_CONTRACT（M0 权威 · 二期）

**日期：** 2026-12-04  
**状态：** 草案 v0.1（M0 评审中，**未冻结**）  
**配套：** 主 Spec §5；字典增量 `DATA_DICTIONARY_PHASE2.md`（llm_usage_events）

## 1. 供应商与模型

| 项 | 冻结值 |
| --- | --- |
| 供应商 | **DeepSeek**（唯一，禁止接入 OpenAI 或其他供应商） |
| 模型 | `deepseek-chat`；temperature：suggestion 0.3 / chat 0.5；max_tokens：suggestion 2000 / chat 3000 |
| 超时 | 连接 10s / 读取 60s |
| 重试 | 指数退避（2s/8s），最多 2 次重试（共 ≤3 次物理请求）；仅对 429/5xx/网络错误重试；4xx 参数错误不重试 |

## 2. 双 ID 计量（P0）

- `logical_request_id`：一次业务层调用（一次 Chat 消息 / 一批建议生成）。
- `provider_attempt_id`：每次实际发往 Provider 的物理请求；`llm_usage_events` **每次物理请求一行**（attempt_no 1..3）。
- 业务成功率 = 按 logical_request_id 聚合；费用对账 = 按物理请求行求和。

### 2.1 额度计数与用量记录流程（口径=调用次数；Token/成本仅记录不参与限额）

Provider 接口签名（冻结）：`complete(site_id, purpose, logical_request_id, messages, ...) -> LLMResult`——**`logical_request_id` 是显式入参**，由业务层生成（一次业务调用=一个 ID）。

**预留协议（权威=PostgreSQL 账本 `llm_reservations` + 墓碑 `llm_reservation_tombstones`；Redis 仅为可丢失的加速缓存）：**

```
1. 幂等查重（账本 → 墓碑）：SELECT 账本 WHERE (site_id,purpose,logical_request_id)
   ├─ 命中 → 按「同 ID 再次提交」表处理（不占额、不重发）
   ├─ 未命中 → 查墓碑；命中同样按该表处理（终态已归档）
   └─ 都未命中 → 进入 2
2. 线性化预留（先 PG 后 Redis，第十轮评审 P0-2）：
   a) 事务 T1：INSERT 账本行 {state='reserved', quota_bucket=预留时刻北京日, fingerprint}
      —— 依赖 UK 竞争确定唯一胜者；T1 内**不执行任何 Redis 操作**
   b) 败者（UK 冲突）→ 读胜者行（必要时等待/重试）→ 按同 ID 语义返回；**败者从未触碰 Redis 计数**
   c) **T2 额度判定（串行化 · READ COMMITTED）**：`BEGIN ISOLATION LEVEL READ COMMITTED`
      → **命令 1**：`pg_advisory_xact_lock(hashtextextended(site_id::text||'|'||purpose||'|'||quota_bucket, 0))`
      → **命令 2（锁获取返回后另起一条语句）**：锁内 `COUNT(OCCUPIED)`（**含自身 reserved 行**）
      → **允许条件 `COUNT(OCCUPIED) <= limit`**（已有 49/上限 50 时新请求必须成功；已有 50 时拒绝；**禁止写成 `>= limit`**）
      → 拒绝：`UPDATE state='failed', cache_state='not_applied'` + 审计 `llm.quota_rejected` → `COMMIT`（**不执行 Redis 减一**）
      → 允许：`COMMIT`（释放锁）
      —— **禁止 REPEATABLE READ / SERIALIZABLE**（事务内复用快照会把「已被判定拒绝并提交的 reserved 行」仍计入 OCCUPIED，导致 49+2 双双被拒）；**禁止把加锁与 COUNT 合并为单条语句/函数**（语句级快照在语句开始时取得，锁等待期间不刷新）
   d) **锁外** Redis 计数（缓存，键名唯一模板 `llm_quota:{site_id}:{purpose}:{quota_bucket}`）：
      ① **写前未知**：先 `UPDATE cache_state='unknown'` 并**提交**（标记「即将执行加一」）
      ② `INCRBY llm_quota:{site_id}:{purpose}:{quota_bucket} +1`
      ③ 成功 → `UPDATE cache_state='applied'`；失败/超时 → **保持 `unknown`** + **fail-closed 拒绝调用**（账本行转 `failed`，attempt_count=0）；**进程中断**（含加一已成功但 `applied` 未落账）→ 账本**保持 `unknown`**，由超时清扫（`reserved` 且 `attempt_count=0` 超 10 分钟）置 `failed`；两种情况都**不得盲目减一**，Redis 计数由对账重建
3. 写前提交：发出首个 Provider 请求**之前** UPDATE state='dispatched' 并**提交**（attempt_count+1）
4. 物理请求（attempt_no 1..3）→ 每次写 llm_usage_events 行（status=ok/failed/unknown）
5. 终态：UPDATE state ∈ (succeeded|failed|unknown) + result_ref/error_code
```

**额度准入串行化（冻结）：** 额度桶 `(site_id, purpose, quota_bucket)` 的判定在**事务级 advisory lock** 保护下执行（`hashtextextended` 64 位确定性映射；哈希冲突只导致额外串行化，**不影响准入正确性**）；锁在 T2 提交时释放，**Redis 缓存更新在锁外执行**。保证：每个成功预留恰好占 1 个额度，成功数 ≤ 上限，且不会因并发而错误拒绝本应成功的预留。

**T2 事务隔离级别（冻结）：** 额度判定事务**必须使用 `READ COMMITTED`**（PostgreSQL 默认；实现须显式声明 `BEGIN ISOLATION LEVEL READ COMMITTED`，不得依赖「恰好是默认值」）。理由：READ COMMITTED 下**每条语句取得新快照**，锁等待结束后执行的 `COUNT(OCCUPIED)` 能看到前一个事务刚提交的拒绝结果；`REPEATABLE READ` / `SERIALIZABLE` 在事务内复用快照，会把已被拒绝并提交的 `reserved` 行仍计为 OCCUPIED，使 49+2 边界出现「两个都被拒绝」。**加锁与 COUNT 必须是两条顺序执行的独立命令**（不得合并为单条 SQL 或函数），否则语句级快照在语句开始时取得，锁等待期间不刷新。测试须断言 `SHOW transaction_isolation` = `read committed` 且与生产配置一致。

**Redis 额度键（冻结，唯一模板）：** `llm_quota:{site_id}:{purpose}:{quota_bucket}`
- `quota_bucket` = 账本 `llm_reservations.quota_bucket` 列值，格式固定为 **8 位 `yyyyMMdd`**，取值 = **预留时刻 Asia/Shanghai（北京时间）自然日**（与 §3 重置时区一致）；
- 拼接规则：**实现只允许存在一个 Key 构造函数**，预留加一、退款减一、对账重建、运维清理全部调用它；**禁止在读写侧用「当前日期」重新计算 Key**（跨日退款必须回原桶）；
- 运维清理模式：`llm_quota:{site_id}:*`（站点删除）与 `llm_quota:*`（全量重建），与该模板一致；
- `llm_inflight:{site_id}:{purpose}:{logical_request_id}` 为另一独立键（inflight 缓存），不参与额度计数。

**退款与 Redis 计数语义（冻结，禁止「未加一却减一」）：**

| 场景 | `cache_state` | Redis 动作 |
| --- | --- | --- |
| PG 额度判定拒绝（**从未尝试加一**） | `not_applied` | 置 `failed`，**不减一** |
| 加一成功**并落账 `applied`** 后因未发出请求退款 | `applied` | 退款一次，**原桶减一** |
| 加一失败/超时/结果不确定，**或加一已成功但 `applied` 未落账即崩溃** | `unknown` | **不得盲目减一**；由对账按账本重建 |

- **`not_applied` 的唯一含义 = 从未尝试 Redis 加一**（仅 PG 判定拒绝路径）；只要准备执行加一，就必须先落 `unknown`（写前未知），因此**不存在「Redis 已加一但账本仍为 `not_applied`」的窗口**。

**状态分类与三种口径（冻结，第十一轮评审 P1-1——所有文档必须使用同一分类）：**

| 集合 | 定义 | 用途 |
| --- | --- | --- |
| **OCCUPIED（占用额度）** | `state ∈ {reserved, dispatched, succeeded, failed[attempt_count>0], unknown}` | **额度判定**（额度桶锁内 PG `COUNT(OCCUPIED)`：**允许条件 `COUNT(OCCUPIED) <= limit`，仅 `> limit` 才拒绝**；计数含自身 `reserved` 行，故 `= limit` 仍须放行，**禁止写成 `>= limit`**）与 **Redis 缓存重建**（Redis 计数 = `COUNT(OCCUPIED)`） |
| **CONSUMED（已消耗）** | `OCCUPIED \ {reserved}` | 报表/成本与「已真实发出请求」统计（**不用于额度判定**） |
| **REFUNDABLE（可退款）** | `state = reserved AND attempt_count = 0` | **退款**判据；**是否执行 Redis 减一由账本 `cache_state` 决定**（`applied` 才减一；`not_applied`/`unknown` 不减，由对账重建） |

- `reserved` 在退款前**始终占用额度**（防并发超卖）；退款是唯一把它移出 OCCUPIED 的操作。
- **Redis 缓存重建必须使用 OCCUPIED（含 reserved）**，不得使用 CONSUMED——否则缓存低于真实占用，导致超卖。
- **所有恢复与对账路径以 `llm_reservations`（+墓碑）为权威**；`llm_usage_events` 仅用于成本与物理请求统计，**不得用于额度恢复或退款判定**。

**额度判定权威（冻结）：** 当日占用数 = 账本中 `(site_id, purpose, quota_bucket)` 且 `state ∈ OCCUPIED` 的行数（**PG COUNT 为唯一权威**）；Redis 额度键 `llm_quota:{site_id}:{purpose}:{quota_bucket}` 仅为**非权威的加速/提示缓存**，允许短暂偏差并由对账回正。**Redis 缓存不得独立作出最终准入或拒绝决定**：

- **不得因 Redis 计数偏高而拒绝**：Redis 显示已满但锁内 PG `COUNT(OCCUPIED) <= limit` 时**必须放行**——拒绝前必须回源 PG 在额度桶 advisory lock 内复核，缓存偏差**不得造成错误拒绝**；
- **不得因 Redis 计数偏低而放行**：Redis 未满不构成准入依据，最终准入仍须 PG 锁内判定（防超卖）；
- **唯一拒绝依据**：PG 锁内 `COUNT(OCCUPIED) > limit`；
- 缓存偏差只由对账**重建**回正，不参与任何准入决策。

（唯一例外：Redis 不可用 / 加一结果不确定 → 沿用 **fail-closed** 拒绝；这属于基础设施故障降级，**不是**依据缓存值作出的额度判定。）

Redis 侧保留 `llm_inflight:{site_id}:{purpose}:{logical_request_id}` 作为**缓存**（HASH {state, fingerprint}，TTL 24h），仅用于降低查库开销；**任何一致性判断以账本/墓碑为准**，缓存缺失/过期一律回源。

**终态语义（冻结）：**

| 终态 | 是否退款 | 同 ID 再次提交 |
| --- | --- | --- |
| `reserved → failed`（全部 attempt **未发出**） | **退款一次，回 `quota_bucket` 原桶** | 返回原失败（不占额、不重发）；**业务重试必须使用新 logical_request_id** |
| `dispatched → failed`（已发出请求后失败） | **不退款** | 返回原失败结果（`error_code`），不重新占额、不重调 Provider |
| `succeeded`（`result_ref` 可用） | 不退款 | 返回 `result_ref` 指向的原结果（不调 Provider、不占额） |
| `succeeded`（已归档为墓碑 / `result_ref` 不可用） | 不退款 | **409 `llm_result_expired`**（不占额、不重调；须用新 ID 重新发起） |
| `unknown` | 不退款 | 返回 unknown 状态，不重新占额；业务重试须用新 ID |

- **账本行永不因失败而删除**；到期**归档**为墓碑（墓碑 INSERT-only、永久保留），**唯一性依据永不消失**（第十轮评审 P0-1）。
- **结果引用**：`result_ref` 指向 `chat_messages.id` / `agent_tasks.id` 或错误码；**结果持久化失败 → state 保持 `unknown`（不得标 succeeded）**。
- **无 TTL 复用**：一个 `logical_request_id` 永久代表一次业务调用（账本 UK + 墓碑 UK 共同保证）；新业务调用必须使用新 ID。

**释放与恢复（冻结）：**
- 退款 = 单事务「校验账本 state==reserved 且 attempt_count==0 → 置 failed；**仅当 `cache_state='applied'` 时执行一次 Redis `INCRBY llm_quota:{site_id}:{purpose}:{quota_bucket} -1`（原 `quota_bucket` 桶）**；写审计 `llm.reservation.refunded`（含 `cache_state`）」；并发/重复退款由状态校验保证只生效一次；`not_applied`/`unknown` **不减一**，Redis 偏差由对账**重建**（权威覆盖）。
- 崩溃恢复：`dispatched` 已写前提交 → **永不退款**（即使无 usage 行）；`reserved` 且 `attempt_count=0` 超 10 分钟 → 对账任务退款。
- **对账权威 = 账本**（不是 usage 行）：Redis 计数重建 = `COUNT(OCCUPIED)`（**含 reserved**）；报表消耗 = `CONSUMED`；按 `(site_id, purpose, logical_request_id)` 聚合，同 ID 多 attempt 计 1 次；每日回正 Redis 计数与 inflight 缓存。
- Redis 全部丢失 → 由账本/墓碑重建；重建完成前 **fail-closed**。

**其余冻结行为（不变）：** 429/5xx 重试同 ID 不重复占额、每次物理请求各写一行（429 行 token=0）；Token/成本仅记录对账；Redis 不可用 **fail-closed**（429，绝不无额度放行）。

## 3. 限额口径

| 维度 | 冻结值 |
| --- | --- |
| 计数维度 | 调用**次数**（每个 logical_request_id 计 1，幂等预留见 §2.1）——**唯一强制限额维度** |
| Token / 成本 | **不设强制限额**，作为监控与对账指标（`llm_usage_events` 聚合 + `pricing_version`）；若未来需要 Token/成本上限，须回 M0 补预留/结算/超限策略 |
| 用途 | **仅 chat / suggestion 两类**（方案 A，第六轮评审决策：诊断引擎为纯规则引擎，不调用 LLM，故无 diagnosis 用途） |
| 默认额度 | chat 50 / suggestion 20（次/站点/日，可配置） |
| 重置时区 | Asia/Shanghai，自然日 00:00 重置 |
| 键名 | **`llm_quota:{site_id}:{purpose}:{quota_bucket}`**（唯一模板，见 §2.1「Redis 额度键」；`quota_bucket` = 8 位 `yyyyMMdd` 北京日） |
| **并发上限** | **每站点同时在途 LLM 调用 ≤ 2**（reserved/dispatched 计数，超出 → 429 `llm_concurrency_exceeded`）；全局在途 ≤ 8。目的：限制资源消耗与 Provider 压力（用户长期约束：放缓处理、限制负载） |

## 4. 密钥与定价

- 密钥（第六轮评审决策）：**本期仅支持 `DEEPSEEK_API_KEY` 环境变量注入，不新增 LLM 凭证数据库存储**；一期 `token_crypto` 仅用于既有 Google 凭证，与 LLM 密钥无关；未来若增加用户级 LLM 凭证，须单独评审加密存储设计后另行冻结。
- `pricing_version`：人工维护版本记录（`{version, effective_date, model, input_price, output_price, currency}`）；价格变更=新增版本，历史行保留旧 pricing_version，成本可追溯。
- `prompt_version`：system prompt 模板版本号；模板变更必须升版本。

### 4.1 外发数据清单（合规声明，冻结）

发往 DeepSeek 的**唯一**数据来源为 `CHAT_CONTEXT_CONTRACT.md` §2 数据白名单与 Agent 建议上下文，**明确禁止外发**：

| 允许外发 | 禁止外发 |
| --- | --- |
| 站点业务画像摘要、LPV 榜单聚合行（页面 URL 规范化后、价值/点击/展示/转化聚合值）、findings 摘要、规则阈值、用户提问文本 | Google OAuth 令牌与任何凭证、`crawl_urls` 原始 HTML/正文、GA4 用户级数据、用户邮箱与账号信息、其他站点数据、`evidence_snapshot_json` 原文 |

- 外发前由 Provider 层做**白名单字段裁剪**（不是「整行透传」）；越界字段 → 拒绝调用并写审计 `llm.egress_blocked`。
- 该清单为 ops 级声明，后续新增外发字段必须回 M0 评审。

## 5. 失败降级矩阵

| 故障 | 诊断规则 | 建议生成 | Chat |
| --- | --- | --- | --- |
| DeepSeek 不可用/持续超时 | **照常出报告**（规则不依赖 LLM） | generation_status=failed（可重试） | SSE error `llm_unavailable` |
| 限额超限 | —— | 429，不产生任务终态 | 429 附重置时间 |
| Redis 故障 | 照常（限额检查 fail-closed 仅拦 LLM 调用） | 拒绝（fail-closed） | 拒绝（fail-closed） |

所有降级事件写 `audit_events`。

## 6. 观测与告警（冻结）

| 指标 | 口径 | 告警条件 |
| --- | --- | --- |
| `llm_calls_total{site,purpose,status}` | 每次物理请求计数 | —— |
| `llm_latency_ms` | 单次物理请求耗时 | p95 > 20s 持续 15 分钟 |
| `llm_quota_rejected_total{site,purpose}` | 限额/并发拒绝 | 单站单日 > 20 次 |
| `llm_reservation_leak` | inflight=reserved 且无 usage 行超过 10 分钟 | **> 0 即告警**（预留泄漏） |
| `llm_inflight_conflict_total` | 重入（in_progress/conflict） | 单站单日 > 10 次（提示客户端异常重试） |
| `llm_egress_blocked_total` | 出站安全策略拦截（私有地址/base_url 改写/跨主机重定向/外发白名单越界） | **> 0 即告警**（越界外发尝试） |
| `llm_reservation_refund_total` | 未发出请求的预留退款 | 单站单日 > 10 次 |
| `llm_reservation_ledger_rows{state}` | 账本各状态行数（对账基线） | `reserved` 长期 > 0 即告警（预留泄漏） |
| `llm_cost_daily{site,pricing_version}` | 按用量表聚合成本 | 超预算阈值（可配置，默认无） |

指标暴露方式沿用一期 worker/API 日志与健康检查通道；本表只冻结**指标口径与告警条件**，具体 exporter 选型在实现期确定（不得省略任一指标）。
