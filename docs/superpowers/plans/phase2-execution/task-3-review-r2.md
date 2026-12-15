# Task 3 Re-Review (R2): Phase-2 ORM + Migration（8 表）

**Reviewer role:** Scoped re-review after REQUEST_CHANGES  
**Prior:** `task-3-review.md` → **REQUEST_CHANGES**  
**Fix notes:** `task-3-report.md` § Review fix  
**Base:** WORKING_TREE vs `HEAD`（uncommitted）  
**Date:** 2026-12-09

---

## Must-fix verification

| # | Prior finding | Verdict | Evidence |
| --- | --- | --- | --- |
| 1 | 复合 FK `ON DELETE SET NULL (superseded_by_run_id)` | **PASS** | ORM `diagnosis.py` `ondelete="SET NULL (superseded_by_run_id)"`；`0007` `DROP` + `ADD … ON DELETE SET NULL (superseded_by_run_id)`；`test_phase2_critical_uks_and_fks` 断言 ondelete 含列名；`test_superseded_by_run_fk_set_null_column_only` 删 superseding run 后仅该列置空、`site_id`/`run_id` 存活 |
| 2 | `trg_findings_immutable` 白名单 / supersede | **PASS** | 终态后禁 evidence / `open→blocked`；放行 `ack`/`dismiss`、`open→superseded`+`superseded_by_run_id`、SET NULL 清理、`rule_disabled`；行为测 `test_findings_immutable_ack_dismiss_and_supersede` + `test_findings_immutable_forbids_open_blocked_mutation` |
| 3 | 全表 diff 零缺失 | **PASS** | `REQUIRED_COLUMNS` 覆盖 8 表；`test_phase2_full_table_column_inventory` + UK/部分唯一/关键 FK 断言 |

Report 称 Review GREEN **13 passed**（`task-3-review-green.txt`）— 与新增测数量一致。

---

## Residual (non-blocking)

- 可选：`trg_rule_config_publish_switch` / agent 合法迁移仍缺正向行为测（原 Minor）。
- 字典 §8 字面仅写 ack/dismiss；实现按 R1 要求显式放行 supersede / `rule_disabled`，与 `AI_DIAGNOSIS_RULES` 冻结流一致，可接受。

---

## Overall: **APPROVE**

三项 Important must-fix 均已在 ORM、迁移与测试中落地；Task 3 过闸。
