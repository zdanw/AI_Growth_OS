# 保留策略与站点删除语义 — 二期增量

**状态：** 草案 v0.1（M0 评审中，**未冻结**）  
**上游依据：** 实施计划 v1.15、`DATA_DICTIONARY_PHASE2.md`  
**一期关系：** 一期 `docs/ops/backup-retention.md` **零修改**；本文件定义二期 **9 张新表**的保留策略与站点删除时的处置。

## 1. 一期既有语义（继承）

- `pg_dump` 每日备份，保留 30 天。
- `audit_events` **永不删除**（`site_id_historical` 无 FK，不随站点删除）。
- sync / crawl 终态记录保留 90 天；coverage 历史 append-only、无 TTL。
- 站点删除：`site_delete` 在事务内设置 `app.allow_site_cascade_delete=on`，并把在途 crawl job / 队列行标记为 `site_deleted`。

## 2. 二期保留策略（冻结）

| 表 | 保留期 | 到期处置 | 说明 |
| --- | --- | --- | --- |
| `llm_usage_events` | **365 天** | 归档（导出 CSV 至备份存储）后删除 | 成本审计与对账需要；不得短于 90 天对账窗口 |
| `chat_sessions` / `chat_messages` | **180 天** | 整会话删除 | 含用户提问文本（PII 最小化）。**本期不提供用户手动删除会话能力**（无软删字段、无删除端点；如需该能力须回 M0 补字段/接口/状态语义） |
| `llm_reservations`（预留账本） | **≥ 365 天** | 到期**归档**：同事务写墓碑 + 删除账本行（见字典 §11） | 归档前必须校验墓碑行数与待归档行数一致，失败整批回滚并告警 |
| `llm_reservation_tombstones`（永久幂等墓碑） | **永久** | 不删除（INSERT-only） | **永久幂等唯一性依据**；仅随站点删除 CASCADE |
| `diagnosis_runs`（含 ≤2MB 快照） | **365 天** | 删除前检查 `agent_tasks`/`diagnosis_findings` 引用，被引用则保留 | 历史报告；删除必须整 run 级联 |
| `diagnosis_findings` | 随 run | 随 run 删除 | 不单独保留 |
| `agent_tasks` | **365 天** | 删除（审计已在 `audit_events` 留存） | 审批留痕靠审计表，不靠任务表 |
| `diagnosis_rule_config_versions` | **永久** | 不删除 | `published`/`superseded` 不可删；`draft` 超 90 天且未发布可删 |
| 审计事件 | **永久** | 沿一期，永不删除 | —— |

执行者：`phase2_retention` cron（见 `QUEUE_CONTRACTS_PHASE2.md` §3），每日 03:00，单表失败不阻塞其他表。

## 3. 证据可恢复性（与保留策略的耦合，冻结）

1. `evidence_snapshot_json` 引用的**一期版本行**（LPV 快照、`url_relation_versions`、coverage 记录）**豁免 TTL 清理**——保留任务必须排除被引用的版本行（实现方式：保留任务先扫描二期快照的版本引用集合，或维护引用登记）。
2. 若因一期保留策略导致被引用版本不可恢复：**历史报告必须显式失败**（矩阵 B3），**严禁用当前数据替代历史证据**。
3. 快照自包含性：快照必须保存规则所需聚合值与关键行引用（见 `AI_DIAGNOSIS_RULES.md` §10 裁剪规则），不依赖运行期重查来源表。

## 4. 站点删除语义（扩展一期 `site_delete`）

删除站点时（同一事务，沿用 `app.allow_site_cascade_delete=on`）：

| 对象 | 处置 |
| --- | --- |
| 在途 `diagnosis_runs`（queued/running） | 置 `failed`（`last_error='site_deleted'`），清空租约；ARQ 任务执行前必须校验站点存在性，不存在则放弃并记日志 |
| `agent_tasks` | 随站点 **CASCADE 删除**（无外部价值）；审批留痕已在 `audit_events` |
| `chat_sessions` / `chat_messages` | 随站点 CASCADE 删除 |
| `diagnosis_rule_config_versions` | 随站点 CASCADE 删除（含 published；历史诊断已随 run 删除） |
| `llm_usage_events` | 随站点 CASCADE 删除；成本汇总已在删除前落审计/报表 |
| `llm_reservations`（账本） | 随站点 CASCADE 删除；**在途 `dispatched` 不退款**（额度随站点消失，对账以账本为准） |
| `llm_reservation_tombstones`（墓碑） | 随站点 CASCADE 删除（**唯一例外**：站点已不存在，该站点 ID 复用无意义） |
| **Redis 键** | 删除流程**显式 SCAN + UNLINK**：`llm_quota:{site_id}:*`（覆盖唯一额度键模板 `llm_quota:{site_id}:{purpose}:{quota_bucket}`）、`llm_inflight:{site_id}:*`、`rate:*:{site_id}:*`；**不依赖 TTL 自然过期** |
| 审计 | 沿一期写 `site.delete`，二期追加 payload：`{runs_aborted, tasks_deleted, sessions_deleted, redis_keys_removed, usage_rows_deleted}` |

规则：
1. 删除前若有在途 LLM 调用（`state=dispatched`），**不得退款额度**（预留随站点消失；**对账以 `llm_reservations` 账本为权威**，`llm_usage_events` 不参与额度或退款判定）。
2. Redis 清理失败**不回滚数据库事务**（数据库为权威），但必须写审计 `site.delete.redis_cleanup_failed` 并告警，由对账任务兜底。
3. 站点删除后，二期所有 API 一律 404（沿一期跨站语义）。

## 5. 备份与恢复

- **9 张新表**纳入既有 `pg_dump`（同库），无需单独备份策略。
- **恢复后 Redis 状态视为丢失**：限额计数与 inflight 预留均失效 → 按 fail-closed 语义拒绝调用，直至 `llm_quota_reconcile` **依 `llm_reservations`（+墓碑）账本**回正（Redis 计数 = `COUNT(OCCUPIED)`，含 reserved，写入唯一键模板 `llm_quota:{site_id}:{purpose}:{quota_bucket}`）；`llm_usage_events` 不用于额度恢复；不得因恢复而放行无额度调用。

## 6. 验收场景（并入可靠性矩阵 F 组）

| 编号 | 场景 | 预期结果 |
| --- | --- | --- |
| F7 | 站点删除时存在在途诊断 run / LLM inflight / Redis 限额键 | run 置 `failed(site_deleted)`；任务与会话 CASCADE 删除；Redis 键被显式清理；审计 payload 完整；Redis 清理失败不回滚事务但告警 |
