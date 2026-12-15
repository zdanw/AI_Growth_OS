# Task 3 Report：二期增量 ORM + Migration（8 张表）

**日期：** 2026-12-09  
**分支：** `SEO_Growth`  
**Commits：** **none**（按纪律未 commit）  
**状态：** DONE（uncommitted）

## 交付物

| 项 | 路径 |
| --- | --- |
| Models | `apps/api/app/models/{llm,diagnosis,chat,agent_ops}.py` + `__init__.py` 导出 |
| Migration | `apps/api/alembic/versions/20261209_0007_phase2_tables.py`（revises `20261202_0006`） |
| Tests | `apps/api/tests/test_migrations_phase2.py` |
| Thin adapters | 既有 `PostgresReservationLedger`；新增 `PostgresUsageSink`（`app/llm/usage_limits.py`） |
| RED/GREEN logs | `task-3-red.txt` / `task-3-green.txt` |

**8 表：** `llm_usage_events`、`llm_reservations`、`diagnosis_rule_config_versions`、`diagnosis_runs`、`diagnosis_findings`、`chat_sessions`、`chat_messages`、`agent_tasks`  
**禁止表：** 未创建 `llm_reservation_tombstones`  
**一期表：** 零修改

## TDD 证据

1. **RED：** 先写 `test_migrations_phase2.py`，空库 upgrade 到 head（仅至 0006）→ 7 failed / 1 passed（无 tombstones 因表不存在而通过）。日志：`task-3-red.txt`。
2. **GREEN：** 落地 models + `20261209_0007`（表 checkfirst 创建 + §8 六触发器）→ **8 passed**。日志：`task-3-green.txt`。
3. **DB：** `TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test`（`seo-test-pg`）。

### 验收覆盖

- 空库 `alembic upgrade head` 全链；8 表存在；无 tombstones
- 账本 UK `(site_id, purpose, logical_request_id)` + `redis_synced` 列
- 触发器存在性：`trg_llm_usage_append_only`、`trg_rule_config_publish_switch`、`trg_runs_snapshot_write_once`、`trg_agent_tasks_combo`、`trg_findings_immutable`、`trg_llm_reservation_state`
- append-only / write-once / agent_tasks §7 CHECK / reservation 非法跳转 + 365d 删除条件

## 一期回归烟雾

- `pytest tests/ --collect-only`：**258 tests collected**（含 T3 新模块）
- 子集：`test_auth` + `test_sites` → **15 passed**（`test_orm_constraints` 仍绑默认 `DATABASE_URL:5432` 非测试库而 skip，与 T1 C14 同类环境问题，非本任务回归）
- `import app.models` / `PostgresReservationLedger` / `PostgresUsageSink` OK

## 设计笔记

- `0001` 使用 `Base.metadata.create_all`：空库路径下 phase2 表可能在 0001 已物化；`0007` 对缺失表 `checkfirst` 创建，并**始终**安装触发器（兼容已停在 0006 的库）。
- 字段/CHECK/UK/复合 FK/部分唯一索引严格对齐 `DATA_DICTIONARY_PHASE2.md` v0.2；`agent_tasks` 人工迁移对齐 `AGENT_TASK_CONTRACT` §4.1。
- 未扩展 T1 API；仅补 PG usage sink。

## 关注点

- 全量一期 DB 回归需统一 `TEST_DATABASE_URL`（5433）；部分旧模块仍读 `DATABASE_URL`。

---

## Review fix (REQUEST_CHANGES → addressed)

**日期：** 2026-12-09  
**Commits：** none  

### 修复内容

1. **`fk_diagnosis_findings_superseded_by_run`：** ORM `ondelete="SET NULL (superseded_by_run_id)"`；`0007` 显式 `DROP CONSTRAINT` + 按列列表重建。  
2. **`trg_findings_immutable`：** 终态后仅放行 ack/dismiss、`open→superseded`+`superseded_by_run_id`、SET NULL 清理、`rule_disabled` 打标；禁止 evidence / `open→blocked`；DELETE 尊重 `app.allow_site_cascade_delete`。  
3. **全表 diff 测试：** `REQUIRED_COLUMNS` 8 表列清单 + 关键 UK/部分唯一/FK（断言 `SET NULL (superseded_by_run_id)`）+ findings 行为测 + superseding run 删除列级 SET NULL。

### TDD / 测试输出

- Review RED：`task-3-review-red.txt`（新增断言 4 failed：FK 列列表 / supersede 被拒 / blocked 未拒 / 删除测）  
- Review GREEN：`task-3-review-green.txt` → **`13 passed`**

```
tests/test_migrations_phase2.py .............  13 passed
```
