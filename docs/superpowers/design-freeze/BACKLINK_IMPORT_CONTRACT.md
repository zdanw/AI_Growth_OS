# BACKLINK_IMPORT_CONTRACT（编制稿 · PRE-REVIEW）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN  
**对齐：** 设计 v0.4.1 · **OQ-FINAL-1**（`plans/phase3-execution/OQ_DECISIONS.md`）

## 1. source_provider / import_mode

| provider | 默认 mode | is_sampled | observed_zero |
| --- | --- | --- | --- |
| gsc | full_snapshot | true | **禁止** |
| competitor_csv | full_snapshot | false | 禁止（不得证明零） |
| manual_csv | 调用方声明 | 调用方 | 禁止单独证明零 |
| gsc_api | P1 | | |

## 2. GSC 列映射（OQ1 终值）

模板：Search Console → 链接 → 外部链接 → **热门链接的网页** 导出（UTF-8 / UTF-8-BOM）。

| CSV 列 | 映射 |
| --- | --- |
| 网页 / Page | `to_url`（必填） |
| 外部链接数 / External links | 可选 `external_link_count`（不参与 R4 域计数） |

无来源域时：`from_domain=_gsc_aggregate_`；**不计入** R4-NEED distinct；R4-GAP 竞品侧必须真实 `from_domain`。

**样例：** `docs/qa/fixtures/backlinks/gsc_top_linked_pages.sample.csv`  
默认：`source_provider=gsc`，`import_mode=full_snapshot`，`is_sampled=true`。

## 3. 竞品 CSV（OQ4 终值）

必填：`from_domain,to_url`  
可选：`from_url,anchor,competitor_key`（文件级或请求体必填其一 competitor_key）  
样例：`docs/qa/fixtures/backlinks/competitor_links.sample.csv`

## 4. 校验与错误

| 条件 | 码 |
| --- | --- |
| 缺 import_mode / provider | 422 validation_error |
| 文件 > 20MB 或非 UTF-8/UTF-8-BOM | 422 |
| gsc 路径写出 observed_zero | 500/invariant（禁止） |
| 同 fingerprint 已 published | 200 返回原 job（除非 force_reimport） |

## 5. scope_hash

见字典；JSON 键排序 + NFC + SHA-256 hex。

## 6. 当前头

同隔离键下最新 **published** generation。
