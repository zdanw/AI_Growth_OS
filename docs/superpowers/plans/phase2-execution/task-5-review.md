# Task 5 Review: 诊断规则引擎框架

**Reviewer role:** Task-scoped gate (not merge review)  
**Base:** WORKING_TREE vs `HEAD`（uncommitted）  
**Artifacts reviewed:** `task-5-brief.md`, `task-5-report.md`, `AI_DIAGNOSIS_RULES.md`（§1–3 / §8 / 15 字段；不含 R1–R3 本体）, `rules_base.py`, `diagnosis_engine.py`, `test_diagnosis_engine.py`, `tasks_diagnosis.py`（T5 接线增量）  
**Date:** 2026-12-09  
**Tests re-run:** `tests/test_diagnosis_engine.py` → **7 passed**

---

## 1. Spec compliance: **PASS**

15 字段 `RuleSpec`、只读快照执行、A6 隔离、`finding_identity` supersede、门禁 → `insufficient_data`/`blocked`、`causal_layer`∈[1,6]、证据 `refs` 可在冻结快照定位、字典字段写入——均有实现对应用例；假规则仅 `FAKE-*`，无 R1–R3 本体/LLM。

### Findings

#### Critical
（无）

#### Important
（无阻塞项）— 下列为 T6 前建议冻结的约定，不挡本任务闸门：

1. **`data_quality_gate` 键名应钉为 `availability` 键**  
   - **Where:** `diagnosis_engine._gate_blocked_reason`；假规则用 `"gsc"`/`"crawl"`  
   - **Spec:** §3.2 用 `gsc_coverage`/`crawl_no_data`/`lpv_stale` 描述 **blocked_reason**；规则表「data_quality_gate」措辞较松  
   - **Why:** 引擎按 `snapshot.availability.<gate>` 查找；若 T6 把 gate 写成 `gsc_coverage` 等 reason 码会 **静默放行**（缺键现为 fail-open）。  
   - **Fix（T6 前）:** 在框架或规则契约中冻结 gate ∈ `{lpv,gsc,crawl,relations,…}`；缺键建议改 fail-closed → `blocked`；reason 仍取 availability.reason。

#### Minor

1. **产出 finding 的 `causal_layer` 校验在 A6 `try` 外**：非法层抛 `ValueError` 炸掉整次 `evaluate`（测试刻意如此）；与「规则异常隔离」略张力，可接受为契约 fail-closed。  
2. **`enabled=false` 仅跳过执行**：§1.1 历史 open 打标 `rule_disabled` 未做（可挂配置 publish/后续任务）。  
3. **未断言 dismiss/ack 不被 supersede**：实现只匹配 `status=="open"`，符合 §8；建议补一行回归。  
4. **默认仍 `StubRuleEngine`**：符合「可注入替换」；生产装载 R1–R3 留给 T6–T8。

---

## 2. Code quality: **PASS**

`RuleSpec`/`DiagnosisRule`/`RuleContext` 与 `DiagnosisEngine` 分层清楚；门禁短路径先于 `evaluate`；`compute_finding_identity_hash` / `evidence_refs_resolvable` / `persist_engine_findings`+`supersede_open_findings` API 清晰；T4 接线：`format_last_error` → `run.last_error`、fence 后 supersede、`FindingSpec` 迁 `rules_base` 再导出。

### Strengths

- A6：boom 规则无 finding + `last_error` 含 id；同 run 其它规则仍产出；status=`complete`。  
- 重跑按 identity 将旧 open → `superseded` + `superseded_by_run_id`。  
- `minimum_sample` / `data_quality_gate` 均非 open 误报。  
- B4：不可定位 refs → `EvidenceRefError`。  
- RED→GREEN 日志与 7 cases / 回归 18 passed 口径一致。

---

## 3. Overall: **APPROVE**

**Reasoning:** Brief 验收与约束均满足；无 R1–R3 越界；框架可支撑 T6+。Important 仅为 gate 键名/缺键 fail-open 的 T6 前置约定，不要求本任务返工。

**Suggested next steps (implementer / T6):**
1. 冻结 `data_quality_gate` ↔ `availability` 键；考虑缺键 fail-closed。  
2. （可选）补 `enabled=false` skip、`dismissed` 不 supersede 测；配置 publish 时 `rule_disabled` 打标。  
3. 注入真实 `DiagnosisEngine`+规则模块装载（仍禁止在本任务范围外扩 scope）。
