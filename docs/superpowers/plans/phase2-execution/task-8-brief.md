### Task 8: 规则集 R3 — 内容与内链（因果链层 4–5）

**目标：** 内容风险信号（**字数+标题结构+页面类型+自身页面群体表现综合**，不单看字数；仅同页面类型可比）；内链不足（**`url_relation_versions` 钉版本的入度** vs 同层页面中位数）；价值掉榜页面时序归因提示（rankable→掉榜窗口的来源日缺失检查）。所有结论措辞为「风险信号」。  
**Files:** `apps/api/app/services/rules_content.py`, `apps/api/tests/test_rules_content.py`  
**依赖：** T5
- [x] 夹具覆盖薄内容/低入度/掉榜三场景 + LPV partial 不参与判断
- [x] 验收：外链层（6）规则不在二期实现，报告显示 `not_implemented` 占位而非「没有问题」

---

## 权威规格

实现 `AI_DIAGNOSIS_RULES.md` 全部 **R3-***：
- R3-CONTENT-001：字数+H2+页面类型组+LPV；**content_metrics 不可用时**（T2 parked：`availability.content_metrics.available=false`）→ blocked/insufficient，不得误报
- R3-LINK-001：仅钉版本入度（snapshot `relations.inbound`）；同类型组中位数
- R3-DROP-001：prev vs current LPV rankable 差集 + coverage 缺口归因
- LPV partial 不参与
- 因果链层 6（外链）：**不实现规则**；引擎/注册处输出 `not_implemented` 占位 finding 或明确占位记录，**禁止**暗示「没有问题」

## 纪律

1. TDD；禁止 commit；不做 Chat/LLM/T9+
2. 勾选计划 T8；报告 `docs/superpowers/plans/phase2-execution/task-8-report.md`
3. 用 T5 框架 + `register_r3_rules`；可与 R1/R2 共存注册
