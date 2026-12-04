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

**幂等预留协议（Lua 单次 EVAL 原子完成「检查+占额+建标记」，无中间态）：**

```
键：llm_inflight:{site_id}:{purpose}:{logical_request_id}（作用域与对账维度一致）
值：HASH {state, fingerprint, created_at}
fingerprint = sha256(purpose + 规范化 messages)

EVAL（原子）：
  1. EXISTS 键 → 返回 {state, fingerprint}（不占额，走重入语义 §2.2）
  2. 不存在 → 检查 quota：计数 ≥ 上限 → 拒绝 llm_quota_exceeded（不写任何键）
             → 否则 INCRBY quota +1；HSET 键 {state='reserved', fingerprint}
```

**预留状态机（冻结）：**

| state | 进入 | 语义 | 额度 |
| --- | --- | --- | --- |
| `reserved` | 原子预留成功 | 尚未发出任何 Provider 请求 | 已占 1 次；**可退款** |
| `dispatched` | 首个物理请求实际发出（原子 CAS：仅 reserved→dispatched） | 已与 Provider 交互 | **永不退款** |
| `succeeded` / `failed` | 调用终态 | failed 时 DEL 键（业务层可用同 ID 重新预留=新一次调用）；succeeded 保留至 TTL | failed 退款仅限全 attempt 未发出（=仍 reserved）；已 dispatched 不退 |

**重入语义（EVAL 返回既有键时）：**

| 既有 state + fingerprint | 行为 |
| --- | --- |
| 任意 state，fingerprint 不一致 | **409 `llm_request_conflict`**（同 ID 不同内容拒绝，不执行不占额） |
| `reserved`/`dispatched`（fingerprint 一致） | **409 `llm_request_in_progress`**（客户端等待/轮询，不重复占额） |
| `succeeded`（fingerprint 一致） | 返回原结果引用（复用，不调 Provider、不占额） |

**释放与恢复（冻结）：**
- 退款 = Lua 原子「校验 state==reserved → INCRBY -1 → DEL 键」；重复/并发退款不产生负数或额外额度。
- 崩溃恢复：inflight=dispatched 后进程崩溃 → **不得退款**（对账以 `llm_usage_events` 行为准）；inflight=reserved 且无 usage 行超时（>10 分钟）→ 每日对账任务退款并 DEL。
- TTL 24h：过期后同 ID 重新提交**按新调用处理**（窗口覆盖真实重试场景；异常重复在对账中按 usage 行检测标记）。
- 对账：以 `llm_usage_events` 为权威，按 **(site_id, purpose, logical_request_id)** 聚合（同 ID 多 attempt 只计 1 次调用）每日回正 Redis 计数。

**其余冻结行为（不变）：** 429/5xx 重试同 ID 不重复占额、每次物理请求各写一行（429 行 token=0）；Token/成本仅记录对账；Redis 丢失计数/不可用 **fail-closed**（429，绝不无额度放行）。

## 3. 限额口径

| 维度 | 冻结值 |
| --- | --- |
| 计数维度 | 调用**次数**（每个 logical_request_id 计 1，幂等预留见 §2.1）——**唯一强制限额维度** |
| Token / 成本 | **不设强制限额**，作为监控与对账指标（`llm_usage_events` 聚合 + `pricing_version`）；若未来需要 Token/成本上限，须回 M0 补预留/结算/超限策略 |
| 用途 | **仅 chat / suggestion 两类**（方案 A，第六轮评审决策：诊断引擎为纯规则引擎，不调用 LLM，故无 diagnosis 用途） |
| 默认额度 | chat 50 / suggestion 20（次/站点/日，可配置） |
| 重置时区 | Asia/Shanghai，自然日 00:00 重置 |
| 键名 | `llm_quota:{site_id}:{purpose}:{yyyyMMdd 北京}` |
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

- 外发前由 Provider 层做**白名单字段裁剪**（不是「整行透传」）；越界字段 → 拒绝调用并写审计 `llm.outbound_blocked`。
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
| `llm_outbound_blocked_total` | 外发白名单拦截 | **> 0 即告警**（越界外发尝试） |
| `llm_cost_daily{site,pricing_version}` | 按用量表聚合成本 | 超预算阈值（可配置，默认无） |

指标暴露方式沿用一期 worker/API 日志与健康检查通道；本表只冻结**指标口径与告警条件**，具体 exporter 选型在实现期确定（不得省略任一指标）。
