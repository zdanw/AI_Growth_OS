# DATA_DICTIONARY_PHASE2（M0 权威 · 二期增量）

**日期：** 2026-12-04  
**状态：** 草案 v0.1（M0 评审中，**未冻结**）  
**性质：** 一期 `DATA_DICTIONARY.md` **零修改**；本文为 append-only 增量（7 张新表）。字段级定义以本文为准；实现 PR 偏离本文 → 拒绝。

**通用约定：** 沿用一期（uuid PK 由 gen_random_uuid()；时间戳 timestamptz；状态列 CHECK 枚举；外键显式 ON DELETE）。时区语义沿一期（站点本地日）。

## 1. `llm_usage_events`

append-only：触发器禁止 UPDATE/DELETE。

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK |
| site_id | uuid | no | | FK sites ON DELETE CASCADE；idx |
| purpose | text | no | | CHECK in (chat, suggestion)——诊断引擎不调用 LLM（第六轮评审方案 A） |
| logical_request_id | uuid | no | | 一次业务层调用；idx |
| provider_attempt_id | uuid | no | | UK：一次物理请求 |
| attempt_no | int | no | 1 | 1..3 |
| model | text | no | | 如 deepseek-chat |
| prompt_tokens / completion_tokens / total_tokens | int | yes | null | 未知（unknown）时 null |
| cost | numeric(12,6) | yes | null | unknown 记 0 并标待对账 |
| currency | text | yes | null | |
| pricing_version | text | no | | 定价版本 |
| prompt_version | text | yes | null | 模板版本 |
| duration_ms | int | yes | null | |
| status | text | no | | CHECK in (ok, failed, unknown) |
| error_code | text | yes | null | |
| created_at | timestamptz | no | now() | |

**Idx:** (site_id, purpose, created_at)；(logical_request_id)。**UK:** provider_attempt_id。

## 2. `diagnosis_rule_config_versions`

**不可变语义（区分两个概念）：** ①**配置内容不可变**——`site_id/version/config_json/config_hash/created_by/created_at` 创建后禁止修改（UPDATE 一律拒绝）；②**发布状态可迁移**——仅 `status` 列允许迁移，且只允许 `draft → published → superseded`。触发器按**列白名单**强制（见 §8）。

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK |
| site_id | uuid | no | | FK sites CASCADE |
| version | int | no | | 站点内递增 |
| config_json | jsonb | no | | 规则配置（见 AI_DIAGNOSIS_RULES §1.2） |
| config_hash | text | no | | sha256(config_json) |
| status | text | no | 'draft' | CHECK in (draft, published, superseded) |
| created_by | uuid | yes | null | FK users SET NULL |
| created_at / published_at | timestamptz | no / yes | now() / null | |

**UK:** (site_id, version)；**部分唯一索引:** (site_id) WHERE status='published'（每站点至多一个 published）；**UK (site_id, id)**（支撑 runs/findings 的同站复合 FK）。

**发布切换机制（闭环）：** 新版本 publish 时**在同一事务中**：`SELECT id FROM sites WHERE id = :site_id FOR UPDATE`（**站点行锁**串行化同站并发发布——site_id 为 UUID，不适用 bigint 参数的 advisory lock）→ 旧 `published` 置 `superseded`（不可再切回）→ 新版本 draft→published → 提交。**发布失败整体回滚，旧 published 保持有效**（不变量由事务原子性保证，非事后修复）。

**并发发布协议（冻结）：**
1. 同站两个 draft 并发 publish：站点行锁串行化，后到者在前者提交后获得锁执行，将前者置 superseded（合法）；
2. 部分唯一索引冲突（理论上被锁避免）→ 服务层捕获映射为 **409 `config_publish_conflict`**，不得暴露原始数据库异常；
3. publish 与新建 draft 互不阻塞（仅 publish 之间互斥）。

