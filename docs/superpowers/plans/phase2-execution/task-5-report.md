# Task 5 Report: 诊断规则引擎框架

**Status:** DONE  
**Branch:** `SEO_Growth`  
**Commits:** none（按用户政策未 commit）  
**Date:** 2026-12-09  
**TEST_DATABASE_URL:** `postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test`  
**Migration head:** includes `20261209_0007`

## Deliverables

| Path | Role |
| --- | --- |
| `apps/api/app/services/rules_base.py` | 15 字段 `RuleSpec` / `DiagnosisRule` / `RuleContext` / `FindingSpec` |
| `apps/api/app/services/diagnosis_engine.py` | 注册表+执行器、门禁、A6 隔离、identity hash、supersede、证据 refs 校验 |
| `apps/api/app/workers/tasks_diagnosis.py` | 接入 `format_last_error` → run.last_error；persist 后 supersede；保留 `StubRuleEngine` |
| `apps/api/tests/test_diagnosis_engine.py` | A6 / supersede / gates / causal_layer / evidence refs / B4（7 cases） |

未实现：R1/R2/R3 业务规则本体（T6–T8）、LLM、字典外字段。

## API（实现口径）

```python
class RuleSpec:  # 15 字段；causal_layer ∈ [1,6]；limitations 非空
class DiagnosisRule(ABC):
    spec: RuleSpec
    def candidate_count(ctx) -> int
    def evaluate(ctx) -> Sequence[FindingSpec]

class DiagnosisEngine:  # RuleEngine protocol
    def evaluate(*, run, snapshot) -> Sequence[FindingSpec]
    def format_last_error() -> str | None  # A6 → rule_error:<id>:...

compute_finding_identity_hash(site_id, rule_id, subject, scope) -> sha256 hex
evidence_refs_resolvable(snapshot=, evidence=) -> bool
persist_engine_findings(db, run=, findings=, snapshot=)  # B4 + supersede
supersede_open_findings(db, site_id=, new_run_id=, identity_hashes=)
```

门禁语义：
- `data_quality_gate` 读 `snapshot.availability.<gate>` → `blocked`（非 open）
- `candidate_count < minimum_sample` → `insufficient_data`（非 open）
- 规则抛异常 → 跳过该规则 findings + `last_rule_errors`；整 run 仍 `complete`（A6）

## 矩阵 / 验收覆盖

| # | 场景 | 测试 | 结果 |
| --- | --- | --- | --- |
| A6 | 规则抛异常 | `test_a6_rule_exception_does_not_fail_whole_run` | boom 规则缺失 + last_error；run complete；OK 规则仍有 finding |
| §8 | 重跑 supersede | `test_rerun_supersedes_old_open_findings_by_identity` | 旧 open → superseded_by_run_id |
| 门禁 | minimum_sample | `test_minimum_sample_yields_insufficient_data_not_false_positive` | insufficient_data |
| 门禁 | data_quality_gate | `test_data_quality_gate_yields_blocked_not_false_positive` | blocked(gsc_coverage) |
| 验收 | causal_layer | `test_causal_layer_required_and_valid` | RuleSpec 拒绝 7；runtime 0 → ValueError |
| 验收 | 证据可复算 | `test_evidence_refs_recomputable_from_frozen_snapshot` | refs 可定位 + uid ∈ lpv.rows |
| B4 | 不可定位 refs | `test_b4_unresolvable_evidence_refs_reject_write` | EvidenceRefError |

假规则仅：`FAKE-OK/BOOM/SAMPLE/GATE/EVID-001`（无 R1/R2/R3 本体）。

## TDD Evidence

### RED

**Command:**

```text
$env:TEST_DATABASE_URL='postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test'
cd c:\SEO\apps\api
python -m pytest tests/test_diagnosis_engine.py -q --tb=line
```

**Output (excerpt):**

```text
FFFFFFF … ModuleNotFoundError: No module named 'app.services.diagnosis_engine'
7 failed, 1 warning in 2.74s
```

完整日志：`docs/superpowers/plans/phase2-execution/task-5-red.txt`

### GREEN

**Command:**（同上 `TEST_DATABASE_URL`）

```text
.......                                                                 [100%]
7 passed, 1 warning in 2.87s
```

完整日志：`docs/superpowers/plans/phase2-execution/task-5-green.txt`

### Regression

```text
tests/test_diagnosis_job.py + tests/test_diagnosis_engine.py → 18 passed
```

## Plan checkboxes

- [x] 写失败测试 → 实现 → 绿（A6；supersede；minimum_sample → insufficient_data）
- [x] 验收：causal_layer 必填合法；证据引用可由冻结快照复算

（已勾选 `task-5-brief.md` 与 `2026-12-04-phase2-ai-growth-engine.md` Task 5。）

## Notes / Concerns

- T4 默认仍用 `StubRuleEngine`；注入 `DiagnosisEngine` 即可替换。`FindingSpec` 迁至 `rules_base`，`tasks_diagnosis` 再导出，T4 测试无破。
- `run_diagnosis_job` 在 fence 成功写入后调用 `supersede_open_findings`；引擎层单测走 `persist_engine_findings`。
- 生产规则注册表（R1–R3 模块装载）留给 T6–T8；本任务仅框架 + 测试假规则。
