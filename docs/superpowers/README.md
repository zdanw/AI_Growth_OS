# 研究原始资料（归档说明）

本目录下的 `Seo04.txt`、`seo01.txt`–`seo03.txt` 是产品/SEO 思路的**原始研究输入**，不是可执行代码，也不是当前实现规范。

- 当前实现的权威来源：`docs/superpowers/specs/`、`docs/superpowers/plans/` 与 `docs/superpowers/design-freeze/`。
- 这些 txt 仅用于追溯需求来源；与规范冲突时以冻结设计为准。

## 第一阶段进度（简表）

| 计划 | 状态 |
| --- | --- |
| [2026-11-30-data-foundation.md](plans/2026-11-30-data-foundation.md) | **M0–M4 / T1–T17 完成**；联调收尾（identity 种子 / event_count 物化）**已合入**（2026-12-02） |
| [2026-12-01-google-binding-resources.md](plans/2026-12-01-google-binding-resources.md) | **完成** |
| [2026-12-01-i18n-bilingual.md](plans/2026-12-01-i18n-bilingual.md) | **完成** |
| [2026-12-01-commercial-ui-redesign.md](plans/2026-12-01-commercial-ui-redesign.md) | **完成** |
| [design-freeze/](design-freeze/) | **已冻结并用于实现** |

## 第二期计划

| 计划 | 状态 |
| --- | --- |
| [2026-12-04-phase2-ai-growth-engine.md](plans/2026-12-04-phase2-ai-growth-engine.md) | 主路径 **CONDITIONAL PASS**（见 `plans/phase2-execution/PHASE2-ACCEPTANCE-REVIEW.md`） |

二期范围：SEO 诊断引擎（因果链规则）+ AI Chat（有据问答）+ Agent 建议/审批编排（Human-in-the-loop，AI 不直接写站点数据）。

## 第三期计划（草案 · 已采纳评审修改）

| 文档 | 状态 |
| --- | --- |
| [设计规格](specs/2026-12-15-phase3-authority-geo-design.md) | **v0.4 草案** — 第三轮契约修复；M0 未冻 |
| [总执行文档](plans/2026-12-15-phase3-authority-geo.md) | **v0.4** — 下一步拆冻结包 |
| [评审 · 首轮](reviews/2026-12-16-phase3-authority-geo-review.md) | APPROVE_WITH_CHANGES |
| [评审 · 二次](reviews/2026-12-16-phase3-authority-geo-review-r2.md) | → v0.3 |
| [评审 · 第三轮](reviews/2026-12-16-phase3-authority-geo-review-r3.md) | → v0.4 |
| [phase3-execution/](plans/phase3-execution/) | LEDGER + M0 checklist |

三期要点（v0.4）：Citation 用 \(N_c\)/\(M_c\)；GSC 禁 `observed_zero`；scope_hash+freshness；Agent 可空迁移序；OQ1–7 统一冻结。**下一步应落盘冻结文件，勿扩功能。** M0 前禁止实现。
