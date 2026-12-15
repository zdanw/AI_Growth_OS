# DATA_DICTIONARY_PHASE2（M0 权威 · 二期增量）

**日期：** 2026-12-09  
**状态：** **已冻结** v0.2（2026-12-09）——**8 张新表**；`redis_synced`；无墓碑。  
**评审记录：** 2026-12-09 — 用户授权交叉审查通过（接入对齐 + 生产级收敛方案 A）；阻塞项已关闭（egress 矩阵 47、R1 快照字段名、API rate_limit fail-open、路径 `/api/v1`、诊断分级门禁）。  
**性质：** 一期 `DATA_DICTIONARY.md` **零修改**；本文为 append-only 增量（**8 张新表**：7 业务表 + `llm_reservations` 账本）。字段级定义以本文为准；实现 PR 偏离本文 → 拒绝。

**通用约定：** 沿用一期（uuid PK 由 gen_random_uuid()；时间戳 timestamptz；状态列 CHECK 枚举；外键显式 ON DELETE）。时区语义沿一期（站点本地日）。

## 1. `llm_usage_events`

append-only：触发器禁止 UPDATE/DELETE。

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK |
| site_id | uuid | no | | FK sites ON DELETE CASCADE；idx |
| purpose | text | no | | CHECK in (chat, suggestion)——诊断引擎不调用 LLM |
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

**不可变语义：** ①配置内容不可变——`site_id/version/config_json/config_hash/created_by/created_at` 创建后禁止修改；②发布状态可迁移——仅 `status` 允许 `draft → published → superseded`。触发器按列白名单强制（见 §8）。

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

**UK:** (site_id, version)；**部分唯一索引:** (site_id) WHERE status='published'；**UK (site_id, id)**。

**发布切换：** 同一事务内 `SELECT id FROM sites WHERE id=:site_id FOR UPDATE` → 旧 published→superseded → 新 draft→published；失败整事务回滚。冲突映射 **409 `config_publish_conflict`**。

## 3. `diagnosis_runs`

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK；**UK (site_id, id)** |
| site_id | uuid | no | | FK sites CASCADE |
| status | text | no | 'queued' | CHECK in (queued, running, complete, failed) |
| triggered_by | text | no | 'manual' | CHECK in (manual)；定时为 P1 |
| created_by | uuid | yes | null | FK users SET NULL |
| evidence_snapshot_json | jsonb | yes | null | **write-once（§8）** |
| input_fingerprint | text | yes | null | |
| page_value_snapshot_id | uuid | yes | null | FK page_value_snapshots SET NULL |
| config_version_id | uuid | no | | 复合 FK (site_id, config_version_id) → diagnosis_rule_config_versions RESTRICT |
| ruleset_version | text | no | | |
| payload_version | int | no | 1 | |
| lease_owner | text | yes | null | |
| lease_token | uuid | yes | null | |
| lease_until | timestamptz | yes | null | |
| attempt_count / max_attempts | int | no | 0 / 3 | |
| next_attempt_at | timestamptz | yes | null | |
| last_error | text | yes | null | |
| started_at / completed_at | timestamptz | yes | null | |
| created_at | timestamptz | no | now() | |

**Idx:** (site_id, status, next_attempt_at)。

## 4. `diagnosis_findings`

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK；**UK (site_id, id)** |
| run_id | uuid | no | | 复合 FK (site_id, run_id) → diagnosis_runs CASCADE |
| site_id | uuid | no | | FK sites CASCADE |
| finding_identity_hash | text | no | | sha256(site+rule+page/query+scope) |
| rule_id | text | no | | |
| causal_layer | int | no | | CHECK 1..6 |
| severity | text | no | | CHECK in (low, medium, high) |
| title / detail | text | no | | 风险信号措辞 |
| evidence | jsonb | no | | |
| status | text | no | 'open' | CHECK in (open, acknowledged, dismissed, blocked, insufficient_data, superseded) |
| blocked_reason | text | yes | null | status=blocked 时 NOT NULL（CHECK） |
| rule_config_version_id | uuid | no | | 复合 FK → diagnosis_rule_config_versions RESTRICT |
| ruleset_version | text | no | | |
| rule_disabled | bool | no | false | |
| superseded_by_run_id | uuid | yes | null | 复合 FK ON DELETE SET NULL (superseded_by_run_id) |
| created_at | timestamptz | no | now() | |

