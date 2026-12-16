# Authority & GEO Engine（三期）Implementation Plan

> **Version:** v0.4（2026-12-16）——第三轮 P0 已写入设计；**未冻结，禁止业务代码。**  
> **设计：** `specs/2026-12-15-phase3-authority-geo-design.md` **v0.4**  
> **评审 r3：** `reviews/2026-12-16-phase3-authority-geo-review-r3.md`  
> **下一步：** 拆 M0 冻结文件与夹具（勿开 v0.5 功能轮）。

**Goal / 架构：** 同 v0.3；增量：Citation \(N_c\)/\(M_c\)、GSC 禁 observed_zero、scope_hash+freshness、Agent 可空迁移序、槽位机、OQ1–7 统一冻结。

---

## 里程碑

| M | 内容 | 状态 |
| --- | --- | --- |
| **M0** | 冻结包 + **OQ1,2,4,5,6 全关**（3/7 已关） | **v0.4 草案；NOT FROZEN** |
| **M1** | 外链 + scope_hash + freshness + GSC 无 zero | 未开始 |
| **M2** | GEO + citation_status + per-metric grade + 槽位机 | 未开始 |
| **M3** | Agent D16 迁移序 + Chat + 矩阵 | 未开始 |

```
M0（契约落盘）──► M1 ∥ M2 ──► M3
```

---

## M0

**冻结条件（与设计 §11 一致）：** OQ1∧OQ2∧OQ4∧OQ5∧OQ6 关闭 + OQ3/OQ7 已关 + 下列文件落盘 + 签字。

文件：DATA_DICTIONARY_PHASE3 · OPENAPI_PHASE3 · AI_DIAGNOSIS_RULES_PHASE3 · BACKLINK_IMPORT_CONTRACT · GEO_COLLECTION_CONTRACT · AGENT/CHAT 增量 · RELIABILITY_MATRIX · QUEUE/retention · fixtures。

**不做：** 业务代码。

---

## M1 / M2 / M3（摘要）

**M1：** T1–T9 + scope_hash UK、freshness、断言无 GSC observed_zero。  
**M2：** T10–T17 + citation_status、\(C/N_c\)、\(C_M/M_c\)、EvidenceCoverage、per-metric grade、slot_status。  
**M3：** T18–T23 严格按设计 §5.4 步 A–F（先可空 finding_id，再 GEO 插入）。

---

## 修订历史

| 版本 | 说明 |
| --- | --- |
| v0.1–v0.3 | 见前 |
| v0.4 | 第三轮：Citation 分母、GSC 禁 zero、scope/freshness、Agent 迁移序、OQ 统一、槽位机 P1 |

## 第三轮对照

| P0 | 落点 |
| --- | --- |
| unresolved 污染 | 设计 §7.3–7.4 |
| GSC observed_zero | §5.1.1 D12；OQ7 关 |
| generation scope/freshness | §4.2 D15 |
| Agent NOT NULL/GEO | §5.4 D16 |
| OQ 统一 | §11 |
| 槽位机（P1） | §4.4 |
