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

## 第三期计划（草案 · 待评审）

| 文档 | 状态 |
| --- | --- |
| [设计规格](specs/2026-12-15-phase3-authority-geo-design.md) | **v0.1 草案** — 供第三方 Agent 评审 |
| [总执行文档](plans/2026-12-15-phase3-authority-geo.md) | **v0.1 草案** — M0→M1 外链→M2 GEO→M3 收口 |
| [phase3-execution/](plans/phase3-execution/) | LEDGER + M0 checklist + M1/M2 子计划骨架 |

三期范围：外链诊断（因果链层 6，GSC 导出导入 + 竞品 CSV 差集）+ GEO（人工采集，Mention / Citation / Competitor Share）。**不做**自动外联/自动发布/付费外链库/全自动 AI 平台采集。M0 冻结前禁止实现。
