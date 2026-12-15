# Phase 2 Acceptance Review（T0–T16 / M0–M4）

**Date:** 2026-12-15  
**Branch:** `SEO_Growth`（ahead of remote；实现已按方案 A 分 9 commit 入库）  
**Reviewer mode:** 自动化验收 + 红线静态核对 + **手工冒烟（2026-12-15 服务已启动）**  
**Plan:** `docs/superpowers/plans/2026-12-04-phase2-ai-growth-engine.md` v1.16

---

## Verdict

### **二期总体：`CONDITIONAL PASS`（有条件通过，手工主路径已通）**

| 门禁 | 裁决 | 依据 |
| --- | --- | --- |
| **M0** | **PASS** | 冻结包已评审；commit `c0a2979` |
| **M1** | **CONDITIONAL PASS** | PG 套件全绿（含 C14）；`PostgresUsageSink` 已接线；缺专项集成测试 |
| **M2** | **PASS** | 规则/引擎/证据复算夹具全绿 |
| **M3** | **PASS（手工主路径）** | 夹具站审批链 + Chat SSE/数据不足明示已通；部分限额/降级/unverified 徽标真机未穷尽 |
| **M4** | **PASS（手工主路径）** | 诊断→编排→审批→完成 + Diagnosis/Assistant UI 可见；部分 E 项待补 |

**仍建议补齐（不阻塞主路径签收）：** 限额耗尽 429、错误 Key 降级、`unverified` 显著警告真机、手工入口 LLM suggestion 的 `purpose=suggestion` 用量行、审计 action 拼写修复（见 §6）。

---

## 1. Fresh automated evidence（2026-12-15）

### 1.1 API — phase2 测试（逐文件，`TEST_DATABASE_URL=…:5432/website_intelligence_test`，`REQUIRE_POSTGRES=1`）

环境：`Ai_growth_os` Python；Postgres/Redis Docker healthy（5432/6379）。  
说明：默认迁移测试会把未设置的 `TEST_DATABASE_URL` 指到 **5433**（本机未开）→ 大批 skip；本次显式指向 **5432 测试库**。整包一次性跑曾卡住，**逐文件重跑全部 exit 0**。

| File | Result |
| --- | --- |
| `test_llm_provider.py` | **22 passed**（含 `test_c14_pg_advisory_lock_last_slot_race`） |
| `test_migrations_phase2.py` | **13 passed** |
| `test_evidence_builder.py` | **18 passed** |
| `test_diagnosis_job.py` | **11 passed** |
| `test_diagnosis_engine.py` | **7 passed** |
| `test_rules_tech.py` | **24 passed** |
| `test_rules_keywords.py` | **13 passed** |
| `test_rules_content.py` | **13 passed** |
| `test_chat_api.py` | **16 passed** |
| `test_chat_verify.py` | **11 passed** |
| `test_suggestion_generation.py` | **11 passed** |
| `test_agent_approval.py` | **12 passed** |
| `test_agent_api.py` | **8 passed** |
| `test_orchestrator.py` | **7 passed** |
| `test_diagnosis_api.py` | **15 passed** |
| **合计** | **201 passed / 0 failed** |

原始汇总：`apps/api/phase2-acceptance-by-file.json`

### 1.2 Web

```text
vitest run → 9 files / 34 tests passed (含 DiagnosisPage 6 + AssistantPage 7)
npm run build → tsc -b && vite build 成功（exit 0）
```

### 1.3 红线静态核对

| 红线 | 结果 |
| --- | --- |
| 诊断引擎零 LLM | `diagnosis_engine.py` / `tasks_diagnosis.py` 无 DeepSeek/`get_llm_provider` 引用 |
| AI 零站点业务写入 | `routes_agent.py` 仅读写 `agent_tasks` + 审计；无 `page_value`/`gsc_`/`ga4_`/`crawl_` 写入路径 |
| `completed` 文案 | zh-CN `completeConfirm` =「确认已人工完成」 |
| 层 6 占位 | DiagnosisPage 测试断言 `not_implemented` 非「没有问题」 |
| unverified 显著提示 | AssistantPage 测试覆盖 |

---

## 2. Milestone checklist

### M1（T1–T4）

| 准则 | 状态 |
| --- | --- |
| LLM Provider + PG 限额 | **PASS**（含 C14 on 5432） |
| 诊断租约/fencing/恢复/幂等 | **PASS** |
| 证据版本钉住 | **PASS** |
| 空库迁移 8 表 | **PASS** |
| `llm_usage_events` Provider→`PostgresUsageSink` 集成测试 | **OPEN**（生产 `deps.get_llm_provider` 已注入 sink；测试仍多用 InMemory） |

### M2（T5–T8）

| 准则 | 状态 |
| --- | --- |
| 规则可执行规格 + 夹具 | **PASS** |
| findings 证据可复算 / 重跑 supersede | **PASS** |
| 层 6 `not_implemented` | **PASS** |