**UK:** (run_id, finding_identity_hash)。**Idx:** (site_id, status, causal_layer)。

## 5. `chat_sessions` / `chat_messages`

**chat_sessions:**

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK；**UK (site_id, id)** |
| site_id | uuid | no | FK sites CASCADE |
| user_id | uuid | no | FK users CASCADE |
| title | text | yes | |
| created_at / last_message_at | timestamptz | no / yes | |

**chat_messages:**

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| session_id | uuid | no | 复合 FK → chat_sessions CASCADE |
| site_id | uuid | no | FK sites CASCADE |
| seq | int | no | UK (session_id, seq) |
| role | text | no | CHECK in (user, assistant) |
| content | text | yes | |
| claims_json | jsonb | yes | |
| citations | jsonb | yes | |
| verify_status | text | yes | CHECK in (verified, partial, unverified) |
| context_fingerprint | text | yes | |
| client_request_id | uuid | yes | 复合唯一 (site_id, session_id, client_request_id) |
| logical_request_id | uuid | yes | 与 `llm_reservations` UK 对应；同 client_request_id 重发必须复用 |
| created_at | timestamptz | no | now() |

## 6. `agent_tasks`

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK |
| finding_id | uuid | no | | 复合 FK → diagnosis_findings CASCADE |
| site_id | uuid | no | | FK sites CASCADE |
| task_type | text | no | | CHECK in (suggestion_brief, content_update_plan, observation_checklist) |
| title | text | no | | |
| brief_json | jsonb | no | | |
| generation_status | text | no | 'pending' | CHECK in (pending, running, succeeded, failed) |
| generation_error | text | yes | null | |
| generation_attempts | int | no | 0 | |
| status | text | yes | null | CHECK in (proposed, approved, completed, dismissed, blocked) |
| approved_by / approved_at | uuid/timestamptz | yes | null | |
| dismissed_reason | text | yes | null | status=dismissed 时 NOT NULL（CHECK） |
| blocked_reason | text | yes | null | status=blocked 时 NOT NULL（CHECK） |
| completed_at | timestamptz | yes | null | |
| reopened_by / reopened_at | uuid/timestamptz | yes | null | |
| created_at | timestamptz | no | now() | |

**部分唯一索引:** (site_id, finding_id, task_type) WHERE status IN ('proposed','approved','blocked')。

## 7. 组合合法性 CHECK（数据库强制）

```sql
-- agent_tasks：生成状态与人工任务二分
CHECK (
  (status IS NULL AND generation_status IN ('pending','running','failed'))
  OR (status IS NOT NULL AND generation_status = 'succeeded')
);
-- blocked / dismissed 原因非空
CHECK (status <> 'blocked' OR blocked_reason IS NOT NULL);
CHECK (status <> 'dismissed' OR dismissed_reason IS NOT NULL);
```

## 8. 触发器契约（迁移内创建）

| 触发器 | 表 | 规则 |
| --- | --- | --- |
| trg_llm_usage_append_only | llm_usage_events | UPDATE/DELETE → EXCEPTION |
| trg_rule_config_publish_switch | diagnosis_rule_config_versions | 仅允许 UPDATE `status`（+published_at）；仅 `draft→published` 与 `published→superseded` |
| trg_runs_snapshot_write_once | diagnosis_runs | 仅 NULL→非 NULL 一次；禁止覆盖/清空 |
| trg_agent_tasks_combo | agent_tasks | 强制 §7 与状态迁移合法性 |
| trg_findings_immutable | diagnosis_findings | run 终态后禁止 UPDATE/DELETE（acknowledged/dismissed 列白名单除外） |
| trg_llm_reservation_state | llm_reservations | 仅允许 `reserved→dispatched→(succeeded\|failed\|unknown)` 与 `reserved→failed`；终态后禁止 UPDATE（除对账允许的 `redis_synced` 纠偏路径外）；DELETE 仅保留任务对 `terminal_at < now()-365d` 的终态行 |

## 9. 审计事件契约（复用一期 `audit_events`）

