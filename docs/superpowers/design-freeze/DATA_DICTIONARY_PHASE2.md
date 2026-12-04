# DATA_DICTIONARY_PHASE2（M0 权威 · 二期增量）

**日期：** 2026-12-04  
**状态：** 草案 v0.1（M0 评审中，**未冻结**）  
**性质：** 一期 `DATA_DICTIONARY.md` **零修改**；本文为 append-only 增量（**9 张新表**：7 业务表 + `llm_reservations` 账本 + `llm_reservation_tombstones` 永久幂等墓碑）。字段级定义以本文为准；实现 PR 偏离本文 → 拒绝。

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
| logical_request_id | uuid | yes | null | **唯一权威映射字段**：首次接受请求时生成并持久化；同 `client_request_id` 重发**必须复用**该值（见 `CHAT_CONTEXT_CONTRACT.md` §4）；与 `llm_reservations` / `llm_reservation_tombstones` 的 UK 对应。**本表不再保留第二个 logical ID 字段**（第十轮评审 P1-2） |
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
| trg_llm_reservation_state | llm_reservations | 状态迁移仅允许 `reserved→dispatched→(succeeded\|failed\|unknown)` 与 `reserved→failed`（未发出请求的失败）；终态后禁止任何 UPDATE（含 result_ref 之外的列）；DELETE 仅允许归档流程（`terminal_at < now() - interval '365 days'`，且同事务已写入墓碑） |
| trg_llm_tombstone_insert_only | llm_reservation_tombstones | INSERT-only：UPDATE/DELETE 一律 RAISE EXCEPTION（永久幂等依据） |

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
| `llm.degraded` / `llm.quota_rejected` / `llm.egress_blocked` | LLM 治理 | `purpose, logical_request_id, reason, status` |
| `llm.reservation.refunded` | 预留退款（仅未发出请求） | `logical_request_id, quota_bucket, reason` |

规则：
1. 所有状态迁移必须**同事务**写审计（审计失败 = 迁移失败回滚）；
2. `site_id_historical` 写入当前 site_id，站点删除后审计行保留（一期语义）；
3. 批量操作逐条留痕，不得合并为单行；
4. action 命名新增须回 M0 评审（避免命名漂移）。

## 10. `llm_reservations`（权威预留账本 · 第 8 张新表）

**定位：** LLM 额度预留的**PostgreSQL 权威记录**（第九轮评审 P0-2）。Redis inflight 键仅为**加速缓存**，可丢失；账本不可丢失，用于跨 Redis 故障恢复、退款与对账。

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK |
| site_id | uuid | no | | FK sites ON DELETE CASCADE |
| purpose | text | no | | CHECK in (chat, suggestion) |
| logical_request_id | uuid | no | | **一次业务调用，永久唯一**（见 UK） |
| fingerprint | text | no | | sha256(purpose + 规范化 messages)，防同 ID 异内容 |
| quota_bucket | text | no | | 预留时使用的额度桶（如 `20261204` 北京日）；**退款必须回原桶** |
| state | text | no | 'reserved' | CHECK in (reserved, dispatched, succeeded, failed, unknown) |
| attempt_count | int | no | 0 | 已发出的物理请求数 |
| result_ref | text | yes | null | 终态结果引用：`chat_messages.id` / `agent_tasks.id` / 错误码；**结果持久化失败时为 null 且 state 保持 unknown** |
| error_code | text | yes | null | 终态失败/未知原因 |
| created_at / updated_at | timestamptz | no | now() | |
| terminal_at | timestamptz | yes | null | 终态时间 |

**UK:** `(site_id, purpose, logical_request_id)`；**永久唯一性由「账本 + 墓碑」共同保证**（账本行归档删除前必须先写墓碑，见 §11）——**一个 logical_request_id 永久代表一次业务调用**，同 ID 重提永不成为新调用。  
**Idx:** (site_id, purpose, state)、(state, updated_at)（对账/清扫用）。

**额度判定权威（冻结）：** 当日占用数 = 账本中 `(site_id, purpose, quota_bucket)` 且 `state ∈ OCCUPIED` 的行数（**PG COUNT 为权威**）；Redis `llm_quota:*` 仅为**快速拒绝缓存**。

**状态分类（与 `LLM_PROVIDER_CONTRACT.md` §2.1 完全一致，禁止各文档自行定义）：**

| 集合 | 定义 | 用途 |
| --- | --- | --- |
| **OCCUPIED** | `reserved / dispatched / succeeded / failed[attempt_count>0] / unknown` | 额度判定 + **Redis 缓存重建**（含 reserved，防超卖） |
| **CONSUMED** | `OCCUPIED \ {reserved}` | 报表与成本统计（不用于额度判定） |
| **REFUNDABLE** | `reserved AND attempt_count = 0` | 退款唯一判据（置 `failed`，回原 `quota_bucket`） |

`llm_usage_events` **不得**用于额度恢复或退款判定（仅成本与物理请求统计）。

