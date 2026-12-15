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
| [设计规格](specs/2026-12-15-phase3-authority-geo-design.md) | **v0.2 草案** — 二轮已吸收；OQ1–OQ6 关闭后冻结 |
| [总执行文档](plans/2026-12-15-phase3-authority-geo.md) | **v0.2 草案** — M0→M1 外链→M2 GEO→M3 |
| [phase3-execution/](plans/phase3-execution/) | LEDGER + M0 checklist + M1/M2 骨架 |
| [Reddit 三期修订（main）](../ai-growth-os-main/2026-12-15-reddit-campaign-phase3-revision.md) | **v1.1** — 面向 `main` Campaign；**勿与上表混验收** |

Authority & GEO：GSC 导入（带 generation）+ potential_backlink_gap + GEO（Mention / Citation / Competitor Mention Rate + 覆盖率）。M0 冻结前禁止实现。**不要**将本分支整树合并进 `main`。
