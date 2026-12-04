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

```
幂等预留：Redis SET NX（TTL 24h）键 llm_inflight:{logical_request_id}
  ├─ NX 成功（首次进入）→ INCRBY quota 键 +1，占用 1 次额度
  └─ NX 失败（同 logical_request_id 重入，如客户端超时重发）→ 不重复占额，续用本次调用上下文
物理请求（attempt_no 1..3，同一 logical_request_id）→ 每次写 llm_usage_events 行（status=ok/failed/unknown）
```

| 场景 | 冻结行为 |
| --- | --- |
| 同一业务请求因 API 超时被客户端重发 | 同 logical_request_id 命中 inflight 键 → **不重复占额**，复用同一调用上下文 |
| 未真正发出 Provider 请求（参数校验失败/全部 attempt 未达 Provider） | 不写用量行、**释放本次调用额度**（INCRBY -1，清除 inflight 键） |
| 任一物理请求已发出（即使结果 unknown） | **永不释放额度**；unknown 行保留（已消耗 1 次调用） |
| 物理重试（429/5xx/超时） | 同 logical_request_id 重试**不重复占额**；每次物理请求各写一行（429 行 token=0、不计新调用） |
| Token / 成本 | 仅写入 `llm_usage_events` 供监控与对账（pricing_version），**不参与限额计数与回冲** |
| Redis 丢失计数 / Redis 不可用 | **fail-closed**：拒绝调用（429 `llm_quota_exceeded`），绝不无额度放行 |
| 对账 | 以 `llm_usage_events` 为权威：**按 (site_id, purpose, logical_request_id) 聚合**（同 ID 多 attempt 只计 1 次调用）每日回正 Redis 计数 |

## 3. 限额口径

| 维度 | 冻结值 |
| --- | --- |
| 计数维度 | 调用**次数**（每个 logical_request_id 计 1，幂等预留见 §2.1）——**唯一强制限额维度** |
| Token / 成本 | **不设强制限额**，作为监控与对账指标（`llm_usage_events` 聚合 + `pricing_version`）；若未来需要 Token/成本上限，须回 M0 补预留/结算/超限策略 |
| 用途 | **仅 chat / suggestion 两类**（方案 A，第六轮评审决策：诊断引擎为纯规则引擎，不调用 LLM，故无 diagnosis 用途） |
| 默认额度 | chat 50 / suggestion 20（次/站点/日，可配置） |
| 重置时区 | Asia/Shanghai，自然日 00:00 重置 |
| 键名 | `llm_quota:{site_id}:{purpose}:{yyyyMMdd 北京}` |

## 4. 密钥与定价

- 密钥（第六轮评审决策）：**本期仅支持 `DEEPSEEK_API_KEY` 环境变量注入，不新增 LLM 凭证数据库存储**；一期 `token_crypto` 仅用于既有 Google 凭证，与 LLM 密钥无关；未来若增加用户级 LLM 凭证，须单独评审加密存储设计后另行冻结。
- `pricing_version`：人工维护版本记录（`{version, effective_date, model, input_price, output_price, currency}`）；价格变更=新增版本，历史行保留旧 pricing_version，成本可追溯。
- `prompt_version`：system prompt 模板版本号；模板变更必须升版本。

## 5. 失败降级矩阵

| 故障 | 诊断规则 | 建议生成 | Chat |
| --- | --- | --- | --- |
| DeepSeek 不可用/持续超时 | **照常出报告**（规则不依赖 LLM） | generation_status=failed（可重试） | SSE error `llm_unavailable` |
| 限额超限 | —— | 429，不产生任务终态 | 429 附重置时间 |
| Redis 故障 | 照常（限额检查 fail-closed 仅拦 LLM 调用） | 拒绝（fail-closed） | 拒绝（fail-closed） |

所有降级事件写 `audit_events`。