**并发预留线性化协议（冻结，消除「败者已加 Redis 计数」竞态）：**
1. **先 PG 后 Redis**：事务 T1 仅执行 `INSERT llm_reservations(state='reserved', quota_bucket, fingerprint)`，**不执行任何 Redis 操作**；UK 竞争确定**唯一胜者**。
2. 败者（UK 冲突）→ 读取胜者行（`SELECT ...`，必要时等待/重试）→ 按「同 ID 再次提交」表处理；**败者从未触碰 Redis 计数**。
3. 胜者提交 T1 后再执行：PG 侧额度判定（COUNT ≥ 上限 → 账本置 `failed`（未发出）+ 审计，**不占额**）→ 通过则执行 Redis `INCRBY +1`（缓存）。
4. Redis 失败/不可用 → **fail-closed 拒绝调用**；账本行保持 `reserved`（`quota_bucket` 已记录），由对账任务按账本重建 Redis 计数。

**Redis 重建 → 超时退款 → 再次对账（三阶段顺序，冻结）：**
1. **重建**：Redis 计数 = `COUNT(OCCUPIED)`（**含 `reserved`**，不得用 CONSUMED，否则缓存低于真实占用导致超卖）；
2. **超时退款**：`reserved` 且 `attempt_count=0` 且超过 10 分钟 → 满足 `REFUNDABLE` → **执行一次退款**（置 `failed`、回原 `quota_bucket`、写审计 `llm.reservation.refunded`）；
3. **再次对账**：退款完成后**重新按 `OCCUPIED` 计算** Redis 计数，此时该行已移出 OCCUPIED。
（退款与缓存重建是**两个独立操作**，不得合并表述为「退款/不计入消耗」。）
5. 因 Redis 计数非权威，PG 与 Redis 之间的任何不一致都可由对账修正，**不产生不可恢复的额度错误**。

**状态机与退款（冻结）：**

| 迁移 | 触发 | 额度 |
| --- | --- | --- |
| （新建）`reserved` | 预留成功（T1 提交；额度已占） | 已占 1 次 |
| `reserved → dispatched` | **写前提交**：在发出首个 Provider 请求**之前**提交 `state=dispatched` | 永不退款 |
| `dispatched → succeeded` | 调用成功 | 不退款 |
| `dispatched → failed` | 已发出请求但最终失败 | **不退款**（额度已消耗） |
| `dispatched → unknown` | 超时/中断/结果未落库 | **不退款** |
| `reserved → failed` | 全部 attempt 未发出（校验失败/额度超限/Redis fail-closed） | **退款一次，回 `quota_bucket` 原桶** |

**同 ID 再次提交（幂等，冻结）：**

| 账本/墓碑 state | 行为 |
| --- | --- |
| `reserved` / `dispatched` | 409 `llm_request_in_progress`（不占额、不重发） |
| `succeeded`（账本内，`result_ref` 可用） | 返回 `result_ref` 指向的原结果（不调 Provider、不占额） |
| `succeeded`（已归档为墓碑 / `result_ref` 不可用） | **409 `llm_result_expired`**（不占额、不重调；业务须用新 ID 重新发起） |
| `failed` / `unknown` | 返回原失败/未知状态（不占额、不重调）；**业务重试必须使用新的 logical_request_id** |
| fingerprint 不一致（任意 state） | 409 `llm_request_conflict` |

**恢复与对账：**
1. Redis 计数/inflight 丢失 → 以账本为权威重建（消耗数定义见上）；`reserved` 超 10 分钟且 `attempt_count=0` → 退款并置 `failed`。
2. **绝不出现「账本无记录但已发出请求」**（写前提交保证）。
3. 账本行保留 **≥ 365 天**；到期**归档**（同事务写墓碑 + 删除账本行，见 §11），**唯一性依据由墓碑永久保留**。

## 11. `llm_reservation_tombstones`（永久幂等墓碑 · 第 9 张新表）

**定位：** 账本行归档后**永久保留**的最小幂等记录，保证「一个 logical_request_id 永久代表一次业务调用」在账本清理后仍然成立（第十轮评审 P0-1）。

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK |
| site_id | uuid | no | | FK sites ON DELETE CASCADE |
| purpose | text | no | | CHECK in (chat, suggestion) |
| logical_request_id | uuid | no | | 与账本同值 |
| fingerprint | text | no | | 归档时复制 |
| quota_bucket | text | no | | 归档时复制（历史对账用） |
| terminal_state | text | no | | CHECK in (succeeded, failed, unknown) |
| error_code | text | yes | null | 归档时复制 |
| result_ref | text | yes | null | 归档时复制（可能已失效 → 按 `llm_result_expired` 处理） |
| created_at / terminal_at | timestamptz | no | | 归档时复制 |

**UK:** `(site_id, purpose, logical_request_id)`；**INSERT-only**（触发器禁止 UPDATE/DELETE）。  
**唯一例外：** 站点删除时随 `sites` CASCADE 删除（站点已不存在，该站点的 ID 复用无意义）。

**归档流程（`phase2_retention` 执行，单事务）：**
1. 选取 `terminal_at < now() - interval '365 days'` 的账本行；
2. `INSERT INTO llm_reservation_tombstones ... ON CONFLICT DO NOTHING`（墓碑已存在则跳过）；
3. 校验墓碑行数与待归档行数一致后 `DELETE` 账本行；校验失败 → 整批回滚并告警。

**幂等查询顺序（冻结）：** 账本 → 墓碑；两者都无记录才视为新调用。墓碑命中按 §10「同 ID 再次提交」表处理。
