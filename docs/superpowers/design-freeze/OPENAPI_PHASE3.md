# OPENAPI_PHASE3（编制稿 · PRE-REVIEW）

**状态：** DRAFT — 非 FROZEN  
**前缀：** `/api/v1/sites/{site_id}`  
**认证：** 同一期 JWT。

## Backlinks

| Method | Path | 说明 |
| --- | --- | --- |
| POST | /backlinks/imports | multipart；必填 import_mode, source_provider；幂等 fingerprint |
| GET | /backlinks/imports | 列表 |
| GET | /backlinks/imports/{id} | |
| GET | /backlinks/edges | query: generation\|current |
| GET | /backlinks/page-observations | |
| GET | /backlinks/coverage | 按 scope_hash |
| GET | /backlinks/opportunities | 候选机会只读 |

错误：422 validation；409 force 冲突；404 跨站。

## GEO

| Method | Path | 说明 |
| --- | --- | --- |
| GET/POST | /geo/question-banks | |
| POST | /geo/question-banks/{id}/publish | |
| POST | /geo/runs | 创建 slots |
| GET | /geo/runs/{id} | 含 slots |
| PATCH | /geo/runs/{id}/slots/{slot_id} | status→unavailable/skipped |
| PUT | /geo/runs/{id}/slots/{slot_id}/answer | captured + cited_urls |
| POST | /geo/runs/{id}/close | complete\|partial 规则 |
| GET | /geo/runs/{id}/metrics | per-metric grade |
| GET | /geo/findings | |

## Agent

既有路径；body/响应增加 source_kind；GEO 任务在写入开关开启前返回 403 `geo_tasks_disabled`。

## Diagnosis

既有；层 6 真规则响应。
