# OPENAPI_PHASE3（编制稿 · PRE-REVIEW · r4）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN  
**前缀：** `/api/v1/sites/{site_id}` · **Auth：** JWT（同一期）

## 1. POST /backlinks/imports

**Content-Type:** multipart/form-data  

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| file | yes | CSV ≤20MB |
| source_provider | yes | gsc\|competitor_csv\|manual_csv |
| export_kind | yes | gsc_linking_sites\|gsc_top_linked_pages\|competitor_csv\|manual_csv |
| import_mode | yes | full_snapshot\|incremental_merge |
| extraction_scope | yes | JSON 字符串；须含 export_kind |
| competitor_key | 条件 | competitor 必填 |
| force_reimport | no | default false |
| source_snapshot_date | 建议 | date |

**200 响应：**

```json
{
  "job_id": "uuid",
  "status": "queued|published",
  "generation": 1,
  "extraction_scope_hash": "hex",
  "deduped_from_job_id": null
}
```

幂等命中时 `deduped_from_job_id` 非 null，status=published。

| 错误 | HTTP | code |
| --- | --- | --- |
| 缺字段/列 | 422 | validation_error |
| export_kind 不足以支撑 R4 | 422 | insufficient_export_kind |
| 超大/编码 | 422 | validation_error |
| 跨站 | 404 | not_found |

## 2. GET /backlinks/edges

Query：`scope_hash`（必填或与 current=true）；`generation`；`export_kind`；`limit/cursor`。  
**200：** `{ items:[{from_domain,to_url,export_kind,freshness_status,...}], next_cursor }`

## 3. GET /backlinks/page-observations

Query：同 scope；**200** 含 `has_linking_sites_sample`, `referring_domain_count`, `page_observation_status`。

## 4. GET /backlinks/coverage · /opportunities

coverage：按完整 scope 返回 is_current。  
opportunities：候选 GAP 只读预览（非 finding）。

## 5. GEO

**POST /geo/runs** body：`{ bank_version_id, platforms[] }` → 创建 pending slots。  

**PATCH .../slots/{id}** body：`{ slot_status, status_reason }` — 仅 pending→unavailable|skipped。  

**PUT .../slots/{id}/answer** body：

```json
{
  "answer_text": "...",
  "cited_urls": ["https://..."],
  "citation_list_completeness": "complete|partial|unknown"
}
```

**POST .../citation-verify**（可选）body：manual 确认字段（note/by 由服务端取当前用户）。  

**GET .../metrics** → per-metric value + grade + Nc/Mc。  

| 错误 | code |
| --- | --- |
| 非法槽位迁移 | 422 invalid_slot_transition |
| 改正文 | 409 write_once |
| manual 缺注 | 422 |

## 6. Agent

既有 approve/dismiss/…；响应含 `source_kind`, `seo_finding_id`, `geo_finding_id`。  
GEO 创建：`403 geo_tasks_disabled` 直至迁移门禁 F。

## 7. 幂等 / 权限

写操作：`Idempotency-Key` 可选（同二期建议）。  
仅站点管理员 JWT；跨站 404。
