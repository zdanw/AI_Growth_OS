# GEO_COLLECTION_CONTRACT（编制稿 · PRE-REVIEW · r4）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN  
**对齐：** OQ-FINAL-1 · D17/D20 · r4 citation 审计

## 1. Platforms（OQ2）

默认：`chatgpt`, `gemini`。枚举：`chatgpt|gemini|perplexity|other`。

## 2. 槽位状态机（D17）

```
pending → captured | unavailable | skipped
captured → （终态；不可回 pending）
unavailable / skipped → （终态）
```

非法迁移 → 422 `invalid_slot_transition`。  
每次迁移写 `geo_slot_status_events`。

- Run 创建：全部 slot=`pending`。  
- PUT answer：仅 `pending`→写 answer→`captured`。  
- PATCH unavailable/skipped：仅自 `pending`；无 answer 行。  
- Completion：无 pending → 可 complete；有 pending 关闭 → partial。

## 3. Citation（D20 + r4）

| status | 规则 |
| --- | --- |
| confirmed_site | URL 命中本站（cited_urls 优先） |
| confirmed_none | (a) cited_urls **非空**、**list_completeness=complete**、全部校验且无本站；或 (b) manual + verified_by + verified_at + **non-empty note** |
| unresolved | 默认；**空 cited_urls**；list_completeness≠complete 的自动 none 禁止 |

| 字段 | 规则 |
| --- | --- |
| citation_list_completeness | complete\|partial\|unknown；UI 采集时必选 |
| citation_verification_note | manual 必填 |
| answer_text / cited_urls | write-once 不可被确认覆盖 |

## 4. 指标与阈值（OQ6）

同前表；per-metric grade。

## 5. 错误码

| 条件 | 码 |
| --- | --- |
| 非法状态迁移 | 422 invalid_slot_transition |
| pending 存在时 complete | 422 |
| 改正文 | 409 |
| manual 缺 note/by/at | 422 |
| partial 列表标 confirmed_none | 422 |
