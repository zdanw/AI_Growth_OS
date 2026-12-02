# OpenAPI 冻结契约（摘要 + 必填语义）

**状态：** 设计冻结稿 — 完整 JSON Schema 可在本文件扩写；下列为 **不得偏离** 的端点与语义。T14/T16 只实现。

**通用：**

- Base：`/api/v1`  
- 认证：Bearer JWT（除 `/health`、`/api/v1/auth/login`）  
- 多站点：凡站点资源路径或 query **必须**可解析 `site_id`；缓存 key 含 `siteId`  
- 错误：`{ "error": { "code": string, "message": string, "details"?: object } }`  
- 分页：`limit`(默认 50, max 200)、`cursor`；响应 `next_cursor`  
- `schema_version`：值 API 响应顶层必含  

## 端点一览

| Method | Path | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/health` | public | `{status}` |
| POST | `/api/v1/auth/login` | public | `{access_token}`；错密 → 401 `invalid_credentials` |
| GET/POST | `/api/v1/sites` | admin | CRUD 列表/创建 |
| GET/PATCH/DELETE | `/api/v1/sites/{site_id}` | admin | 删站：先 audit；冲突 running job → 409 `site_busy` |
| GET | `/api/v1/sites/{site_id}/google/binding` | admin | 含 property/timezone/currency/binding_version |
| POST | `/api/v1/sites/{site_id}/google/oauth/start` | admin | 返回 authorize URL；state 一次性 |
| GET | `/api/v1/sites/{site_id}/google/oauth/callback` | admin | 单事务；重放 → 400 |
| POST | `/api/v1/sites/{site_id}/google/disconnect` | admin | 删本地 token |
| POST | `/api/v1/sites/{site_id}/google/revoke` | admin | 尝试 revoke；失败不恢复 token |
| GET/PUT | `/api/v1/sites/{site_id}/business-profile` | admin | 变更 → 新 SiteConfigVersion |
| GET/PUT | `/api/v1/sites/{site_id}/money-pages` | admin | |
| GET/PUT | `/api/v1/sites/{site_id}/conversion-definitions` | admin | 含 necessary 标记、生效区间、value_currency |
| POST | `/api/v1/sites/{site_id}/sync/jobs` | admin | 触发 GSC/GA4；锁冲突 → 409 |
| GET | `/api/v1/sites/{site_id}/sync/jobs` | admin | 列表 |
| GET | `/api/v1/sites/{site_id}/sync/jobs/{job_id}` | admin | |
| POST | `/api/v1/sites/{site_id}/crawl/jobs` | admin | |
| GET | `/api/v1/sites/{site_id}/crawl/jobs` | admin | |
| GET | `/api/v1/sites/{site_id}/data-health` | admin | coverage / partial / failed 摘要 |
| GET | `/api/v1/sites/{site_id}/page-values` | admin | query: `channel`,`window_days`,`only_rankable` |
| GET | `/api/v1/sites/{site_id}/dashboard` | admin | 主榜摘要 |

## `GET page-values` 响应行（冻结字段）

| 字段 | 类型 | 语义 |
| --- | --- | --- |
| url_identity_id | uuid | |
| canonical_url | string | |
| landing_page_realized_value | number\|null | |
| landing_page_realized_value_status | known\|partial\|unknown\|failed | |
| data_completeness | object | |
| is_rankable | bool | 服务端计算 |
| value_currency | char(3) | |
| head_is_stale | bool | true 时不得当默认完整主榜 |
| reasons | string[] | 含 currency_mismatch 等 |

**禁止** 响应含泛化 `value_status`。  
`only_rankable=true`（默认主榜）：仅 `is_rankable && status==known && !head_is_stale`。

## 错误码（常用）

`unauthorized` `forbidden` `not_found` `invalid_credentials` `validation_error` `site_busy` `oauth_state_invalid` `ga4_binding_mismatch` `head_stale` `conflict`
