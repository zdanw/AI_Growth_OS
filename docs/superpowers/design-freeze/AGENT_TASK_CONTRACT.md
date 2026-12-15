# AGENT_TASK_CONTRACT（M0 权威 · 二期）

**日期：** 2026-12-09  
**状态：** **已冻结** v0.2（2026-12-09）  
**评审记录：** 2026-12-09 — 用户授权交叉审查通过（接入对齐 + 生产级收敛方案 A）；阻塞项已关闭（egress 矩阵 47、R1 快照字段名、API rate_limit fail-open、路径 `/api/v1`、诊断分级门禁）。  
**配套：** 主 Spec §4.2/§5；字典增量 `DATA_DICTIONARY_PHASE2.md`（agent_tasks 表 + 组合 CHECK）

## 1. 定位与产品语义红线

Agent = **建议与审批编排系统**。AI 负责提出（生成建议），人类负责批准、执行（站外/站内人工操作）与完成确认。系统内**不存在**任何「AI 输出直接写站点业务表」的代码路径；产品文案、API 描述、UI 均不得暗示自主执行能力。`completed` 的唯一语义是「用户确认已人工完成」。

**全局禁令（验收时代码检索证明）：** 不存在将 `agent_tasks` 内容应用到 `site_config_versions` / `business_profiles` / `money_pages` / `identity_rule_versions` / `url_relation_versions` / `gsc_*` / `ga4_*` / `crawl_*` 的任何写入路径。

## 2. 任务类型枚举

| task_type | 含义 | brief 必含字段 |
| --- | --- | --- |
| `suggestion_brief` | 单条 finding 的建议说明（做什么、为什么、依据） | evidence（自动填充）、action_steps、risk_notes、**user_experience_field（留空给用户）** |
| `content_update_plan` | 内容更新计划（页面、目标意图、需补充的真实信息） | 同上 + target_query、page_url |
| `observation_checklist` | 观察/排查清单（如收录排查、竞品观察） | 同上 + checklist_items[] |

同一 finding 同一 task_type 仅允许**一条有效未完成建议**：部分唯一索引 `UK (site_id, finding_id, task_type) WHERE status IN ('proposed','approved','blocked')`。

## 3. 生成生命周期（与人工任务二分）

| generation_status | 进入条件 | 退出 |
| --- | --- | --- |
| `pending` | 生成请求受理 | → running |
| `running` | LLM 调用开始（purpose=suggestion，独立限额计数） | → succeeded / failed |
| `succeeded` | brief 生成且通过模板校验（无编造数据字段） | 任务行 status 由 NULL → proposed |
| `failed` | LLM 失败/限额/超时（generation_error 落原因） | 可重试（generation_attempts+1）→ running；**不产生人工任务终态，不污染任务完成率统计** |

## 4. 人工任务状态机（冻结迁移表）

| 状态 | 含义 |
| --- | --- |
| `proposed` | 建议已生成待处理 |
| `approved` | 用户批准建议方案 |
| `blocked` | 已批准但暂无法推进（人工处理状态，须填 blocked_reason） |
| `dismissed` | 用户拒绝建议（须填 dismissed_reason） |
| `completed` | **用户确认已人工完成**（终态） |

### 4.1 合法迁移（仅下列迁移放行，其余 422）

```
proposed  → approved | dismissed
approved  → completed | blocked | dismissed
blocked   → completed | approved | dismissed
dismissed → proposed        （唯一 reopen 路径，审计记 reopened_by/at）
completed → （终态，不可迁移）
```

## 5. 状态组合合法性（数据库强制，非仅 API 层）

- 任务行存在且 `status IS NOT NULL` ⇔ `generation_status='succeeded'`（CHECK 约束）；
- `generation_status ∈ (pending, running, failed)` 时 `status` 必须为 NULL；
- 非法组合示例（必须被 CHECK/触发器阻断）：生成 failed 却存在 approved 任务；running 却为 proposed。

## 6. 审计要求

- 状态迁移权威审计落一期 `audit_events`（actor/时间/迁移/reason）；`agent_tasks` 冗余 `approved_by/approved_at/dismissed_reason/completed_at/blocked_reason/reopened_at` 便于查询。
- **批量审批/拒绝必须逐条写审计**（每任务一条事件，禁止批量合并为一条）。
- 生成重试、编排骨牌（见 §7）均写审计。

## 7. Manager 编排（与诊断解耦）

- 触发：诊断 run 终态 complete 后**独立异步触发**；编排失败独立重试（幂等：同 run_id 同批次仅产出一次清单，按批次指纹去重）；失败不影响 run 终态。
- 职责：findings 按因果链排序 → 按 finding_identity 跨规则去重合并（同页面同问题合并展示）→ 产出优先级任务清单草稿（全部 proposed，待人工批准）。
- **禁止**：否决/修改 findings 内容；跳过审批直接置 approved。

### 7.1 建议生成双入口优先级（冻结）

| 入口 | 用途 | 幂等 |
| --- | --- | --- |
| `POST /diagnosis/findings/{id}/suggestion` | 用户对**单条** finding 显式生成 | 同 finding+task_type 部分唯一索引；已有有效未完成任务 → 409 |
| Manager 编排骨牌 | run complete 后**批量**为高优先级 findings 生成草稿 | 同 `(site_id, run_id)` 批次指纹；已由人工入口生成的 finding **跳过**，不覆盖、不重复 |

人工单条入口优先于编排骨牌；编排不得重置已 `approved`/`completed`/`dismissed`/`blocked` 的任务。

## 8. 与 Chat 的边界

Chat 可**读取** agent_tasks 用于上下文，但**禁止**创建/迁移任务。