### M3（T9–T12）

| 准则 | 状态 |
| --- | --- |
| Chat 结构化 claims 服务端校验 | **PASS**（自动化） |
| Agent 审批状态机 / batch-approve / 审计 | **PASS**（自动化） |
| AI 零站点写入 | **PASS**（静态 + 契约测试） |
| 真实 Chat/审批手工 | **PENDING** |

### M4（T13–T16）

| 准则 | 状态 |
| --- | --- |
| 编排解耦 / 幂等 / 跨站 | **PASS**（自动化） |
| 诊断 run API + DiagnosisPage | **PASS** |
| AssistantPage SSE/claims 徽标 | **PASS** |
| manual-ai-checklist 交付 | **PASS**（文档在库） |
| 真实站点手工闭环 | **PENDING** |

---

## 3. Manual checklist status（2026-12-15 下午，服务已启动）

环境：API `:8000` + Web `:5173` + ARQ Worker + Postgres/Redis + DeepSeek Key。  
夹具站：`qa-ai-20261215.example`（`6ad8b699-…`）；真实站：`bebcare.com`。

| 节 | 项 | 结果 | 证据摘要 |
| --- | --- | --- | --- |
| 前置 | 五件套启动 / Key / published 配置 | **PASS** | Worker 含 diagnosis/suggestion/orchestration；夹具已 publish |
| A | 触发 + 409 `diagnosis_running` | **PASS** | bebcare 201→立即 409；run `0774de39-…` 秒级 complete |
| A | 因果链层 1→6 / 层6 not_implemented | **PASS** | 夹具 layers `1:6…6:1`；`R4-LINK-EXT` `blocked/not_implemented`；UI「层 6 · 外链（未实现）」 |
| A | 门禁 blocked / insufficient | **PASS** | bebcare blocked=6 insuff=1；UI 数据不足说明文案可见 |
| A | 证据只读 | **PASS** | `evidence_readonly` 含 fingerprint/versions |
| B | 409 `suggestion_conflict` | **PASS** | 已有有效任务再生成 → 409 |
| B | 编排产出 proposed + brief | **PASS** | 夹具 run 后 4 条 proposed；`user_experience_field=''`；`evidence` 已填 |
| B | approve→complete；非法迁移；dismiss 原因；reopen | **PASS** | 任务 `54921e83-…` approved→completed；再 complete→422；dismiss 无原因 422 / 有原因 200；reopen→proposed |
| C | 编排解耦 + 审计幂等批次 | **PASS** | run complete 后自动出任务；审计 `agent.orchestration_triggered` + `orchestration_batch` 各 1（夹具） |
| D | Chat SSE 序列 | **PASS** | `message_start → delta* → claims → done` |
| D | 数据不足明示 | **PASS** | 夹具/助手页回答含「数据不足」；空 claims |
| D | unverified 显著警告 / 限额 / 降级 | **PARTIAL** | 诱导 9999 时模型未输出数值 claims（无徽标路径）；限额/错 Key 未本轮真机 |
| E | 诊断零 LLM 用量 | **PASS** | 夹具 `purpose=diagnosis` 用量行 = 0；chat 有 `('chat','ok',2)` |
| E | suggestion 用量行 | **PARTIAL** | Manager 编排走规则模板（零 LLM）→ 无 `purpose=suggestion` 行；符合编排设计，手工 LLM 建议入口未另测 |
| E | 审批审计链 | **PASS（有缺陷）** | 有 approve/complete/reopen；**dismiss 写成 `agent.task_dismissd`（缺 e）** |

---

## 4. Residual risks / ops notes

1. **`test_migrations_phase2.py` 默认 5433**：CI/验收须显式 `TEST_DATABASE_URL`（5432 测试库）+ `REQUIRE_POSTGRES=1`。  
2. **整包并行跑偶发卡住**：逐文件可绿；建议加 timeout。  
3. **M1 usage sink 集成测试仍缺**。  
4. **审计拼写 bug**：`apply_task_transition` 用 `f"agent.task_{action}d"` → `dismiss`→`dismissd`，`block`→`blockd`（`apps/api/app/services/agent_orchestrator.py`）。

---

## 5. Recommended next actions

1. 修复审计 action 拼写（dismissed/blocked/completed 语义对齐契约）。  
2. （可选）补限额 429 / 错 Key 降级 / unverified 徽标真机；补手工 suggestion LLM 用量行。  
3. 补 `PostgresUsageSink` 集成测试；CI 固定测试库 URL。  
4. 需要时 `git push` 当前 commits + 本验收文档。

---

## 6. Findings filed during manual QA

| Severity | Finding | Location | Status |
| --- | --- | --- | --- |
| P1 | dismiss/block 审计 action 拼写错误（`dismissd`/`blockd`）；complete/reopen 也改为完整过去式 | `agent_orchestrator.py` `transition_task` | **FIXED**（2026-12-15；`test_agent_approval` 13 passed） |
