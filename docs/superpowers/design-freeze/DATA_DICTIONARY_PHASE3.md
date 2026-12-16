# DATA_DICTIONARY_PHASE3（三期增量 · 编制稿）

**状态：** **PRE-REVIEW DRAFT** — 非 FROZEN（含 r4 补丁）  
**性质：** 一/二期字典 **零修改**；append-only。  
**对齐：** 设计 v0.4.1 + r4 补丁（scope UK / force_reimport / GSC export_kind / citation 审计）。

**通用：** uuid PK；timestamptz；site_id FK CASCADE。

**Scope 身份（所有外链表共用）：**  
`scope_id` 逻辑键 = `(source_provider, extraction_scope_hash, coalesce(competitor_key,''))`  
**generation 编号范围：** 在 `(site_id, scope_id)` 内从 1 递增；**不同 scope 的 generation 互不相关**。

---

## 1. `backlink_import_jobs`

| 字段 | 类型 | null | 说明 |
| --- | --- | --- | --- |
| id | uuid | no | PK；UK (site_id, id) |
| site_id | uuid | no | |
| source_provider | text | no | gsc\|competitor_csv\|manual_csv\|gsc_api |
| export_kind | text | no | 见 Import Contract：`gsc_top_linked_pages`\|`gsc_linking_sites`\|`competitor_csv`\|`manual_csv` |
| import_mode | text | no | full_snapshot\|incremental_merge |
| extraction_scope | jsonb | no | 须含 export_kind、目标页集合等 |
| extraction_scope_hash | text | no | sha256_v1 |
| scope_hash_algorithm | text | no | sha256_v1 |
| competitor_key | text | yes | |
| is_sampled | bool | no | |
| source_snapshot_date | date | yes | |
| file_fingerprint | text | no | |
| force_reimport | bool | no | default false |
| generation | int | yes | 仅 published 赋值；**scope 内**递增 |
| status | text | no | queued\|running\|failed\|published\|rolled_back |
| row_count / error_summary | | yes | |
| lease_* | | | 同二期 |
| created_at / published_at | timestamptz | | |

**幂等部分 UK（普通导入）：**

```sql
UNIQUE (
  site_id, source_provider, extraction_scope_hash,
  coalesce(competitor_key,''), file_fingerprint
) WHERE status = 'published' AND force_reimport IS NOT TRUE
```

**强制重导：** `force_reimport=true` 的行 **不进入** 上式 UK；可新建 published generation；必须写 audit `backlink.force_reimport`（含旧 job_id、新 generation）。

**Generation 分配：** `SELECT coalesce(max(generation),0)+1 FROM backlink_import_jobs WHERE site_id=? AND source_provider=? AND extraction_scope_hash=? AND coalesce(competitor_key,'')=? AND status='published' FOR UPDATE`（对 sites 或 scope 锁）。

## 2. `backlink_edges`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id, site_id | uuid | |
| source_provider | text | no |
| extraction_scope_hash | text | no |
| competitor_key | text | yes |
| generation | int | no |
| import_job_id | uuid | 复合 FK |
| export_kind | text | no |
| from_domain | text | no；**禁止**对 `gsc_linking_sites`/`competitor_csv` 使用哨兵 |
| from_url / to_url | text | to_url NOT NULL |
| to_url_identity_id | uuid | yes |
| anchor | text | yes |
| external_link_count | int | yes；仅 top_linked 元数据，**不**作 R4 域计数 |
| first_observed_at / last_observed_at | timestamptz | no |
| last_seen_at_source | timestamptz | yes |
| freshness_status | text | fresh\|stale\|unknown |
| raw_row_hash | text | no |

**UK（冻结）：**

```text
UNIQUE (
  site_id, source_provider, extraction_scope_hash,
  coalesce(competitor_key,''), generation, raw_row_hash
)
```

**R4 可用边：** `export_kind IN ('gsc_linking_sites','competitor_csv','manual_csv')` 且 `from_domain` 非 `_gsc_aggregate_`。

## 3. `backlink_page_observations`

| 字段 | 说明 |
| --- | --- |
| source_provider, extraction_scope_hash, competitor_key, generation | scope 身份 |
| url_identity_id | |
| page_observation_status | observed_with_links\|not_in_sample\|unknown\|observed_zero |
| referring_domain_count | int yes；仅 linking_sites 可算；否则 null |
| has_linking_sites_sample | bool | 是否存在≥1 条 R4 可用边指向该页 |

**UK：**

```text
UNIQUE (
  site_id, source_provider, extraction_scope_hash,
  coalesce(competitor_key,''), generation, url_identity_id
)
```

**CHECK：** `source_provider='gsc' ⇒ page_observation_status <> 'observed_zero'`

## 4. `backlink_coverage`

UK：`(site_id, source_provider, extraction_scope_hash, coalesce(competitor_key,''), generation)`  
`is_current`：每 scope 至多一个 true（部分唯一 WHERE is_current）。  
仅 **published** generation 可 is_current。

## 5. `backlink_competitor_sets`

不变；generation 同 scope 语义。

---

## 6–8. GEO banks / runs / slots

同前；**slots 状态机**见 GEO Contract。  
Slots 审计：`geo_slot_status_events`（append-only：slot_id, from_status, to_status, actor_user_id, reason, created_at）。

## 9. `geo_raw_answers`

| 字段 | 说明 |
| --- | --- |
| slot_id | UK；仅 captured |
| answer_text | write-once |
| cited_urls | jsonb write-once |
| citation_status | confirmed_site\|confirmed_none\|unresolved |
| citation_evidence_source | cited_urls\|answer_text\|manual |
| citation_list_completeness | **complete\|partial\|unknown** |
| citations_verified | bool |
| verified_by | uuid；manual 必填 |
| citation_verified_at | timestamptz；manual 必填 |
| citation_verification_note | text；**manual 必填非空** |
| parser_version | 自动确认必填 |
| parse_status | pending\|ok\|failed |

**CHECK：**  
`citation_evidence_source='manual' ⇒ verified_by IS NOT NULL AND citation_verified_at IS NOT NULL AND length(trim(citation_verification_note))>0`  
`citation_status='confirmed_none' AND citation_evidence_source='cited_urls' ⇒ citation_list_completeness='complete'`

人工确认 **不得** UPDATE answer_text / cited_urls（write-once）；仅可写 citation_* 审计列（允许一次从 unresolved→confirmed_* 的受控更新，或强制新 answer 版本——MVP：**citation 判定列可二次写入，正文不可变**）。

## 10–12. snapshots / findings / agent_tasks

同前；Agent 部分 UK 与 D18 不变。

## 13. scope_hash 规范化（sha256_v1）

1. JSON 对象键按 Unicode 码点排序；递归对象。  
2. 数组保序。  
3. 字符串 NFC。  
4. 数字：禁止 NaN/Infinity；整数不带小数点；小数去掉尾随 0 但保留至少一位小数若曾为小数？**冻结：仅允许 JSON integer 与有限 decimal 以规范化十进制字符串（无科学计数、无尾随 0、有小数则至少一位）。** 实现夹具见 fixtures。  
5. bool / null 标准 JSON。  
6. UTF-8 → SHA-256 小写 hex。  
7. `extraction_scope` 必须含 `export_kind`。
