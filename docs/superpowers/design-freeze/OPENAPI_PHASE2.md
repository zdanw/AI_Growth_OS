# OPENAPI_PHASE2（M0 权威 · 二期增量）

**日期：** 2026-12-09  
**状态：** **已冻结** v0.3（2026-12-09）——前缀 `/api/v1`；诊断触发无整 run `head_stale`。  
**评审记录：** 2026-12-09 — 用户授权交叉审查通过（接入对齐 + 生产级收敛方案 A）；阻塞项已关闭（egress 矩阵 47、R1 快照字段名、API rate_limit fail-open、路径 `/api/v1`、诊断分级门禁）。  
**性质：** 一期 `openapi-frozen.md` **零修改**；本文为增量契约。认证/依赖/错误封装沿用一期（JWT；site 归属校验 404）。  
**路径前缀（冻结）：** `/api/v1/sites/{site_id}`（与一期 `openapi-frozen.md` Base `/api/v1` 一致；**禁止**写成 `/api/sites/...`）。下表端点均为该前缀下的相对路径。

## 通用错误语义

| 错误 | 码 | 场景 |
| --- | --- | --- |
| `head_stale` | 409 | **仅** Chat 等**必须返回 LPV 事实**的路径（与一期 dashboard 主榜一致）；**不**用于 `POST /diagnosis/runs` |
| `llm_quota_exceeded` | 429 | **PG 账本**限额超限；body 含 `reset_at`（Asia/Shanghai）；**不含** Redis 故障 |
| `llm_unavailable` | 503 | DeepSeek 不可用（Chat SSE error 事件 / 建议生成 503） |
| `invalid_state_transition` | 422 | 状态机非法迁移 |
| `config_publish_conflict` | 409 | 同站并发发布规则配置版本冲突 |
| `llm_request_in_progress` | 409 | 同 logical_request_id 重入且原请求进行中 |
| `llm_request_conflict` | 409 | 同 logical_request_id 不同请求指纹 |
| `llm_result_expired` | 409 | 同 ID 已终态且 `result_ref` 不可用（不占额、不重调；须用新 ID） |
| `diagnosis_running` | 409 | 同站已有未终态 run |
| `llm_concurrency_exceeded` | 429 | 每站/全局 LLM 在途并发超限（见 `LLM_PROVIDER_CONTRACT` §3） |
| `rate_limited` | 429 | API 层保护性限流（§6）；body 含 `retry_after_seconds`；Redis 不可用时本层 fail-open |
| `insufficient_data` / `blocked` | —— | **非 API 错误**：findings 级状态（含 `blocked_reason=lpv_stale`） |

### `head_stale` 与诊断分级门禁（冻结）

| 路径 | head stale 时行为 |
| --- | --- |
| `POST /diagnosis/runs` | **照常入队**；依赖 LPV 的规则产出 `blocked(lpv_stale)`；GSC/crawl 规则照常；run 可终态 `complete` |
| Chat：提问依赖 LPV 断言 | 409 `head_stale`（非 LPV 问题不受影响） |
| 一期 `GET .../dashboard` | 沿一期：409 `head_stale`（二期不改） |

## 1. Diagnosis

| 端点 | 请求 | 响应 | 错误 |
| --- | --- | --- | --- |
| `POST /diagnosis/runs` | `{}` | 201 `{run_id, status:'queued'}` | 409 `diagnosis_running`；503 入队失败（**无** `head_stale`） |
| `GET /diagnosis/runs?limit&cursor` | —— | 200 `{items:[{id,status,created_at,completed_at,ruleset_version,config_version,finding_counts}],next_cursor}` | |
| `GET /diagnosis/runs/{run_id}` | —— | 200 `{...run, evidence_readonly:{fingerprint,versions[]}, findings:[FindingOut]}`（**证据只读视图，不回原始 snapshot_json**） | 404 |
| `POST /diagnosis/findings/{id}/acknowledge` / `dismiss` | `{}` | 200 `{id,status}` | 409 run 非终态 |

`FindingOut`: `{id, rule_id, causal_layer, severity, title, detail, evidence, status, blocked_reason, rule_disabled}`。

## 2. Suggestions / Agent

