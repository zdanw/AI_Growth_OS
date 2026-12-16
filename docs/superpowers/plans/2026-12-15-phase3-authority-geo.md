# Authority & GEO Engine（三期）Implementation Plan

> **Version:** v0.4.1+r4（2026-12-16）— **M0 Freeze Package Pre-review（P0 补丁）**  
> **设计：** v0.4.1+r4（D17–D24）  
> **门禁：** authoring-gate · **r4** `reviews/2026-12-16-phase3-m0-r4-review.md`  
> **禁止：** Formal FROZEN 签字前写 M1/M2 业务代码；禁止 v0.5 功能轮。

## 当前阶段

| 阶段 | 状态 |
| --- | --- |
| Freeze Package Authoring & Pre-review | **进行中（r4 契约补丁已落盘）** |
| Formal Design Freeze Review | **暂不建议进入**（待预审通过 + OQ 签字） |
| M0 FROZEN → M1/M2 | 未授权 |

## Formal 通过条件

OQ1–7 全关（签字） · 冻结包无冲突 · Matrix≥35 + fixtures · Checklist 签字+SHA

## r4 必改（相对 9332ca3）

1. GSC linking_sites ↔ R4 referring domains  
2. edges/observations 完整 scope UK  
3. force_reimport 与幂等 UK 分离  
4. citation note + list_completeness  
5. Matrix 36 + fixture 列  
6. OPENAPI / Queue / Retention 加厚  
7. OQ 签字 → Formal（本步未做）

## M1/M2/M3

仍按 v0.4 切片；**仅 M0 FROZEN 后开工**。M3 严格 D18 迁移序。

## 修订

| 版本 | 说明 |
| --- | --- |
| v0.4 | 第三轮设计 |
| v0.4.1 | 编制前四契约 + 启动冻结包 |
| v0.4.1+r4 | P0 数据契约与约束补丁；仍 NOT FROZEN |
