### Task 3: 二期增量 ORM + Migration（8 张表）

**目标：** 严格按 M0 字典增量实现 `llm_usage_events` / **`llm_reservations`** / `diagnosis_rule_config_versions` / `diagnosis_runs` / `diagnosis_findings` / `chat_sessions` / `chat_messages` / `agent_tasks`；**含证据快照 write-once、账本状态机触发器与复合 FK**（无墓碑表）。  
**不做：** 发明字典外字段。

**闸门：** 偏离字典 → 拒绝；缺口 → 回 M0。  
**Files:** `apps/api/app/models/{llm,diagnosis,chat,agent_ops}.py`, `alembic/versions/0006_*.py`, `apps/api/tests/test_migrations_phase2.py`

**依赖：** M0
- [x] 空库 `alembic upgrade head` 全链通过；全表 diff 零缺失（**必须覆盖 `llm_reservations`，且不得创建 tombstones 表**）
- [x] 迁移验收：账本 UK、`redis_synced`、状态机触发器、365d 保留删除条件
- [x] 验收：一期 23 个测试模块不回归

---

## 权威字段与触发器

以 `docs/superpowers/design-freeze/DATA_DICTIONARY_PHASE2.md` **全文为准**（v0.2）：
- 8 表字段/CHECK/UK/复合 FK/索引
- 触发器：`trg_llm_usage_append_only`、`trg_rule_config_publish_switch`、`trg_runs_snapshot_write-once`、`trg_agent_tasks_combo`、`trg_findings_immutable`、`trg_llm_reservation_state`
- **禁止** `llm_reservation_tombstones`
- `redis_synced` bool；账本 UK `(site_id, purpose, logical_request_id)`

## 额外要求（T1 衔接）
迁移落地后，尽量提供 PG 适配器供 `llm_usage_events` / `llm_reservations` 使用（可放在 models 旁或 `app/llm/` 薄适配），但**不要扩展 T1 业务范围**；至少保证表存在且约束可测。

## 纪律
1. TDD：`test_migrations_phase2.py` 先红后绿
2. **禁止 commit**
3. 禁止发明字典外字段；一期表零修改
4. 完成后勾选计划 T3 验收项
5. 报告：`docs/superpowers/plans/phase2-execution/task-3-report.md`