| 端点 | 请求 | 响应 | 错误 |
| --- | --- | --- | --- |
| `POST /diagnosis/findings/{id}/suggestion` | `{task_type}` | 202 `{task_id, generation_status:'pending'}` | 409 已有有效同类型任务；429 llm_quota_exceeded |
| `GET /agent/tasks?status&task_type&causal_layer&cursor` | —— | 200 `{items:[AgentTaskOut], next_cursor}` | |
| `GET /agent/tasks/{id}` | —— | 200 `AgentTaskOut`（含来源 finding 与证据展开） | 404 |
| `POST /agent/tasks/{id}/approve` | `{}` | 200 `{id,status:'approved'}` | 422 invalid_state_transition |
| `POST /agent/tasks/{id}/dismiss` | `{reason}` | 200 `{id,status:'dismissed'}` | 422 |
| `POST /agent/tasks/{id}/complete` | `{}` | 200 `{id,status:'completed'}` | 422（仅 approved/blocked 可达） |
| `POST /agent/tasks/{id}/block` | `{reason}` | 200 `{id,status:'blocked'}` | 422 |
| `POST /agent/tasks/{id}/reopen` | `{}` | 200 `{id,status:'proposed'}` | 422（仅 dismissed 可达） |

`AgentTaskOut`: `{id, task_type, status, generation_status, title, brief, finding:{id,rule_id,causal_layer,severity}, audit:{approved_by,approved_at,dismissed_reason,completed_at,reopened_at}, created_at}`。批量操作：`POST /agent/tasks/batch-approve` `{ids[]}`——逐条迁移，逐条审计，返回 per-item 结果。

## 3. Chat

| 端点 | 请求 | 响应 | 错误 |
| --- | --- | --- | --- |
| `POST /chat/sessions` | `{title?}` | 201 `{session_id}` | |
| `GET /chat/sessions?cursor` | —— | 200 会话列表 | |
| `GET /chat/sessions/{id}/messages?after_seq` | —— | 200 `{items:[MessageOut]}` | 404 |
| `POST /chat/sessions/{id}/messages` | `{content, client_request_id}`（**SSE 响应**） | SSE 事件流（§4） | 429 / 503；**仅当本轮上下文必须注入 LPV 时** 409 `head_stale` |

`MessageOut`: `{seq, role, content, claims, citations, verify_status, created_at}`。
幂等：同 `client_request_id` 重发 → 返回已持久化消息（SSE 立即 done，不重复调 LLM）。

## 4. SSE 事件（流式响应体）

```
event: message_start   data: {"message_id","session_id"}
event: delta           data: {"text"}                     （0..n 次）
event: claims          data: {"claims":[...],"verify_status"}
event: done            data: {"seq","verify_status"}
event: error           data: {"code","message"}            （终止流）
event: heartbeat       data: {}                            （每 15s）
```

## 5. 规则配置

| 端点 | 请求 | 响应 | 错误 |
| --- | --- | --- | --- |
| `GET /diagnosis/rule-configs` | —— | 200 `{items:[{id,version,status,config_hash,published_at,created_at}], published_version}` | |
| `GET /diagnosis/rule-configs/{id}` | —— | 200 `{...meta, config_json}` | 404 |
| `POST /diagnosis/rule-configs` | `{config_json}` | 201 `{id,version,status:'draft'}` | 422 schema 校验失败 |
| `POST /diagnosis/rule-configs/{id}/publish` | `{}` | 200 `{id,status:'published'}`（同事务将旧 `published` 置 `superseded`；**站点行锁 `SELECT ... FOR UPDATE` 串行化**） | 409 `config_publish_conflict`（并发发布冲突）；422 已发布/已废止 |

## 6. 端点限流（冻结）

LLM 额度之外的 API 层速率限制（沿一期 `login_throttle` 的 Redis 计数模式；**与 LLM 额度解耦**——LLM 额度以 PG 为准，本层 Redis 不可用时不得误拒 LLM 调用）：

| 端点组 | 限制 | 超限响应 |
| --- | --- | --- |
| `POST /diagnosis/runs`（触发诊断） | 每站点 10 次/小时（另有「一站一在途 run」409 约束） | 429 `rate_limited` + `retry_after_seconds` |
| `POST /chat/sessions/*/messages` | 每用户 30 次/分钟 | 429 `rate_limited` |
| 审批类（approve/dismiss/complete/block/reopen） | 每用户 60 次/分钟 | 429 `rate_limited` |
| `POST /diagnosis/rule-configs`（新建/发布） | 每站点 20 次/小时 | 429 `rate_limited` |
| 其余 GET | 沿一期默认（无额外限制） | —— |

键名：`rate:{scope}:{id}:{window}`；窗口按服务器 UTC 分钟/小时桶（限流为保护性措施，不随站点时区）。

## 7. 一致性要求

- 所有响应体含 `site_id`；跨站访问一律 404（语义沿一期）。
- 分页 cursor 语义沿一期约定；排序键：runs/tasks 按 created_at desc，messages 按 seq asc。
- 本契约与 `DATA_DICTIONARY_PHASE2.md`、`AGENT_TASK_CONTRACT.md`、`CHAT_CONTEXT_CONTRACT.md`、`LLM_PROVIDER_CONTRACT.md` 交叉评审一致后方可冻结。
