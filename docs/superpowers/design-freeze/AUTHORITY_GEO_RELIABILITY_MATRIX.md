# AUTHORITY_GEO_RELIABILITY_MATRIX（编制稿 · r4 · ≥35）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN  
**计数：** 下列 **36** 条（正式冻结前禁止少计）。

| ID | 场景 | 期望 | Fixture |
| --- | --- | --- | --- |
| B1 | 页不在 linking_sites | not_in_sample；NEED 不 hit | `gsc_linking_sites.sample.csv` 缺页 |
| B2 | GSC observed_zero | invariant 拒绝 | 合成 |
| B3 | 两 scope 交替导入 | coverage 头互不覆盖 | 双 scope JSON |
| B4 | failed generation | 不为当前头 | job status=failed |
| B5 | 同 fingerprint 普通重导 | 返回原 published | 同文件两 POST |
| B6 | force_reimport | 新 generation；UK 不挡 | force=true |
| B7 | incremental 旧边未再出现 | 保留；可 stale | merge 夹具 |
| B8 | stale 边参与 NEED | blocked(backlink_stale) | freshness=stale |
| B9 | 证据物化后 UPSERT | 旧报告不变 | diagnosis snapshot |
| B10 | 仅 top_linked 无 linking_sites | NEED blocked；域计数 null | `gsc_top_linked_pages.sample.csv` |
| B11 | linking_sites 真域计数 | example.com domains=3 | `gsc_linking_sites.sample.csv` |
| B12 | 哨兵域不计 NEED | `_gsc_aggregate_` 忽略 | 合成 |
| B13 | 同 generation 号不同 scope | 两 scope 各 generation=1 不冲突 | 双 scope |
| B14 | GAP 本站无 linking_sites | blocked(site_linking_sites_missing) | 仅 competitor |
| B15 | GAP 候选机会 | C∖S 产出 opportunity | competitor + linking |
| B16 | rolled_back 不为头 | is_current 跳过 | 合成 |
| G1 | pending 关闭 | partial | slots |
| G2 | pending 无 answer | 计 E 不计 A | slots |
| G3 | 空 cited_urls | unresolved | `sample_run_answers.json` gemini |
| G4 | Visibility 2/12 | C/Nc=2/12 | 合成 20 槽 |
| G5 | Mention official Citation observational | 分指标 grade | 合成 |
| G6 | write-once answer 改正文 | 409 | API |
| G7 | confirmed_none 需 complete 列表 | partial→不可 none | 合成 |
| G8 | manual none 缺 note | 422 | API |
| G9 | manual none 缺 verified_by | 422 | API |
| G10 | slot pending→captured | 事件审计 | slots events |
| G11 | slot→skipped | 无 answer 行 | slots |
| G12 | 非法 skipped→pending | 422 | 状态机 |
| A1 | UK 前插 GEO | 禁止 | 迁移门禁 |
| A2 | UK 后并发双 GEO | 第二条失败 | 双 worker |
| A3 | SEO 回填 source_kind | seo_finding | 迁移 |
| A4 | 跨站 finding | FK 失败 | 双 site |
| A5 | GEO 写入开关关闭 | 403 geo_tasks_disabled | API |
| A6 | 新 task_type 旧 CHECK | 迁移后才允许 | Alembic |
| C1 | CSV >20MB | 422 | 大文件 |
| C2 | 坏编码 | 422 | latin1 文件 |
| C3 | linking_sites 缺 from_domain | 422 | 坏 CSV |
| C4 | top_linked 声称可 R4 | 422 insufficient_export_kind | API |

**合计：36。** 实现验收须引用 Fixture 列。
