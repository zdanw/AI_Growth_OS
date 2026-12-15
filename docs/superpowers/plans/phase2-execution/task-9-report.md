### Task 9 报告：Chat 会话 API + SSE（结构化 claims）

**日期：** 2026-12-11
**状态：** DONE（15/15 passed；全量回归见文末）

## 交付物

| 文件 | 内容 |
| --- | --- |
| `apps/api/app/api/routes_chat.py` | 4 端点（sessions CRUD + POST messages SSE）+ 幂等协议 + LPV 门禁 + 错误映射 |
| `apps/api/app/services/chat_context.py` | 上下文装配器（白名单区块、token 预算裁剪、context_fingerprint、LPV 依赖分类） |
| `apps/api/app/llm/prompts.py` | 冻结 §5 system prompt（支持/不支持清单、拒答话术、语言跟随、不可信内容包裹） |
| `apps/api/app/services/chat_verify.py` | claims 解析 + JSON Schema 校验 + **stub 校验器（恒 unverified，T10 替换）** |
| `apps/api/app/api/rate_limit.py` | 共享限流助手（Redis fail-open，`rate:{scope}:{id}:{window}` UTC 桶） |
| `apps/api/app/api/deps.py` | 增量 `get_llm_provider`（PG 权威账本 + DB audit sink + Redis best-effort） |
| `apps/api/tests/test_chat_api.py` | 15 个测试（PG 集成 + 单元） |

## 冻结契约对照

- **SSE 协议（§4）**：`message_start → delta(0..n) → claims → done` 序列测试通过；payload 键逐一断言（含 `site_id` 注入，OPENAPI §7）
- **幂等协议（§4 mapping 1–5）**：`logical_request_id` 与 user 占位行同事务持久化；同 `client_request_id` 重发重放完整事件序列且 Provider 调用数为 1；assistant 行只带 `logical_request_id`（部分 UK 归 user 行，避免同 ID 撞 `(site_id, session_id, client_request_id)` 索引——实现中曾踩此坑，已修）
- **LPV fresh 门禁（§5）**：head stale + LPV 依赖问题 → 409 `head_stale`；GSC/coverage 类不受影响且 LPV 区块不注入（测试断言 Provider 收到的消息无 `[LPV 主榜]`）
- **错误映射（OPENAPI 通用错误表）**：`llm_quota_exceeded` 429（body 含上海时区 `reset_at`）、`llm_unavailable` 503、`rate_limited` 429（含 `retry_after_seconds`）、`context_too_large` 422、跨站 404
- **限流（§6）**：30 次/分钟/用户，Redis fail-open（不可用不误拒）；超限与其他用户隔离均测试
- **Prompt 契约（§5）**：4 条冻结要点 + 支持问题类型 6 项 + 不支持 4 项 + 固定拒答话术落地；findings evidence（可能引用 crawl 文本）经不可信包裹注入

## verify_status 语义（T9 边界）

- 解析失败 / claims 存在 → `unverified`（stub 恒判，T10 实现真实复算）
- 结构化 JSON 且 claims=[]（数据不足格式，§3.2 受支持）→ `None`（无徽标）
- T9 **不**产出 `verified`——无复算能力不得宣称可信

## 已知限制（诚实记录）

1. **SSE 为重放式流**：Provider `complete()` 整段返回，delta 为切片重放；阻塞式 LLM 调用期间无法发 heartbeat（事件间隙时钟检测已实现，测试经 clock 注入）。真实流式需 Provider 层 SSE 支持（未在 T9 范围）。
2. **崩溃恢复重试的指纹漂移**：占位行已存但 assistant 未落库时（LLM 调用后崩溃），重试重装配上下文，若 LPV/findings/历史已变 → Provider 指纹不匹配 → 409 `llm_request_conflict`，需按契约用新 `client_request_id`。落地存储完整装配消息可根治，本期不做。
3. **LPV 依赖分类为确定性关键词**（主榜/价值/LPV/排名/页面价值/掉榜/上榜）：假阴性（LPV 问题未识别）降级为数据不足回答，T10 claims 校验兜底；不引入模型侧意图分类。

## 环境事件（影响本地验证）

- Docker Desktop 引擎崩溃循环复发：`wsl --shutdown` + 重启修复成功
- data-platform-postgres 容器占 5432 端口且认证不同 → 停用（恢复原状），启用仓库 compose 栈 `seo-postgres-1`（postgres:postgres）+ `seo-redis-1`，补建 `website_intelligence_test` 库

## 测试证据

```
pytest tests/test_chat_api.py -q
→ 15 passed in 49.49s（含 PG 集成 12 个）
```

全量回归结果见 LEDGER 补记。
