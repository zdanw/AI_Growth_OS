# BACKLINK_IMPORT_CONTRACT（编制稿 · PRE-REVIEW · r4）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN  
**对齐：** OQ-FINAL-1 + **r4 P0-1**（linking sites 主数据）

## 1. provider / export_kind / mode

| provider | export_kind | 默认 mode | is_sampled | 用途 |
| --- | --- | --- | --- | --- |
| gsc | **`gsc_linking_sites`** | full_snapshot | true | **R4 NEED/GAP 主输入**：页面→真实 from_domain |
| gsc | `gsc_top_linked_pages` | full_snapshot | true | 辅助：发现热门被链页 + external_link_count；** alone 不算 referring domains** |
| competitor_csv | `competitor_csv` | full_snapshot | false | GAP 竞品侧 |
| manual_csv | `manual_csv` | 声明 | 声明 | 人工边 |

**硬规则：**  
- R4-NEED / 本站侧 R4-GAP **只消费** `export_kind=gsc_linking_sites`（及 manual 真域）边。  
- `gsc_top_linked_pages` **不得**写入可被 R4 计数的 from_domain；若保留行，`from_domain` 必须为 `_gsc_aggregate_` 且 `has_linking_sites_sample=false`。  
- 禁止用 top_linked 的「外部链接数」替代 distinct referring domains。

## 2. GSC linking sites（OQ1 主路径 · 终值修订）

**UI 路径：** Search Console → 链接 → 外部链接 → 选择目标网页 → **热门链接的网站**（Top linking sites）→ 导出。  
可多页导出后合并为单 CSV，或多次 import（同一 `extraction_scope` 须声明 `target_pages[]`）。

| CSV 列 | 映射 |
| --- | --- |
| 网站 / Site / Source | `from_domain`（必填，真实域） |
| 链接数 等 | 可选元数据 |
| （请求/scope 注入） | `to_url` = 当前下钻的目标页（每个文件或每行必须有 to_url） |

合并文件推荐列：`to_url,from_domain`（可选 `from_url,link_count`）。

**样例：** `docs/qa/fixtures/backlinks/gsc_linking_sites.sample.csv`

`extraction_scope` 示例：

```json
{
  "export_kind": "gsc_linking_sites",
  "target_pages": ["https://example.com/", "https://example.com/product/a"],
  "ui_path": "gsc_links/top_linking_sites"
}
```

未出现在任一 linking_sites 行的 money page → `not_in_sample`（不是 observed_zero）。

## 3. GSC top linked pages（辅助）

列：`网页→to_url`，`外部链接数→external_link_count`。  
样例：`gsc_top_linked_pages.sample.csv`。  
**不驱动 R4 域计数。**

## 4. 竞品 CSV（OQ4）

必填 `from_domain,to_url`；样例 `competitor_links.sample.csv`。

## 5. 幂等与 force_reimport

- 普通：同 scope+fingerprint 已 published → 返回原 job。  
- `force_reimport=true`：不受 published 幂等 UK 阻挡；新 generation；审计强制。  

## 6. 错误码

| 条件 | 码 |
| --- | --- |
| gsc_linking_sites 缺 from_domain/to_url | 422 |
| 用 top_linked 声称可跑 R4-NEED | 422 `insufficient_export_kind` |
| 写入 observed_zero（gsc） | invariant |
| 文件 >20MB / 坏编码 | 422 |
