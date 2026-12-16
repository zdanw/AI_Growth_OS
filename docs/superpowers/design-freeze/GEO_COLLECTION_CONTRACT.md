# GEO_COLLECTION_CONTRACT（编制稿 · PRE-REVIEW · r5）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN  
**对齐：** OQ-FINAL-1 · D17/D20/D24/D26 · OPENAPI run 生命周期

## 1. Platforms（OQ2）

默认：`chatgpt`, `gemini`。枚举：`chatgpt|gemini|perplexity|other`。

## 2. Run 生命周期

```
open  --(采集 slots)--→  POST /close  →  closed  →  geo_parse 队列  →  metrics/findings
         ↘ failed
```

- 创建：`POST /geo/runs` + **强制 Idempotency-Key**；slots 全 pending。  
- close：见 OPENAPI；入队 `geo_parse`。  
- 关闭后禁止 PUT answer / 改 slot（422 `run_not_open`）。

## 3. 槽位状态机（D17）

```
pending → captured | unavailable | skipped
终态不可回 pending
```

非法 → 422 `invalid_slot_transition`。事件：`geo_slot_status_events`。

## 4. Citation（D20/D24/D26）

| status | 规则 |
| --- | --- |
| confirmed_site | URL 命中本站 |
| confirmed_none | complete 列表无本站；或 manual+by/at/note |
| unresolved | 默认；空列表；partial/unknown |

判定变更 → **append** `geo_citation_verification_events`，再更新当前列。  
正文 / cited_urls：**write-once**。

## 5. 指标（OQ6）

close+parse 后计算；per-metric grade。

## 6. 错误码

| 条件 | 码 |
| --- | --- |
| 缺 Idempotency-Key | 422 idempotency_key_required |
| 非法 slot 迁移 | 422 invalid_slot_transition |
| close 时仍有 pending（未 allow_partial） | 422 pending_slots_remain |
| 改正文 | 409 write_once |
| manual 缺字段 | 422 |
| partial 标 confirmed_none | 422 |
