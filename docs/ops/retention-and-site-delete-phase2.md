# 保留策略与站点删除语义 — 二期增量

**状态：** **已冻结** v0.2（2026-12-09）——8 表；无墓碑；恢复后 PG 继续准入。  
**评审记录：** 2026-12-09 — 用户授权交叉审查通过（接入对齐 + 生产级收敛方案 A）；阻塞项已关闭（egress 矩阵 47、R1 快照字段名、API rate_limit fail-open、路径 `/api/v1`、诊断分级门禁）。  
**上游依据：** 实施计划 v1.16、`DATA_DICTIONARY_PHASE2.md`  
**一期关系：** 一期 `docs/ops/backup-retention.md` **零修改**。

## 1. 一期既有语义（继承）

- `pg_dump` 每日备份，保留 30 天。
- `audit_events` **永不删除**。
- sync / crawl 终态 90 天；coverage append-only。
- 站点删除：`app.allow_site_cascade_delete=on`，在途任务标 `site_deleted`。

## 2. 二期保留策略（冻结）

| 表 | 保留期 | 到期处置 | 说明 |
| --- | --- | --- | --- |
| `llm_usage_events` | **365 天** | 归档导出后删除 | 成本对账 |
| `chat_sessions` / `chat_messages` | **180 天** | 整会话删除 | 本期无用户手动删除端点 |
| `llm_reservations` | **365 天** | **直接删除**终态行（无墓碑） | 删除后同 UUID 若再现视为新调用 |
| `diagnosis_runs` | **365 天** | 删除前检查被引用则保留 | |
| `diagnosis_findings` | 随 run | 级联 | |
| `agent_tasks` | **365 天** | 删除（审计已留痕） | |
| `diagnosis_rule_config_versions` | **永久** | draft 超 90 天未发布可删 | |
| 审计事件 | **永久** | 沿一期 | |

执行者：`phase2_retention` cron，每日 03:00。

## 3. 证据可恢复性

1. 快照引用的一期版本行**豁免 TTL**。
2. 不可恢复 → 历史报告显式失败（矩阵 B3）；严禁当前数据顶替。
3. 快照自包含聚合值与关键行引用。

## 4. 站点删除语义

| 对象 | 处置 |
| --- | --- |
| 在途 `diagnosis_runs` | `failed(site_deleted)`，清空租约 |
| `agent_tasks` / chat / rule configs / usage / reservations | CASCADE |
| Redis 键 | 显式 SCAN+UNLINK：`llm_quota:{site_id}:*`、`llm_inflight:{site_id}:*`、`rate:*:{site_id}:*` |
| 审计 | `site.delete` + 二期 payload |

规则：在途 `dispatched` **不退款**；Redis 清理失败不回滚 DB，告警并由对账兜底。

## 5. 备份与恢复

- **8 张新表**纳入既有 `pg_dump`。
- 恢复后 Redis 视为丢失 → `llm_quota_reconcile` 依账本重建；**重建期间 PG 继续准入**（非 fail-closed）。

## 6. 验收

并入矩阵 F7。
