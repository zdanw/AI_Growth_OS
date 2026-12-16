# QUEUE_CONTRACTS_PHASE3（编制稿 · PRE-REVIEW）

**状态：** DRAFT — append-only 相对二期队列契约。

| 队列 | 用途 | 并发 |
| --- | --- | --- |
| backlink_import | 解析 CSV→published/failed | 全局≤2；每站 1 |
| geo_parse | run close 后解析 | 每站 1 |

- 入队失败：job→failed（同一期）。  
- 租约/fencing：同二期 diagnosis 模式。  
- GEO 任务生成：仅 `geo_tasks_enabled` 后入 suggestion 队列。  