## 3. `diagnosis_runs`

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK；**UK (site_id, id)**（支撑复合 FK） |
| site_id | uuid | no | | FK sites CASCADE |
| status | text | no | 'queued' | CHECK in (queued, running, complete, failed) |
| triggered_by | text | no | 'manual' | CHECK in (manual)；定时为 P1 扩展 |
| created_by | uuid | yes | null | FK users SET NULL |
| evidence_snapshot_json | jsonb | yes | null | **write-once（触发器见 §8）** |
| input_fingerprint | text | yes | null | 快照指纹 |
| page_value_snapshot_id | uuid | yes | null | FK page_value_snapshots SET NULL |
| config_version_id | uuid | no | | **复合 FK (site_id, config_version_id) → diagnosis_rule_config_versions(site_id, id) RESTRICT**（同站归属数据库级保证） |
| ruleset_version | text | no | | 代码语义版本 |
| payload_version | int | no | 1 | 快照 schema 版本 |
| lease_owner | text | yes | null | worker 标识 |
| lease_token | uuid | yes | null | fencing 令牌 |
| lease_until | timestamptz | yes | null | |
| attempt_count / max_attempts | int | no | 0 / 3 | |
| next_attempt_at | timestamptz | yes | null | 退避恢复 |
| last_error | text | yes | null | |
| started_at / completed_at | timestamptz | yes | null | |
| created_at | timestamptz | no | now() | |

**Idx:** (site_id, status, next_attempt_at)。

## 4. `diagnosis_findings`

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK；**UK (site_id, id)**（支撑复合 FK） |
| run_id | uuid | no | | **复合 FK (site_id, run_id) → diagnosis_runs(site_id, id) ON DELETE CASCADE**（数据库级阻断跨站） |
| site_id | uuid | no | | FK sites CASCADE |
| finding_identity_hash | text | no | | sha256(site+rule+page/query+scope) |
| rule_id | text | no | | 如 R2-CTR-001 |
| causal_layer | int | no | | CHECK 1..6 |
| severity | text | no | | CHECK in (low, medium, high) |
| title / detail | text | no | | **风险信号措辞** |
| evidence | jsonb | no | | 快照内定位引用（含数值与统计区间） |
| status | text | no | 'open' | CHECK in (open, acknowledged, dismissed, blocked, insufficient_data, superseded) |
| blocked_reason | text | yes | null | blocked 时必填（CHECK） |
| rule_config_version_id | uuid | no | | **复合 FK (site_id, rule_config_version_id) → diagnosis_rule_config_versions(site_id, id) RESTRICT**（同站归属） |
| ruleset_version | text | no | | |
| rule_disabled | bool | no | false | 规则禁用后历史项标注 |
| superseded_by_run_id | uuid | yes | null | **复合 FK (site_id, superseded_by_run_id) → diagnosis_runs(site_id, id) ON DELETE SET NULL (superseded_by_run_id)**（PostgreSQL 15+ 列列表语法：删除 run 时仅将本列置 NULL，不触碰 NOT NULL 的 site_id） |
| created_at | timestamptz | no | now() | |

**UK:** (run_id, finding_identity_hash)。**Idx:** (site_id, status, causal_layer)。

## 5. `chat_sessions` / `chat_messages`

**chat_sessions:**

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK；**UK (site_id, id)** |
| site_id | uuid | no | FK sites CASCADE |
| user_id | uuid | no | FK users CASCADE |
| title | text | yes | null |
| created_at / last_message_at | timestamptz | no / yes | |

**chat_messages:**

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| session_id | uuid | no | **复合 FK (site_id, session_id) → chat_sessions(site_id, id) CASCADE** |
| site_id | uuid | no | FK sites CASCADE |
| seq | int | no | 会话内单调递增；**UK (session_id, seq)** |
| role | text | no | CHECK in (user, assistant) |
| content | text | yes | null（assistant 可仅 claims） |
| claims_json | jsonb | yes | null |
| citations | jsonb | yes | null |
| verify_status | text | yes | null；CHECK in (verified, partial, unverified) |
| context_fingerprint | text | yes | null |
| client_request_id | uuid | yes | null | **复合唯一 (site_id, session_id, client_request_id)（幂等键，作用域=站点×会话）** |
| llm_logical_request_id | uuid | yes | null |
| created_at | timestamptz | no | now() |

