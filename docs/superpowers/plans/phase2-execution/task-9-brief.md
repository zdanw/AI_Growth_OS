### Task 9: Chat 会话 API + SSE（结构化 claims）

**目标：** 会话/消息 CRUD + 流式问答；上下文装配器按 `CHAT_CONTEXT_CONTRACT.md`（站点摘要 + Top LPV 快照行 + 相关 findings），token 预算裁剪；模型输出结构化 claims JSON + answer；`chat_messages` 落 claims、citations 与装配指纹；SSE 协议对照冻结契约；`client_request_id` 幂等占位协议（§4 冻结映射）。
**不做：** 服务端 claims 复算（T10）；写操作工具；真实 LLM 流式（Provider `complete()` 为整段返回，delta 为重放切片——报告中记为已知限制）。

**Files:** `apps/api/app/api/routes_chat.py`, `apps/api/app/services/chat_context.py`, `apps/api/app/llm/prompts.py`, `apps/api/app/api/rate_limit.py`, `apps/api/app/api/deps.py`（增量：`get_llm_provider`）, `apps/api/tests/test_chat_api.py`
**依赖：** T3+T1
- [ ] SSE 事件协议对照冻结契约测试；claims JSON Schema 校验；限额超限 → 明确 4xx
- [ ] 验收：Chat 明确支持的问题类型清单落地；LPV 数据断言经 freshness 检查（409 仅限 LPV 依赖路径）

---

## 权威规格（冻结契约摘录 → 实现决策）

1. **端点（OPENAPI_PHASE2 §3，前缀 `/api/v1/sites/{site_id}`）**
   - `POST /chat/sessions` `{title?}` → 201 `{session_id}`
   - `GET /chat/sessions?cursor` → 会话列表（created_at desc，cursor 沿一期语义）
   - `GET /chat/sessions/{session_id}/messages?after_seq` → `{items:[MessageOut]}`，seq asc；404
   - `POST /chat/sessions/{session_id}/messages` `{content, client_request_id}` → **SSE 流**
   - 跨站访问一律 404；所有响应体含 `site_id`（SSE 经 message_start/done data）

2. **SSE 事件（冻结 §4）**：`message_start {message_id, session_id}` → `delta {text}`(0..n) → `claims {claims:[...], verify_status}` → `done {seq, verify_status}`；`error {code, message}` 终止流；`heartbeat {}` 事件间隔≥15s 时插入。
   - 预流失败走 HTTP 状态：429 `llm_quota_exceeded`（含 `reset_at` 上海时区）/ 503 `llm_unavailable` / 409 `llm_request_in_progress` / 409 `head_stale` / 429 `rate_limited`
   - 幂等重放：同 `client_request_id` 且 assistant 已持久化 → 重放完整事件序列，**不调 LLM**

3. **幂等协议（冻结 §4 client_request_id → logical_request_id）**
   - 首次请求：生成 `logical_request_id`，与 user message 占位行**同事务**提交（复合唯一索引 `(site_id, session_id, client_request_id)` 兜底）
   - UK 冲突 → 读取已存在行复用其 `logical_request_id`；assistant 已存在 → 幂等重放；不存在 → 调 Provider（duplicate → `llm_request_in_progress`/复用结果）
   - 业务层重试 = 新 `client_request_id`（契约明示）；崩溃恢复重试的上下文指纹漂移风险记录在报告

4. **上下文装配（冻结 §2）**：白名单区块 = 系统指令(≤800) + 站点摘要(≤300) + LPV Top20(≤1200) + findings(≤10, ≤1500) + 历史6轮(≤2000) + 当前消息(≤4000)，合计 9800；裁剪顺序：历史 → findings → LPV；`context_fingerprint` 落 assistant 消息
   - **LPV fresh 门禁（冻结 §5）**：head stale 时 LPV 区块不可注入；LPV 依赖问题（确定性关键词分类：主榜/价值/LPV/排名/页面价值）→ 409 `head_stale`；GSC/coverage 类不受影响（无 LPV 区块继续）
   - findings 的 evidence 字段（可能引用 crawl 文本）按不可信内容包裹（§5 injection 防护）

5. **Prompt 契约（冻结 §5）**：`app/llm/prompts.py` 构建 system prompt，含 4 条冻结要点 + 支持问题类型清单 + 不支持清单 + 固定拒答话术「该问题超出我的数据范围」+ 回答语言跟随提问声明

6. **claims 解析与 Schema 校验（T9 范围）**
   - 模型输出须为 `{"claims":[...], "answer":"..."}` JSON；解析失败 → answer=原文、claims=[]、verify_status=`unverified`
   - Schema：claim 必须 str、value 为 number|None、unit 为 str|None、evidence_refs 为 list（每项含 source/table/row_ref/metric）；非法 claim 丢弃
   - **T9 不复算数值**：`verify_status` 由 stub（`chat_verify.py` 占位，T10 替换）恒返回 `unverified`——T9 不得声称 verified

7. **限流（OPENAPI §6）**：POST messages 每用户 30 次/分钟，键 `rate:{scope}:{id}:{window}`，UTC 分钟桶；Redis fail-open（不可用不得误拒）

8. **Provider 装配（deps.get_llm_provider）**：`DeepSeekLLMProvider` + `PostgresReservationLedger`/`PostgresUsageSink`（settings DB）+ Redis client（fail-safe）+ DB audit sink（独立短事务写 audit_events）；测试经 `app.dependency_overrides` 注入 stub

## 纪律

1. TDD；禁止 commit；不做 claims 复算/建议生成/审批（T10–T12）
2. 勾选计划 T9；报告 `docs/superpowers/plans/phase2-execution/task-9-report.md`
3. PG 测试沿 `test_diagnosis_job` fixture 模式；Provider 一律 stub，不出网
