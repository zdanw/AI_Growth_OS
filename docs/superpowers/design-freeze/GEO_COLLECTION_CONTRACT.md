# GEO_COLLECTION_CONTRACT（编制稿 · PRE-REVIEW · r6）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN  
**对齐：** D17/D20/D24/D26/**D30/D32/D33/D35**

## 1. Platforms（OQ2）

默认：`chatgpt`, `gemini`。枚举：`chatgpt|gemini|perplexity|other`。

## 2. Run vs Parse（D30 / D32）

```
geo_runs:     open ──close──→ closed | failed
geo_parse_jobs:        queued → running → succeeded | failed
```

- 创建：强制 Idempotency-Key + request_fingerprint（D33）。  
- close：结算 completion；同事务建 parse job。  
- **Partial close：** 保留 pending；completion=`partial`；关闭后 pending 只读冻结。  
- **Complete：** 关闭时零 pending。  
- skipped：仅显式 PATCH，不由 close 批量产生。

## 3. 槽位状态机（D17）

`pending → captured | unavailable | skipped`；终态不可回。  
非法 → 422。事件：`geo_slot_status_events`。

## 4. Completion × Official grade

| completion | Answer 覆盖率 | Official 资格 |
| --- | --- | --- |
| complete | 按终态槽位 | 可参与 official（仍过 τ_*） |
| partial | 分母=E；pending 不计 A | **不得** official；observational only |

## 5. Citation

同 r5；变更走 `geo_citation_verification_events`。

## 6. 错误码

| 条件 | 码 |
| --- | --- |
| 缺 Idempotency-Key | 422 idempotency_key_required |
| 同 key 不同 fingerprint | 409 idempotency_key_conflict |
| close 有 pending 且未 allow_partial | 422 pending_slots_remain |
| close 后写 slot | 422 run_not_open |
| 非法迁移 / 改正文 / manual 缺字段 | 同前 |
