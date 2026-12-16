# OQ 终值决议（可签字关闭）

**状态：** **READY_FOR_SIGN_OFF**（终值已冻结；**当前唯一 Formal 阻塞项**）  
**Formal 入口：** `docs/superpowers/reviews/2026-12-16-phase3-m0-formal-entry.md`  
**说明：** 产品/技术在下方签字后，Checklist 勾选 OQ 关闭，方可召开 Formal Design Freeze Review。  
**替代：** `OQ_DECISIONS_DRAFT.md`（废止）  
**对齐：** 设计 v0.4.1+r7（D17–D36） · ruleset `phase3-r6-geo-v1` · 冻结包契约

> 签字前允许勘误笔误；签字后变更须新 OQ 修订号，禁止静默改阈值。

---

## OQ1 — GSC 列映射与样例 【终值 · r4 修订】

| 项 | 决议 |
| --- | --- |
| **R4 主导出** | GSC → 链接 → 外部链接 → **选定网页** → **热门链接的网站**（Top linking sites） |
| 主列映射 | `to_url`（目标页）+ `from_domain`（来源站）必填；可选 `from_url,link_count` |
| 主样例 | `docs/qa/fixtures/backlinks/gsc_linking_sites.sample.csv` |
| **辅助导出** | 「热门链接的网页」仅用于发现/external_link_count；**不**作为 R4 referring domains 输入 |
| 辅助样例 | `docs/qa/fixtures/backlinks/gsc_top_linked_pages.sample.csv` |
| export_kind | 主：`gsc_linking_sites`；辅：`gsc_top_linked_pages` |
| 编码 | UTF-8 或 UTF-8-BOM |
| import 默认 | `source_provider=gsc`，`import_mode=full_snapshot`，`is_sampled=true` |

**关闭条件：** 上表 + 两样例 + Import Contract 与 R4 required_sources 一致（r4）。

---

## OQ2 — GEO platforms 【终值】

| 项 | 决议 |
| --- | --- |
| MVP 默认 `expected_platforms` | **`chatgpt`**, **`gemini`**（恰好 2 个） |
| 枚举允许值 | `chatgpt` \| `gemini` \| `perplexity` \| `other` |
| 非默认平台 | 可加入某次 run，但不进站点默认 bank；不算入「默认 E」模板 |
| 显示名 | ChatGPT / Gemini / Perplexity / Other |

**关闭条件：** GEO Contract §Platforms 与本文一致。

---

## OQ3 — Agent 路径 【已关闭】

独立 `geo_findings` + `source_kind` 多态；迁移 D18。无需再签。

---

## OQ4 — 竞品 CSV 【终值】

| 项 | 决议 |
| --- | --- |
| 必填列 | `from_domain`, `to_url` |
| 可选列 | `from_url`, `anchor`, `competitor_key` |
| competitor_key | 文件级或行列；缺省时用 import 请求体 `competitor_key`（必填其一） |
| 样例 | `docs/qa/fixtures/backlinks/competitor_links.sample.csv` |
| provider | `competitor_csv`；不得产生 `observed_zero` |

**关闭条件：** Import Contract §竞品 + 样例一致。

---

## OQ5 — R4 阈值与 P25 【终值】

| 参数 | 终值 | threshold_config 键 |
| --- | --- | --- |
| 分组 | `money_pages.category`（product/lead/content/other）；无 money 标注页不参与 NEED | `rules.R4-LINK-NEED-001.group_key` |
| minimum_sample（组内） | **8** | `…minimum_sample` |
| P25 | **nearest-rank**（组内升序 domains，秩 = ceil(0.25×n)） | `…percentile=25` |
| LPV 比较 | 页 LPV ≥ 同组 **median**（nearest-rank 50%） | `…lpv_median` |
| τ_snap（full_snapshot 新鲜） | **30** 站点日历日 | `…tau_snap_days` |
| τ_edge（incremental 新鲜） | **90** 站点日历日 | `…tau_edge_days` |
| GSC observed_zero | **禁止**（OQ7） | — |

**关闭条件：** `AI_DIAGNOSIS_RULES_PHASE3` R4 两规则 15 字段含上表。

---

## OQ6 — GEO 指标阈值 【终值】

| 参数 | 终值 | 适用范围 |
| --- | --- | --- |
| τ_answer | **0.8** | Answer Coverage 整体 |
| τ_parse | **0.8** | Parse Success Coverage 整体 |
| τ_plat | **0.6** | 每一默认 platform 的 Answer 与 Parse |
| τ_cite | **0.8** | CitationEvidenceCoverage（Citation 类 official） |
| min_n (minimum_sample) | **10** | Mention / Competitor 分母 N |
| min_cite | **5** | Visibility 用 Nc；Conversion 用 Mc |

**关闭条件：** GEO Contract §指标 + 规则 GEO-* 15 字段一致。

---

## OQ7 — GSC observed_zero 【已关闭】

GSC MVP 永不产出 `observed_zero`。

---

## 签字栏（关闭生效）

本人确认上表为三期 M0 Formal Freeze 前的 **OQ 终值**，签字后 Checklist 对应项勾选「已关闭」。

| 角色 | 姓名 | 日期 | 签名 |
| --- | --- | --- | --- |
| 产品负责人 | | | |
| 技术负责人 | | | |
| 文档修订号 | **OQ-FINAL-1** | 2026-12-16 | |

**签字后 commit：** 将本文件状态改为 `SIGNED`，并在 LEDGER 记录 SHA。