| action | 触发 | payload 必填字段 |
| --- | --- | --- |
| `diagnosis.run.created` / `.completed` / `.failed` | 诊断生命周期 | `run_id, ruleset_version, rule_config_version, data_through_date, finding_count` |
| `diagnosis.finding.status_changed` | finding 状态 | `finding_id, from, to, actor_user_id, reason?` |
| `diagnosis.config.created` / `.published` | 规则配置 | `config_version_id, version, config_hash, superseded_config_version_id?` |
| `agent.task.generated` | 建议生成成功 | `task_id, finding_id, generation_status, logical_request_id` |
| `agent.task.approved` / `.dismissed` / `.completed` / `.blocked` / `.reopened` | 人工迁移 | `task_id, from, to, actor_user_id, reason?` |
| `chat.session.created` / `chat.message.persisted` | Chat | `session_id, message_id, verify_status, logical_request_id` |
| `llm.degraded` / `llm.quota_rejected` / `llm.egress_blocked` | LLM 治理 | `purpose, logical_request_id, reason, status` |
| `llm.reservation.refunded` | 预留退款 | `logical_request_id, quota_bucket, redis_synced, reason` |
| `llm.redis_sync_failed` | Redis 加一/减一失败但业务继续 | `logical_request_id, op, quota_bucket` |

规则：状态迁移同事务写审计；`site_id_historical` 不随站点删除；批量逐条留痕。

## 10. `llm_reservations`（权威预留账本 · 第 8 张新表）

**定位：** LLM 额度预留的 PostgreSQL 权威记录。Redis 为可选加速缓存。

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK |
| site_id | uuid | no | | FK sites ON DELETE CASCADE |
| purpose | text | no | | CHECK in (chat, suggestion) |
| logical_request_id | uuid | no | | UK 组成部分 |
| fingerprint | text | no | | sha256(purpose + 规范化 messages) |
| quota_bucket | text | no | | 8 位 `yyyyMMdd` Asia/Shanghai；退款回原桶 |
| state | text | no | 'reserved' | CHECK in (reserved, dispatched, succeeded, failed, unknown) |
| attempt_count | int | no | 0 | |
| result_ref | text | yes | null | |
| error_code | text | yes | null | |
| created_at / updated_at | timestamptz | no | now() | |
| terminal_at | timestamptz | yes | null | |
| redis_synced | bool | no | false | **true** = Redis INCR 已成功；退款仅此时 DECR |

**UK:** `(site_id, purpose, logical_request_id)`。  
**Idx:** (site_id, purpose, state)、(state, updated_at)、(terminal_at) WHERE terminal_at IS NOT NULL。

**额度判定权威：** 唯一拒绝依据 = 额度桶锁内 `COUNT(OCCUPIED) > limit`；允许条件 `COUNT(OCCUPIED) <= limit`。Redis **不得**独立准入/拒绝；Redis 不可用时 **PG 仍可准入**。

**三口径：** 与 `LLM_PROVIDER_CONTRACT.md` §2.1 完全一致（OCCUPIED / CONSUMED / REFUNDABLE）。

**准入协议摘要：**
1. T1：INSERT reserved（`redis_synced=false`）；UK 定胜者；无 Redis。
2. T2：`READ COMMITTED` + advisory lock + 独立 COUNT；拒绝则 failed；允许则 COMMIT。
3. 锁外 best-effort Redis INCR；成功则 `redis_synced=true`；失败继续调用并审计 `llm.redis_sync_failed`。
4. 写前提交 dispatched。

**同 ID 再次提交：**

| 账本 state | 行为 |
| --- | --- |
| reserved / dispatched | 409 `llm_request_in_progress` |
| succeeded（result_ref 可用） | 返回原结果 |
| succeeded（result_ref 不可用） | 409 `llm_result_expired` |
| failed / unknown | 返回原状态；重试用新 ID |
| fingerprint 不一致 | 409 `llm_request_conflict` |
| 账本无行（已 TTL 删除） | **视为新调用**（依赖客户端新 UUID） |

**保留：** 终态行保留 ≥365 天；到期由 `phase2_retention` **直接删除**（无墓碑）。站点删除 CASCADE。

**说明：** 二期**不存在** `llm_reservation_tombstones` 表。
