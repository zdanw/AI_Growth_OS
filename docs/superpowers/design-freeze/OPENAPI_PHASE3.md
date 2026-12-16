# OPENAPI_PHASE3（编制稿 · PRE-REVIEW · r7）

**状态：** **M0 FROZEN**  
**前缀：** `/api/v1/sites/{site_id}` · **Auth：** JWT

---

## 1. Backlinks

同 r5：`POST /backlinks/imports`；`GET` edges / page-observations / coverage / opportunities。  
edges 返回 `from_domain`（normalized）、`from_domain_raw`、`psl_version`、`freshness_status`。

---

## 2. Question Bank

同 r5：创建 / 列表 / 版本 / publish。

---

## 3. GEO Runs

### POST /geo/runs — **强制幂等 + 请求指纹（D33）**

**Headers：** `Idempotency-Key` **必填非空**（缺 → 422 `idempotency_key_required`）。

**Body：** `{ "bank_version_id": "uuid", "platforms": ["chatgpt","gemini"] }`

**`request_fingerprint`：** 服务端计算  
`sha256_v1(canonical_json({bank_version_id, platforms}))`，`platforms` 按集合语义去重排序。

| 情况 | 响应 |
| --- | --- |
| 新 key | 201/200 创建 run=`open` + pending slots；存 key + fingerprint |
| 同 key **且** 同 fingerprint | 200 原 run；`idempotent_replay=true` |
| 同 key **不同** fingerprint | **409** `idempotency_key_conflict` |
| **并发**同 key 同 fingerprint | UK 冲突 → 再读；同指纹返回原 Run；**禁止**第二套 slots |
| **并发**同 key 不同 fingerprint | UK 胜者写入后，败者再读 → **409** |

**200/201：** `{ run_id, status, expected_slots, completion_status, request_fingerprint, idempotent_replay }`

### GET /geo/runs · GET /geo/runs/{run_id} · GET …/slots

同前；详情含 `completion_status`、pending 计数、`parse_job` 摘要（若有）。

### PUT …/answer · PATCH …/slot

仅 `run.status=open` 且 slot 允许迁移。

### POST /geo/runs/{run_id}/close（D32 + D30）

**前置：** `open`。  
**Body：** `{ "allow_partial": false }`（默认 false）。

| 条件 | 结果 |
| --- | --- |
| 无 pending | `completion_status=complete`；run→`closed` |
| 有 pending 且 `allow_partial≠true` | **422** `pending_slots_remain` |
| 有 pending 且 `allow_partial=true` | `completion_status=**partial**`；**保留 pending**；**不得**批量改 skipped；run→`closed` |

Close **同事务**插入 `geo_parse_jobs(status=queued)`。  
Close 后：任何 slot 写操作 → 422 `run_not_open`（含原 pending）。

**200：** `{ run_id, status:"closed", completion_status, parse_job_id, parse_job_enqueued:true }`

**skipped：** 仅允许采集期对单 slot 的显式 PATCH（人工+审计）；**close 不替代 skipped**。

### Citation / metrics / findings

同 r5；metrics 在 parse job `succeeded` 后可用。  
`metric_grade=official` **要求** `completion_status=complete`（partial → 至多 observational）。

---

## 4. Agent

同前；`403 geo_tasks_disabled` 直至迁移 F。

---

## 5. 错误码

`idempotency_key_required` | `idempotency_key_conflict` | `invalid_slot_transition` | `write_once` | `run_not_open` | `pending_slots_remain` | **`site_busy`（409，删站/忙冲突，对齐一期）**
