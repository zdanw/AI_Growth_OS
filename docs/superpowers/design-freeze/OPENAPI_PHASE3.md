# OPENAPI_PHASE3（编制稿 · PRE-REVIEW · r5）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN  
**前缀：** `/api/v1/sites/{site_id}` · **Auth：** JWT（同一期）

---

## 1. Backlinks

### POST /backlinks/imports

multipart；字段同 r4（file, source_provider, export_kind, import_mode, extraction_scope, competitor_key?, force_reimport?, source_snapshot_date?）。

**200：** `{ job_id, status, generation?, extraction_scope_hash, deduped_from_job_id }`  
错误：`validation_error` | `insufficient_export_kind` | `not_found`。

### GET /backlinks/edges · /page-observations · /coverage · /opportunities

按完整 scope（`scope_hash` 或 `current=true`）；edges 含 `freshness_status`、规范化 `from_domain`。

---

## 2. Question Bank

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/geo/question-banks` | 创建 draft bank（questions[]） |
| GET | `/geo/question-banks` | 列表 |
| GET | `/geo/question-banks/{bank_id}` | 详情 |
| POST | `/geo/question-banks/{bank_id}/versions` | 新 version（draft） |
| POST | `/geo/question-bank-versions/{id}/publish` | draft→published；旧 published→superseded |
| GET | `/geo/question-bank-versions/{id}` | 读 version+questions |

错误：非法状态 422；跨站 404。

---

## 3. GEO Runs 生命周期

### POST /geo/runs — **强制幂等**

**Headers：** `Idempotency-Key: <string>` **必填**（缺 → 422 `idempotency_key_required`）。

**Body：** `{ "bank_version_id": "uuid", "platforms": ["chatgpt","gemini"] }`

**行为：** 创建 run=`open` + 全量 pending slots；同站同 key 重放 → **200 原 run**（不新建 slots）。

**200：** `{ run_id, status, expected_slots, completion_status, idempotent_replay: bool }`

### GET /geo/runs

Query：`status`, `limit`, `cursor` → run 摘要列表。

### GET /geo/runs/{run_id}

详情：status、completion、slot 计数（pending/captured/unavailable/skipped）、bank_version_id、closed_at。

### GET /geo/runs/{run_id}/slots

列表：slot_id, question_id, platform, slot_status；可选 `include_answer=true`。

### PUT /geo/runs/{run_id}/slots/{slot_id}/answer

Body：`answer_text`, `cited_urls`, `citation_list_completeness`。pending→captured。

### PATCH /geo/runs/{run_id}/slots/{slot_id}

Body：`slot_status` ∈ unavailable|skipped；`status_reason`。仅自 pending。

### POST /geo/runs/{run_id}/close  ★ 队列触发点

**前置：** run=`open`。  
**行为：**  
1. 结算 completion：无 pending → `complete`；仍有 pending → **422** `pending_slots_remain`（或产品允许强制 close→`partial`：**MVP 允许** body `{ "allow_partial": true }` 将剩余 pending 标 skipped 后 close）。  
2. run → `closed`；写 `closed_at`。  
3. **入队** `geo_parse`（Queue）。  

**200：** `{ run_id, status: "closed", completion_status, parse_job_enqueued: true }`

### POST /geo/runs/{run_id}/slots/{slot_id}/citation-verify

Manual 确认；写 answer 当前列 + **append** `geo_citation_verification_events`。

### GET /geo/runs/{run_id}/slots/{slot_id}/citation-events

验证事件时间线（审计只读）。

### GET /geo/runs/{run_id}/metrics

close+parse 后可用；per-metric value/grade + Nc/Mc。

### GET /geo/findings

Query：`run_id?`, `rule_id?`, `status?`, cursor。GEO 诊断只读。

---

## 4. Agent

既有 approve/dismiss；`source_kind` / 多态 FK。  
GEO 写入：`403 geo_tasks_disabled` 直至迁移 F。

---

## 5. 幂等 / 权限 / 错误

| 接口 | Idempotency-Key |
| --- | --- |
| POST /geo/runs | **强制** |
| POST /backlinks/imports | 可选（另有 fingerprint UK） |
| 其他写 | 建议 |

跨站 → 404。  
常见码：`invalid_slot_transition` | `write_once` | `idempotency_key_required` | `run_not_open` | `pending_slots_remain` | `jobs_in_flight`。
