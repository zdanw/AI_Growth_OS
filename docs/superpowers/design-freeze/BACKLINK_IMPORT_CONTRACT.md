# BACKLINK_IMPORT_CONTRACT（编制稿 · PRE-REVIEW · r5）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN  
**对齐：** OQ-FINAL-1 · linking_sites · **r6** D31 freshness / D28 PSL 钉扎

## 1. provider / export_kind / mode

| provider | export_kind | 默认 mode | is_sampled | 用途 |
| --- | --- | --- | --- | --- |
| gsc | **`gsc_linking_sites`** | full_snapshot | true | R4 主输入 |
| gsc | `gsc_top_linked_pages` | full_snapshot | true | 辅助；不算 referring domains |
| competitor_csv | `competitor_csv` | full_snapshot | false | GAP 竞品侧 |
| manual_csv | `manual_csv` | 声明 | 声明 | 人工边 |

**硬规则：**  
- R4 只消费 linking_sites / manual 真域，且 **`freshness_status='fresh'`**。  
- top_linked 不得驱动域计数。  
- **样本边界：** R4 只评估 **实际采到 linking_sites 样本** 的 money pages；**不得**推断未进入 GSC Top Linked Pages 的页「没有外链」。  
- GSC Links 为抽样，表可能 ≤1000 行；证据须声明 `is_sampled=true`。

## 2. GSC linking sites（OQ1）

路径：链接 → 外部链接 → 选定网页 → 热门链接的网站 → 导出。  
列：`to_url,from_domain`（可选 from_url, link_count）。  
样例：`docs/qa/fixtures/backlinks/gsc_linking_sites.sample.csv`。  
未出现页 → `not_in_sample`（非 observed_zero）。

## 3. GSC top linked pages（辅助）

样例：`gsc_top_linked_pages.sample.csv`。不驱动 R4。

## 4. 竞品 CSV（OQ4）

必填 `from_domain,to_url`。导入前 **`domain_norm_v1`**（与 GSC 同：eTLD+1）。

## 5. 域名规范化

见 DATA_DICTIONARY §14 `domain_norm_v1`；golden：`domain_norm_golden.json`。

## 6. Freshness（D31 / D36）

- full_snapshot：缺 `source_snapshot_date` → unknown → R4 blocked。  
- incremental **优先级：** ① 行级合法最近可见 `last_seen_at_source` → ② job `source_snapshot_date` → ③ unknown。  
- 首次发现日 ≠ last-seen 时不得用该列作 ①。  
- 未来/非法/超偏日期 → 422 或行 unknown（不得 fresh）。  
- **禁止** `created_at` / `imported_at` / `last_observed_at` 刷 fresh。  
- τ：OQ5 `tau_snap_days=30` / `tau_edge_days=90`。

## 7. 发布与 force_reimport

- 经 `backlink_import_scopes` 行锁分配 generation；头切换同事务（Dictionary §0）。  
- 普通：fingerprint 幂等返回原 published。  
- force：新 generation；旧保留；失败不毁旧头；审计 force + head_switch。

## 8. 错误码

| 条件 | 码 |
| --- | --- |
| linking_sites 缺 from_domain/to_url | 422 |
| top_linked 声称可 R4 | 422 `insufficient_export_kind` |
| gsc observed_zero | invariant |
| 域规范化失败 | 422 |
| >20MB / 坏编码 | 422 |
