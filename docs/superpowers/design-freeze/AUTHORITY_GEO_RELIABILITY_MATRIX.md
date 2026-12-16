# AUTHORITY_GEO_RELIABILITY_MATRIX（编制稿 · PRE-REVIEW）

**状态：** DRAFT — 目标 ≥35 场景；非 FROZEN

| ID | 场景 | 期望 |
| --- | --- | --- |
| B1 | 页不在 GSC CSV | not_in_sample；NEED 不 hit |
| B2 | GSC 试图 observed_zero | 拒绝/invariant |
| B3 | 两 scope 交替导入 | coverage 头互不覆盖 |
| B4 | failed generation | 不成为当前头 |
| B5 | 同 fingerprint 重导 | 返回原 published job |
| B6 | force_reimport | 新 generation + 审计 |
| B7 | incremental 旧边未再出现 | 保留；freshness 可 stale |
| B8 | stale 边参与 NEED | blocked(backlink_stale) |
| B9 | 证据物化后 UPSERT | 旧报告不变 |
| G1 | pending 关闭 | partial |
| G2 | 无 answer 的 pending | 计入 E 不计 A |
| G3 | 空 cited_urls | unresolved；非 confirmed_none |
| G4 | Visibility 例 2 site / 8 unr / 10 none | C/Nc=2/12 |
| G5 | Mention official 且 Citation observational | 分指标展示 |
| G6 | write-once answer 修改 | 409 |
| A1 | UK 前插 GEO | 禁止 |
| A2 | UK 后并发双 GEO 任务 | 第二条失败 |
| A3 | SEO 回填后 source_kind | seo_finding |
| A4 | 跨站 finding | FK 失败 |
| C1 | CSV >20MB | 422 |
| C2 | 坏编码 | 422 |

（正式冻结前补全至矩阵声明规模并加夹具 ID。）