## 6. `agent_tasks`

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK |
| finding_id | uuid | no | | **复合 FK (site_id, finding_id) → diagnosis_findings(site_id, id) CASCADE** |
| site_id | uuid | no | | FK sites CASCADE |
| task_type | text | no | | CHECK in (suggestion_brief, content_update_plan, observation_checklist) |
| title | text | no | | |
| brief_json | jsonb | no | | 含 evidence/user_experience_field（留空） |
| generation_status | text | no | 'pending' | CHECK in (pending, running, succeeded, failed) |
| generation_error | text | yes | null | |
| generation_attempts | int | no | 0 | |
| status | text | yes | null | CHECK in (proposed, approved, completed, dismissed, blocked)；见 §7 组合 CHECK |
| approved_by / approved_at | uuid/timestamptz | yes | null | FK users SET NULL |
| dismissed_reason | text | yes | null | dismissed 时必填（CHECK） |
| blocked_reason | text | yes | null | blocked 时必填（CHECK） |
| completed_at | timestamptz | yes | null | |
| reopened_by / reopened_at | uuid/timestamptz | yes | null | |
| created_at | timestamptz | no | now() | |

**部分唯一索引:** (site_id, finding_id, task_type) WHERE status IN ('proposed','approved','blocked')。**Idx:** (site_id, status, task_type)。

## 7. 组合合法性 CHECK（数据库强制）

```sql
-- agent_tasks：生成状态与人工任务二分
CHECK (
  (status IS NULL AND generation_status IN ('pending','running','failed'))
  OR (status IS NOT NULL AND generation_status = 'succeeded')
)
-- blocked_reason / dismissed_reason 非空条件 CHECK 同理
```

## 8. 触发器契约（迁移内创建）

| 触发器 | 表 | 规则 |
| --- | --- | --- |
| trg_llm_usage_append_only | llm_usage_events | UPDATE/DELETE → RAISE EXCEPTION |
| trg_rule_config_publish_switch | diagnosis_rule_config_versions | **列白名单**：仅允许 UPDATE `status`（+published_at），且仅放行 `draft→published` 与 `published→superseded`；任何其他列的 UPDATE 或其他迁移 → EXCEPTION；DELETE 禁止 |
| trg_runs_snapshot_write_once | diagnosis_runs | `OLD.evidence_snapshot_json IS NULL AND NEW IS NOT NULL` 才放行该列变更；其余 UPDATE 该列 → EXCEPTION（**任何状态下禁止覆盖/清空**） |
| trg_agent_tasks_combo | agent_tasks | 强制 §7 组合与状态迁移合法性（服务层校验之外的第二道防线） |
| trg_findings_immutable | diagnosis_findings | run 终态后 findings 禁止 UPDATE/DELETE（用户状态变更 acknowledged/dismissed 除外，按列白名单） |

## 9. 审计事件契约（复用一期 `audit_events`）

一期 `audit_events` 结构：`site_id_historical`（**无 FK、不随站点删除**）、`actor_user_id`、`action`（text）、`payload`（jsonb）、`created_at`。二期**不新建审计表**，只冻结 action 命名与 payload 必填字段：

| action | 触发 | payload 必填字段 |
| --- | --- | --- |
| `diagnosis.run.created` / `.completed` / `.failed` | 诊断生命周期 | `run_id, ruleset_version, rule_config_version, data_through_date, finding_count` |
| `diagnosis.finding.status_changed` | 用户改 finding 状态 | `finding_id, from, to, actor_user_id, reason?` |
| `diagnosis.config.created` / `.published` | 规则配置 | `config_version_id, version, config_hash, superseded_config_version_id?` |
| `agent.task.generated` | 建议生成成功 | `task_id, finding_id, generation_status, logical_request_id` |
| `agent.task.approved` / `.dismissed` / `.completed` / `.blocked` / `.reopened` | 人工任务迁移 | `task_id, from, to, actor_user_id, reason?`（批量审批逐条一行） |
| `chat.session.created` / `chat.message.persisted` | Chat | `session_id, message_id, verify_status, logical_request_id` |
| `llm.degraded` / `llm.quota_rejected` / `llm.outbound_blocked` | LLM 治理 | `purpose, logical_request_id, reason, status` |

规则：
1. 所有状态迁移必须**同事务**写审计（审计失败 = 迁移失败回滚）；
2. `site_id_historical` 写入当前 site_id，站点删除后审计行保留（一期语义）；
3. 批量操作逐条留痕，不得合并为单行；
4. action 命名新增须回 M0 评审（避免命名漂移）。
