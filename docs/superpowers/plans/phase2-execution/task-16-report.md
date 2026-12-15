# Task 16 Report — AssistantPage + 收口

**日期：** 2026-12-12 · **分支：** SEO_Growth · **计划依据：** 主计划 L313–L319；CHAT_CONTEXT_CONTRACT §SSE/反编造；AGENT_TASK_CONTRACT

## 前端交付

1. [AssistantPage.tsx](../../apps/web/src/pages/AssistantPage.tsx)
   - 会话列表（缓存 key `chat-sessions:{siteId}`）+ 新建会话 + 历史消息（`chat-messages:{siteId}:{sessionId}`）
   - SSE 流式渲染：`message_start → delta* → claims → done`，`error` 事件映射（`llm_quota_exceeded` → 限额文案；其余 → 服务不可用），heartbeat no-op
   - **claims 徽标**：`verified` 绿色「已校验（N 条数据断言）」；`unverified` 红色徽标 + **显著警告**「包含未经证据校验的数据断言，请勿直接作为决策依据」
   - 数据不足态：模型输出即回答内容（不伪造徽标）；空 claims 不渲染徽标
   - 发送体：`content + client_request_id`（UUID，jsdom 回退生成器），幂等键沿 T9 语义
2. [sseChat.ts](../../apps/web/src/lib/sseChat.ts)：SSE 块解析（纯函数可单测）+ fetch 流式消费（AbortSignal 就绪）
3. 路由 `/assistant` + 导航；i18n zh-CN/en；样式

## 测试

- [AssistantPage.test.tsx](../../apps/web/src/pages/AssistantPage.test.tsx)（7 passed）：
  - 会话/历史渲染 + **unverified 显著提示**
  - SSE 流式：增量文本渲染、claims verified 徽标、发送体（content + client_request_id）校验
  - SSE error 事件 → 限额文案
  - ClaimsBadges verified/空 claims 分支
- [sseChat.ts] 解析单测（含非事件块返回 null）

## 手工验收清单（T16 交付物）

- 新增 [docs/qa/manual-ai-checklist.md](../../../docs/qa/manual-ai-checklist.md)：A 诊断 / B 建议审批链 / C Manager 编排 / D Chat 反编造与限额降级 / E 成本治理与安全 五节人工核对项 + 最小验收夹具说明
- [docs/qa/manual-deferral-template.md](../../../docs/qa/manual-deferral-template.md) 增量：二期 AI 闭环 / Chat 反编造限额降级两项正式延期单

## 收口

- 后端全量回归：**404 passed, 0 failed**（`pytest-m4-full.log`，17 分钟；含 M1–M4 全部模块）
- `npm run build` 通过；web vitest 34 passed
- 遗留（如实）：真实站点人工验收（manual-ai-checklist）尚未执行——需真实 DeepSeek Key 与站点数据，属手工验收范围；如无法即时执行须走正式延期单

## 二期红线终检

- AI 零站点写入：routes_agent/route_diagnosis 全部检索确认，无 agent_tasks/chat 内容写站点业务表代码路径
- completed 语义：仅人工确认触达；批量审批逐条审计
- 诊断引擎零 LLM 调用：方案 A 保持
