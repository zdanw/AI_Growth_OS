# Task 3 Review: Phase-2 ORM + Migration（8 表）

**Reviewer role:** Task-scoped gate (not merge review)  
**Base:** WORKING_TREE vs `HEAD`（uncommitted）  
**Artifacts reviewed:** `task-3-brief.md`, `task-3-report.md`, `DATA_DICTIONARY_PHASE2.md` v0.2, `AGENT_TASK_CONTRACT.md` §4.1, `AI_DIAGNOSIS_RULES.md` §8, models `{llm,diagnosis,chat,agent_ops,__init__}.py`, `alembic/versions/20261209_0007_phase2_tables.py`, `tests/test_migrations_phase2.py`, `PostgresUsageSink`  
**Date:** 2026-12-09

---

## 1. Spec compliance: **FAIL**

8 表落地、0007 revises 0006、无 tombstones、一期表定义未改、字段大体对齐字典、§8 六触发器均安装、账本 UK/`redis_synced`/365d 删除条件有测、TDD 红绿日志可信。  
**FAIL 原因：** 字典明确的复合 FK `ON DELETE SET NULL (superseded_by_run_id)` 未按列列表落地；`trg_findings_immutable` 白名单既偏离字典字面，又阻断 `AI_DIAGNOSIS_RULES` 冻结的 superseded 流转。

### Findings

#### Critical
（无）— 未发明墓碑表、未改一期表 DDL、迁移链未错挂到非 0007。

#### Important

1. **`diagnosis_findings.superseded_by_run_id` 复合 FK 未实现字典的列级 `SET NULL`**  
   - **Where:** `diagnosis.py` `fk_diagnosis_findings_superseded_by_run` `ondelete="SET NULL"`；`0007` 经 `create_all` 发出 `ON DELETE SET NULL`（无列列表）  
   - **Spec:** `DATA_DICTIONARY_PHASE2.md` §4：`复合 FK ON DELETE SET NULL (superseded_by_run_id)`（PG15+ 列列表语义）  
   - **Why:** 默认 `SET NULL` 会尝试同时清空 `site_id`；`site_id` NOT NULL → 删除被引用 run 时 FK 动作失败或违反约束，与字典意图相反。SQLAlchemy 支持 `ondelete="SET NULL (superseded_by_run_id)"`（已本地编译验证）。  
   - **Fix:** ORM `ondelete` 改为 `SET NULL (superseded_by_run_id)`；对已用旧 DDL 创建的库在 `0007` 中 `DROP CONSTRAINT` + 按列列表重建；加删除 superseding run 的回归测试。

2. **`trg_findings_immutable` 与字典 / 诊断契约双重偏离**  
   - **Where:** `20261209_0007_phase2_tables.py` `trg_findings_immutable_fn`（约 L270–294）  
   - **Spec:** 字典 §8：终态后仅 **acknowledged/dismissed** 列白名单；`AI_DIAGNOSIS_RULES.md` §8：旧 run 终态后须将匹配 open findings 置 `superseded` 并写 `superseded_by_run_id`  
   - **Why:** 实现白名单放行 `open`/`blocked`（宽于字典），却仍禁止 `status→superseded` 与 `superseded_by_run_id` 变更（阻断冻结 supersede 流）。Report 已自报白名单风险。  
   - **Fix:** 与 M0 对齐后固定白名单：至少允许用户态 `acknowledged`/`dismissed`（及对应 reason 列若需要）；并显式放行系统 supersede 路径（`status=superseded` + `superseded_by_run_id`，必要时 `rule_disabled`）。补行为测试（终态后 ack 成功、改 evidence 失败、supersede 成功）。

3. **验收「全表 diff 零缺失」未在测试中落地**  
   - **Where:** `test_migrations_phase2.py` 仅断言 8 表名存在 + `redis_synced` 列；无逐表列/CHECK/UK/复合 FK/部分唯一索引清单  
   - **Spec:** brief 闸门「全表 diff 零缺失」；字典为字段级 SoT  
   - **Why:** 当前绿测无法防止漏列、漏 UK、错 ON DELETE。本次人工审出的 SET NULL 列列表缺口即未被测到。  
   - **Fix:** 增加 inspector 级断言（列集合、关键 UK/部分唯一、FK delete 规则字符串含 `SET NULL (superseded_by_run_id)`）。

#### Minor

1. **触发器行为覆盖不全：** 无 `trg_rule_config_publish_switch` / `trg_findings_immutable` / agent 人工状态机合法迁移的行为测（仅有非法 generation combo insert）。  
2. **Brief 触发器名笔误** `trg_runs_snapshot_write-once`；字典与实现均为 `trg_runs_snapshot_write_once` — 实现正确，无需改代码。

---

## 2. Code quality: **PASS**（附条件）

模型拆分清晰、CHECK/UK/部分唯一/复合 FK（除上述 SET NULL）与 `AGENT_TASK_CONTRACT` §4.1 状态机一致、`PostgresUsageSink` 薄适配未扩 T1 API、0001 `create_all` + 0007 `checkfirst`/始终装触发器的兼容说明合理。

### Findings

#### Important
（无独立于合规项的额外 Important；SET NULL / findings 触发器见上。）

#### Minor

1. **`0001 create_all` 会提前物化 phase2 表**（现行 `__init__` 导入后）：空库「表创建」实际发生在 0001，0007 主要装触发器。与既有一期迁移风格一致，但后续若只改 ORM 不改 0007，已停在 head 的库不会自动跟上 — 需纪律或显式 DDL。  
2. **一期回归烟雾偏弱：** collect-only + 两模块；`test_orm_constraints` skip（5432）属环境债，不阻 T3，但 brief「23 模块不回归」未实质证明。  
3. **`llm_usage_events.site_id` 单列 index=True** 与复合索引并存 — 字典要求 site idx，可接受的轻微冗余。

### Strengths

- 恰好 8 表；无 `llm_reservation_tombstones`；models 一期文件零改（仅 `__init__` 导出）。  
- 迁移 revision `20261209_0007` → `20261202_0006` 正确。  
- 账本 UK、`redis_synced`、非法 `reserved→succeeded`、365d 删除条件有测。  
- append-only / write-once / agent §7 CHECK / reservation 状态机触发器齐全。  
- RED→GREEN 日志与报告一致（7 fail → 8 pass）。

---

## 3. Overall: **REQUEST_CHANGES**

**Reasoning:** 主体 ORM/迁移/无墓碑/0007 链合格，但字典硬要求的列级 `ON DELETE SET NULL (superseded_by_run_id)` 未落地，且 `trg_findings_immutable` 既不符字典白名单字面、又无法支撑冻结的 findings supersede 流；验收测也未覆盖「全表 diff」。修完上述 Important 项并补测后再过闸。

**Suggested next steps (implementer):**
1. 修正复合 FK 为 `ON DELETE SET NULL (superseded_by_run_id)`（ORM + 迁移重建约束）并加删除测。  
2. 收敛并补齐 `trg_findings_immutable` 白名单（ack/dismiss + supersede 路径），与字典/`AI_DIAGNOSIS_RULES` §8 对齐后写行为测。  
3. 补「全表 diff」inspector 断言（列/UK/FK/部分唯一）；可选补 publish-switch 测。  
4. 重跑 `tests/test_migrations_phase2.py`（`TEST_DATABASE_URL`→5433）后更新 report。
