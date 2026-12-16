# GEO_COLLECTION_CONTRACT（编制稿 · PRE-REVIEW）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN  
**对齐：** 设计 v0.4.1 · **OQ-FINAL-1** · D17/D20

## 1. Platforms（OQ2 终值）

默认 `expected_platforms`：**`chatgpt`**, **`gemini`**。  
枚举允许：`chatgpt|gemini|perplexity|other`（后两者不进默认 bank）。

## 2. 槽位与回答（D17）

- Run 创建时插入全部 `geo_collection_slots`（status=pending）。  
- PUT answer → 仅当 slot 可捕获：写入 `geo_raw_answers`，slot→captured。  
- unavailable / skipped：无 answer 行；写 status_reason。  
- Completion / Coverage 只读 slots + answers，见设计。

## 3. Citation（D20）

| status | 规则 |
| --- | --- |
| confirmed_site | cited_urls 或文本命中本站 |
| confirmed_none | 非空 cited_urls 全校验且无本站；或 manual verified |
| unresolved | 含空 cited_urls 默认 |

空 cited_urls ≠ confirmed_none。

## 4. 指标公式与阈值（OQ6 终值）

| 指标 | 公式 |
| --- | --- |
| Mention | M/N |
| CitationEvidenceCoverage | Nc/N |
| Citation Visibility | C/Nc |
| Citation Conversion | Cm/Mc |
| Competitor Mention | K/N |

| 阈值 | 终值 |
| --- | --- |
| τ_answer / τ_parse / τ_plat / τ_cite | 0.8 / 0.8 / 0.6 / 0.8 |
| min_n / min_cite | 10 / 5 |

Per-metric `metric_grade`；规则默认 min_rate/min_vis/min_conv/max_comp 见 `AI_DIAGNOSIS_RULES_PHASE3`。

## 5. 错误码

| 条件 | 码 |
| --- | --- |
| pending 存在时声称 complete | 422 |
| 改 write-once answer | 409 |
| 无 slot 写 answer | 422 |
