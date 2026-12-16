# Authority & GEO Engine（三期）Implementation Plan

> **Version:** v0.3（2026-12-16）——二次评审六项 P0 已写入设计；**未冻结，禁止业务代码。**  
> **设计权威：** `specs/2026-12-15-phase3-authority-geo-design.md` **v0.3**  
> **评审：** `reviews/2026-12-16-phase3-authority-geo-review-r2.md`  
> **纪律：** M0 冻结前禁止实现；禁止单 Agent 跑完 M0–M3；禁止改写一期 LPV / 二期 HITL 语义。

**Goal:** 可验证的 Authority & AI Visibility 观测 + Agent 行动建议闭环（抽样诚实、指标可算、来源多态、证据可复算）。

**Architecture / Stack:** 同 v0.2；增量：`page_observation_status`、`import_mode`、Coverage 三分、`C_M`、Agent 双部分 UK、`cited_urls` MVP。

---

## 决策（含 v0.3）

D1–D11 见设计规格决策表（D10 import_mode、D11 cited_urls MVP）。

---

## 里程碑

| M | 内容 | 状态 |
| --- | --- | --- |
| **M0** | 冻结包 + OQ1/2/4/7 | **v0.3 草案；未冻结** |
| **M1** | 外链：import_mode、page 观测、R4、证据 B、UI | 未开始 |
| **M2** | GEO：cited_urls、Completion/Coverage 拆分、\(C_M\)、geo_findings、Visibility | 未开始（可与 M1 并行夹具） |
| **M3** | Agent 五阶段迁移 + 双部分 UK + Chat + 矩阵 | 未开始（M1∧M2） |

```
M0 ──► M1 ∥ M2（夹具可并行）──► M3
```

---

## M0 交付物

设计升冻结态 · DATA_DICTIONARY_PHASE3（含 page_observation、import_mode、agent UK/迁移）· OPENAPI_PHASE3 · AI_DIAGNOSIS_RULES_PHASE3 · BACKLINK_IMPORT_CONTRACT（含 OQ7 应观测集合）· GEO_COLLECTION_CONTRACT（Completion/Coverage/\(C_M\)/cited_urls）· AGENT/CHAT 增量 · RELIABILITY_MATRIX · 队列/保留 · fixtures · checklist 签字。

**开放：** OQ1、OQ2、OQ4、OQ5、OQ6、OQ7。**已关：** OQ3。

**不做：** 业务代码。

---

## M1 任务（T1–T9）

T1 ORM（edges/page_observations/import_mode）· T2 导入 · T3 API · T4 证据物化（含 page 状态）· T5 NEED（禁 not_in_sample hit）· T6 GAP 机会 · T7 下线占位 · T8 UI · T9 历史复算+手工。

**验收要点：** 缺页=`not_in_sample`；full_snapshot vs incremental_merge 夹具；物化后 UPSERT 不改旧报告。

---

## M2 任务（T10–T17）

T10 GEO ORM（cited_urls）· T11 bank · T12 run+粘贴 · T13 parse · T14 metrics（三分覆盖+\(C_M\)+grade）· T15 geo_findings · T16 Visibility · T17 验收。

**验收要点：** complete≠Coverage=1；分平台门槛；Conversion≤1；无 cited_urls→unresolved。

---

## M3 任务（T18–T23）

T18 五阶段 source_kind 迁移+双部分 UK · T19 task_type · T20 orchestrator/API/worker 全切 · T21 Chat · T22 矩阵 · T23 手工+README。

**验收：** SEO/GEO 各一条审批链；并发双任务被 UK 拒绝；无残留旧 finding_id 读路径（阶段 5 前可双读）。

---

## 文件结构 / 门禁 / 风险

同 v0.2 路径清单；门禁：代码←M0 冻；层6←M1；GEO←M2；完成←M3。  
风险：抽样误报、迁移漏 orchestrator、Citation 纯文本漏引——分别由 page 状态、五阶段、cited_urls MVP 缓解。

---

## 修订历史

| 版本 | 说明 |
| --- | --- |
| v0.1 | 初稿 |
| v0.2 | 首次 APPROVE_WITH_CHANGES |
| v0.3 | 二次六项 P0：page 观测、Coverage 拆分、\(C_M\)、import_mode、Agent UK、cited_urls MVP |

## 二次评审对照

| P0 | 落点 |
| --- | --- |
| 单页观测 | 设计 §5.1.1 |
| Completion/Coverage | §7.2–7.4 |
| Conversion \(C_M\) | §7.1/7.3 |
| generation/import_mode | §4.2、D10 |
| Agent UK/迁移 | §5.4 |
| cited_urls MVP | §5.2、D11 |
