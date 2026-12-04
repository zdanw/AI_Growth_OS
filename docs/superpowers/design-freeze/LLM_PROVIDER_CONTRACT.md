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

### 2.1 额度预留与结算流程

```
调用前：Redis INCRBY 预留本次调用的最大可能消耗（attempt 上限 × max_tokens 折算）
物理请求 → 写 llm_usage_events 行（status=ok/failed/unknown）
结算：按实际用量在 Redis 回冲差额（INCRBY 负数）；logical 结束后预留在当日内不回收负差
```

| 场景 | 冻结行为 |
| --- | --- |
| 未真正发出 Provider 请求（参数校验失败/预留失败） | 不写用量行、不消耗预留 |
| Provider 已收到但客户端超时/连接中断 | 写 status=unknown 行（token 未知），预留**不回冲** |
| unknown 后重试成功 | unknown 行保留原样（费用按 0 计、标记待对账）；成功行正常结算 |
| 429/5xx 重试 | 沿用同一 logical_request_id 的预留，**不重复预留**；每次物理请求各写一行（429 行 token=0） |
| 结算后发现预留不足 | 允许超限（记录 overrun 标记），禁止因预留误差丢弃已发生的调用 |
| Redis 丢失预留记录 / Redis 不可用 | **fail-closed**：拒绝调用（429 `llm_quota_exceeded`），绝不无额度放行 |
| 对账 | 限额计数（Redis，可失真）以 `llm_usage_events` 终态记录为权威修正基准；每日汇总任务按表回正 Redis |

## 3. 限额口径

| 维度 | 冻结值 |
| --- | --- |
| 计数维度 | 调用**次数**（每次 logical_request 计 1）——**唯一强制限额维度** |
| Token / 成本 | **不设强制限额**，作为监控与对账指标（`llm_usage_events` 聚合 + `pricing_version`）；若未来需要 Token/成本上限，须回 M0 补预留/结算/超限策略 |
| 用途共享 | diagnosis / chat / suggestion **独立计数** |
| 默认额度 | diagnosis 5 / chat 50 / suggestion 20（次/站点/日，可配置） |
| 重置时区 | Asia/Shanghai，自然日 00:00 重置 |
| 键名 | `llm_quota:{site_id}:{purpose}:{yyyyMMdd 北京}` |

## 4. 密钥与定价

- 密钥：`DEEPSEEK_API_KEY` 环境变量（系统级单管理员共享；不落库）；生产配置校验拒绝弱/占位值。落库凭证（若有）必须经一期 `token_crypto` 加密。
- `pricing_version`：人工维护版本记录（`{version, effective_date, model, input_price, output_price, currency}`）；价格变更=新增版本，历史行保留旧 pricing_version，成本可追溯。
- `prompt_version`：system prompt 模板版本号；模板变更必须升版本。

## 5. 失败降级矩阵

| 故障 | 诊断规则 | 建议生成 | Chat |
| --- | --- | --- | --- |
| DeepSeek 不可用/持续超时 | **照常出报告**（规则不依赖 LLM） | generation_status=failed（可重试） | SSE error `llm_unavailable` |
| 限额超限 | —— | 429，不产生任务终态 | 429 附重置时间 |
| Redis 故障 | 照常（限额检查 fail-closed 仅拦 LLM 调用） | 拒绝（fail-closed） | 拒绝（fail-closed） |

所有降级事件写 `audit_events`。
