# DATA_DICTIONARY_PHASE3（三期增量 · 编制稿）

**状态：** **PRE-REVIEW DRAFT** — 非 FROZEN  
**性质：** 一/二期字典 **零修改**；append-only。  
**权威对齐：** 设计 v0.4 + v0.4.1（D17–D20）。

**通用：** uuid PK；timestamptz；site_id FK CASCADE；复合 UK 含 site_id。

---

## 1. `backlink_import_jobs`

| 字段 | 类型 | null | 说明 |
| --- | --- | --- | --- |
| id | uuid | no | PK；UK (site_id, id) |
| site_id | uuid | no | |
| source_provider | text | no | gsc\|competitor_csv\|manual_csv\|gsc_api |
| import_mode | text | no | full_snapshot\|incremental_merge |
| extraction_scope | jsonb | no | |
| extraction_scope_hash | text | no | sha256_v1 |
| scope_hash_algorithm | text | no | 'sha256_v1' |
| competitor_key | text | yes | |
| is_sampled | bool | no | gsc 默认 true |
| source_snapshot_date | date | yes | |
| file_fingerprint | text | no | |
| force_reimport | bool | no | default false |
| generation | int | yes | published 时赋值 |
| status | text | no | queued\|running\|failed\|published\|rolled_back |
| row_count / error_summary | int/text | yes | |
| lease_* / attempt_* | … | | 同二期 job 模式 |
| created_at / published_at | timestamptz | | |

**UK 幂等：** `(site_id, source_provider, extraction_scope_hash, coalesce(competitor_key,''), file_fingerprint)` WHERE status='published'（force 除外另册）。

## 2. `backlink_edges`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id, site_id | uuid | |
| generation | int | no |
| import_job_id | uuid | 复合 FK jobs |
| extraction_scope_hash | text | no |
| source_provider | text | no |
| competitor_key | text | yes |
| from_domain, from_url, to_url | text | to_url NOT NULL |
| to_url_identity_id | uuid | yes |
| anchor | text | yes |
| first_observed_at / last_observed_at | timestamptz | no |
| last_seen_at_source | timestamptz | yes |
| freshness_status | text | fresh\|stale\|unknown |
| raw_row_hash | text | no |

**UK：** `(site_id, generation, raw_row_hash)` 或 `(site_id, generation, from_domain, to_url)`（字典实现时二选一写死，推荐含 raw_row_hash）。

## 3. `backlink_page_observations`

UK `(site_id, generation, url_identity_id)`  
`page_observation_status` ∈ observed_with_links\|not_in_sample\|unknown\|observed_zero  
**CHECK：** source_provider='gsc' ⇒ status ≠ 'observed_zero'

## 4. `backlink_coverage`

隔离 UK：`(site_id, source_provider, extraction_scope_hash, coalesce(competitor_key,''), generation)`  
`is_current` bool — 仅当该 generation=`published` 头时为 true（应用+部分唯一：每隔离键至多一个 is_current）。

## 5. `backlink_competitor_sets`

competitor_key, label, import_job_id, generation, provider…

---

## 6. `geo_question_bank_versions`

不可变 questions jsonb；status draft\|published\|superseded；同二期 config 发布模式。

## 7. `geo_collection_runs`

bank_version_id；platforms text[]；expected_slots int；completion_status complete\|partial\|open\|parsing\|failed；result_snapshot_id；lease 字段。

## 8. `geo_collection_slots`（D17）

| 字段 | 说明 |
| --- | --- |
| id, site_id, run_id | |
| question_id, platform | |
| slot_status | pending\|captured\|unavailable\|skipped |
| status_reason | yes |
| updated_at / updated_by | |

**UK：** `(run_id, question_id, platform)`；UK `(site_id, id)`。

## 9. `geo_raw_answers`

| 字段 | 说明 |
| --- | --- |
| slot_id | UK；FK slots；**仅 captured** |
| answer_text | no |
| cited_urls | jsonb not null default [] |
| citation_status | confirmed_site\|confirmed_none\|unresolved |
| citation_evidence_source | cited_urls\|answer_text\|manual |
| citations_verified | bool |
| verified_by | uuid yes（manual 必填） |
| citation_verified_at | timestamptz yes |
| parser_version | text |
| parse_status | pending\|ok\|failed |
| write-once | 触发器 |

## 10. `geo_run_result_snapshots`

write-once jsonb：指标中间结果、per-metric grades、覆盖率。

## 11. `geo_findings`

无 causal_layer；site_id+identity；status 同诊断 finding 子集。

---

## 12. `agent_tasks` 增量（D18）

**新增列：** source_kind；seo_finding_id；geo_finding_id（迁移见 AGENT 增量）。  
**task_type CHECK 扩展：** 保留二期三类 + `backlink_need_brief|backlink_opportunity_brief|geo_mention_brief|geo_citation_brief|geo_competitor_brief`。  
**部分 UK：** 见设计 D18。  
**finding_id：** 迁移中改为可空；GEO 行 NULL。

---

## 13. 触发器 / 删除

- answers / snapshots / evidence 物化：write-once。  
- 删站：CASCADE 三期表（retention 文档）。  
