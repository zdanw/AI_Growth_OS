### Task 11 报告：诊断建议生成（finding → 建议 brief）

**日期：** 2026-12-11　**状态：** DONE（11 passed）

## 交付物

| 文件 | 内容 |
| --- | --- |
| `apps/api/app/services/agent_orchestrator.py` | 生成编排：`request_suggestion`（受理/409/failed 复用重试）、`claim_suggestion_task`（pending/failed→running 条件领取）、`run_suggestion_generation`（LLM purpose=suggestion → 模板校验 → proposed/failed） |
| `apps/api/app/api/routes_diagnosis.py` | `POST /sites/{id}/diagnosis/findings/{fid}/suggestion` → 202；入队失败 → failed 行 + 503（沿 A5 模式） |
| `apps/api/app/workers/tasks_suggestion.py` + `enqueue.py` + `settings.py` | ARQ `suggestion_job`（job id `suggestion:{task_id}` 幂等唤醒） |
| `apps/api/tests/test_suggestion_generation.py` | 11 个测试 |

## 冻结契约对照

- **§3 生成生命周期**：pending→running（领取，attempts+1）→succeeded/failed；**failed 绝不产生人工任务终态**（status 保持 NULL，测试断言）；DB CHECK + 触发器双重强制（实现中发现迁移触发器禁止 failed→pending，重试路径改为 failed→running 直迁，语义与 §3「重试 attempts+1→running」一致）
- **§7.1 双入口幂等**：active（proposed/approved/blocked）→ 409；in-flight（pending/running）→ 409；failed → 原行复用重试（不新建，attempt 历史保留）
- **brief 反编造**：`evidence` 由服务端从冻结 run 快照自动填充（`_evidence_dict`）；`user_experience_field` 服务端强制留空；模型只能产出 title/action_steps/risk_notes，模板校验失败 → `generation_error=template_invalid`
- **限额**：purpose=suggestion 独立计数（Provider 层）；quota/unavailable/egress 异常 → failed 行 + 审计，可重试
- **审计**：requested/generated/failed 三类事件，落一期 audit_events

## 决策记录

1. **logical_request_id 按次生成**（uuid4/attempt）：重试需要真实重调 LLM，若复用 task id 会命中 Provider duplicate 语义返回 failed 结果。suggestion 无重放需求，无需跨请求稳定 ID。
2. **202 响应的 generation_status 返回实际行状态**：重试场景返回 `failed`（行真实状态）而非 OPENAPI 示例的 `pending`——触发器禁止 failed→pending，返回真实状态避免虚报；fresh 场景仍为 pending。
3. 生成端点暂挂 `routes_diagnosis.py`（run 触发端点属后续任务范围）。

## 测试证据

```
pytest tests/test_suggestion_generation.py -q → 11 passed
```
覆盖：受理/冲突三态/成功模板/失败不终态/配额/模板非法/重试 attempts/并发领取/端点 202/入队失败 503。
