# DATA_DICTIONARY（M0 权威）

**状态：** 草稿 — 须人工评审勾选后冻结。  
**规则：** 每表含字段名/类型/null/默认/含义/UK/索引/FK/ON DELETE。实现以本文件为准。  
**计划摘要 ≠ 本字典。**

---

## 约定

- UUID 主键默认 `gen_random_uuid()`。  
- `timestamptz` 存 UTC。  
- 金额 `numeric(18,4)`。  
- 站点时区日历日用 `date`。  
- ON DELETE 未写明则默认 **RESTRICT**（安全）；仅明确 CASCADE/SET NULL 处例外。

---

## `users`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| email | citext | no | | 唯一登录名 |
| password_hash | text | no | | |
| is_active | bool | no | true | |
| created_at | timestamptz | no | now() | |
| updated_at | timestamptz | no | now() | |

- **UK:** `(email)`  
- **索引:** PK  

## `sites`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| name | text | no | | |
| domain | text | no | | 主域名展示 |
| timezone | text | no | | IANA |
| currency | char(3) | no | | 站点展示/价值币种 |
| allowed_hosts | text[] | no | '{}' | 爬虫允许 Host |
| created_at | timestamptz | no | now() | |
| updated_at | timestamptz | no | now() | |

- **UK:** `(domain)`  
- **删除:** 业务子表 CASCADE；`audit_events` **不** cascade  

## `google_credentials`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK → sites ON DELETE CASCADE |
| encrypted_refresh_token | text | yes | null | 断连后 null |
| encrypted_access_token | text | yes | null | |
| token_expiry | timestamptz | yes | null | |
| scopes | text[] | no | '{}' | |
| created_at | timestamptz | no | now() | |
| updated_at | timestamptz | no | now() | |

- **UK:** `(site_id)` 一期一站点一凭证  

## `site_google_bindings`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | **PK** |
| site_id | uuid | no | | FK sites CASCADE |
| gsc_site_url | text | yes | null | GSC property |
| ga4_property_id | text | yes | null | |
| ga4_property_currency | char(3) | yes | null | |
| ga4_property_timezone | text | yes | null | IANA |
| binding_version | int | no | | 站点内递增 |
| valid_from | timestamptz | no | now() | |
| valid_to | timestamptz | yes | null | null=当前 |
| created_at | timestamptz | no | now() | |

- **UK:** `(site_id, binding_version)`  
- **UK:** `(site_id, binding_version, id)`  
- **禁止 UPDATE** 口径字段；变更 → 新行  

## `oauth_states`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| state | text | no | | PK；GETDEL |
| site_id | uuid | no | | |
| user_id | uuid | no | | |
| expires_at | timestamptz | no | | |
| created_at | timestamptz | no | now() | |

## `identity_rule_versions`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK CASCADE |
| version | int | no | | |
| rules_json | jsonb | no | | |
| normalization_algorithm_version | text | no | | 如 norm-v1 |
| rules_hash | text | no | | |
| created_at | timestamptz | no | now() | |

- **UK:** `(site_id, version)`  
- **禁止** UPDATE/DELETE；被快照引用 ON DELETE RESTRICT  

## `url_relation_versions`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK CASCADE |
| version | int | no | | |
| graph_json | jsonb | no | | |
| graph_hash | text | no | | |
| created_at | timestamptz | no | now() | |

- **UK:** `(site_id, version)`  
- **禁止** UPDATE/DELETE；RESTRICT when referenced  

## `site_config_versions`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK CASCADE |
| version | int | no | | |
| snapshot_json | jsonb | no | | 含定义、necessary、生效区间等 |
| snapshot_hash | text | no | | |
| identity_rules_version | int | no | | |
| ga4_binding_id | uuid | no | | |
| ga4_binding_version | int | no | | |
| created_at | timestamptz | no | now() | |

- **UK:** `(site_id, version)`  
- **UK:** `(site_id, version, ga4_binding_id)`  
- **FK:** `(site_id, identity_rules_version)` → `identity_rule_versions` RESTRICT  
- **FK:** `ga4_binding_id` → `site_google_bindings(id)` RESTRICT  
- **FK:** `(site_id, ga4_binding_version, ga4_binding_id)` → `site_google_bindings(site_id, binding_version, id)` RESTRICT  
- **禁止** UPDATE snapshot_json  

## `business_profiles`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK CASCADE |
| profile_json | jsonb | no | | 当前可编辑副本 |
| updated_at | timestamptz | no | now() | |

- **UK:** `(site_id)`  
- 提交新版本时写入 `site_config_versions`  

## `money_pages`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK CASCADE |
| raw_url | text | no | | |
| url_identity_id | uuid | yes | null | FK url_identities SET NULL |
| category | text | no | | 枚举：product\|lead\|content\|other |
| notes | text | yes | null | |
| created_at | timestamptz | no | now() | |
| updated_at | timestamptz | no | now() | |

- **UK:** `(site_id, raw_url)`  

## `url_identities`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK CASCADE |
| identity_rules_version | int | no | | 创建时规则 |
| normalized_url | text | no | | |
| created_at | timestamptz | no | now() | |

- **UK:** `(site_id, identity_rules_version, normalized_url)`  
- 规则升级不改写旧行  

## `url_relations`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK CASCADE |
| from_identity_id | uuid | no | | FK RESTRICT |
| to_identity_id | uuid | no | | FK RESTRICT |
| relation_type | text | no | | canonical\|redirect\|… |
| status | text | no | | active\|conflict\|… |
| updated_at | timestamptz | no | now() | |

- **UK:** `(site_id, from_identity_id, to_identity_id, relation_type)`  
- 权威历史在 `url_relation_versions`  

## `url_match_issues`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK CASCADE |
| raw_url | text | no | | |
| issue_code | text | no | | |
| details | jsonb | no | '{}' | |
| created_at | timestamptz | no | now() | |
| resolved_at | timestamptz | yes | null | |

## `gsc_page_daily`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK sites CASCADE |
| date | date | no | 站点时区日 |
| raw_url | text | no | |
| url_identity_id | uuid | yes | SET NULL |
| clicks | int | no | |
| impressions | int | no | |
| ctr | numeric(10,6) | yes | |
| position | numeric(10,4) | yes | |
| timezone_at_write | text | no | |
| sync_batch_id | uuid | no | |
| created_at / updated_at | timestamptz | no | |

- **UK:** `(site_id, date, raw_url)`  

## `gsc_query_daily`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK sites CASCADE |
| date | date | no | |
| query | text | no | |
| clicks | int | no | |
| impressions | int | no | |
| ctr | numeric(10,6) | yes | |
| position | numeric(10,4) | yes | |
| timezone_at_write | text | no | |
| sync_batch_id | uuid | no | |
| created_at / updated_at | timestamptz | no | |

- **UK:** `(site_id, date, query)`  

## `gsc_query_page_daily`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK sites CASCADE |
| date | date | no | |
| query | text | no | |
| raw_url | text | no | |
| url_identity_id | uuid | yes | SET NULL |
| clicks | int | no | |
| impressions | int | no | |
| ctr | numeric(10,6) | yes | |
| position | numeric(10,4) | yes | |
| timezone_at_write | text | no | |
| sync_batch_id | uuid | no | |
| created_at / updated_at | timestamptz | no | |

- **UK:** `(site_id, date, query, raw_url)`  
- **禁止**与 page-only / query-only 加总

## `ga4_landing_event_daily`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK CASCADE |
| date | date | no | | |
| raw_path | text | no | | |
| url_identity_id | uuid | yes | null | SET NULL |
| channel_group | text | no | | |
| event_name | text | no | | |
| ga4_binding_id | uuid | no | | FK bindings.id RESTRICT |
| sync_batch_id | uuid | no | | |
| sessions | int | no | | |
| event_count | int | no | | |
| actual_value | numeric(18,4) | yes | null | |
| source_currency | char(3) | yes | null | |
| timezone_at_write | text | no | | |
| created_at | timestamptz | no | now() | |
| updated_at | timestamptz | no | now() | |

- **UK:** `(site_id, date, raw_path, channel_group, event_name, ga4_binding_id)`  

## `ga4_conversion_daily`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK sites CASCADE |
| date | date | no | | |
| raw_path | text | no | | |
| channel_group | text | no | | |
| event_name | text | no | | |
| url_identity_id | uuid | yes | null | |
| conversion_definition_id | uuid | no | | 快照内定义 id |
| config_version | int | no | | |
| event_count | int | no | | |
| realized_value_component | numeric(18,4) | yes | null | |
| source_currency | char(3) | yes | null | |
| unique_dedupe_claimed | bool | no | false | |
| aggregation_only | bool | no | true | |
| row_result_status | text | no | | known\|unknown\|partial\|failed |
| aggregate_count_capability | text | no | | |
| event_level_unique_capability | text | no | | |
| reasons | jsonb | no | '[]' | |
| attribution_revision | bigint | yes | null | known unique 必填 |
| created_at / updated_at | timestamptz | no | now() | |

- **UK:** `(site_id, date, raw_path, channel_group, event_name, conversion_definition_id, config_version)`  
- **FK:** `(site_id, config_version)` → `site_config_versions(site_id, version)` RESTRICT  
- **不存** `ga4_binding_id`；binding 仅经不可变 config 推导  

## `ga4_landing_event_raw`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK CASCADE |
| date | date | no | | |
| raw_path | text | no | | |
| channel_group | text | no | | |
| event_name | text | no | | |
| conversion_definition_id | uuid | no | | |
| config_version | int | no | | |
| dedupe_key_name | text | yes | null | trim；空→NULL |
| dedupe_key_value | text | yes | null | trim；空→NULL |
| has_dedupe_key | bool | no | GENERATED | name/value 均非 null |
| event_value | numeric(18,4) | yes | null | |
| source_currency | char(3) | yes | null | |
| ga4_binding_id | uuid | no | | FK bindings.id RESTRICT |
| sync_batch_id | uuid | no | | |
| property_timezone_at_write | text | no | | |
| session_id | text | yes | null | |
| session_landing_path | text | yes | null | |
| source_observation_id | text | yes | null | |
| counts_toward_known | bool | no | false | |
| observed_at | timestamptz | no | | |
| created_at | timestamptz | no | now() | |

- **CHECK:** has_dedupe_key 与 name/value 一致性（禁空串）  
- **FK:** `(site_id, config_version, ga4_binding_id)` → config UK RESTRICT  
- **索引:** 部分唯一 `WHERE has_dedupe_key`；部分唯一 no-key + observation_id  

## `ga4_dedupe_attribution`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| conversion_definition_id | uuid | no | |
| config_version | int | no | |
| event_name | text | no | |
| dedupe_key_name | text | no | |
| dedupe_key_value | text | no | |
| winner_raw_event_id | uuid | yes | FK raw ON DELETE RESTRICT |
| winner_date | date | yes | |
| winner_raw_path | text | yes | |
| winner_channel_group | text | yes | |
| attribution_method | text | no | |
| status | text | no | attributed\|conflict\|unresolved |
| conflict_reason | text | yes | |
| attribution_epoch | int | no | |
| created_at / updated_at | timestamptz | no | |

- **UK:** `(site_id, conversion_definition_id, config_version, event_name, dedupe_key_name, dedupe_key_value)`  
- **FK:** `(site_id, config_version)` → config RESTRICT  
- winner scope 与 raw 复合一致  

## `ga4_attribution_revision`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| site_id | uuid | no | PK |
| conversion_definition_id | uuid | no | PK |
| config_version | int | no | PK |
| revision | bigint | no | |
| updated_at | timestamptz | no | |

- **FK:** `(site_id, config_version)` → config RESTRICT  

## `ga4_recompute_outbox`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| conversion_definition_id | uuid | no | |
| config_version | int | no | |
| affected_dates | date[] | no | |
| affected_dates_hash | text | no | |
| payload_version | int | no | |
| attribution_revision | bigint | no | |
| status | text | no | |
| lease_owner | text | yes | |
| lease_until | timestamptz | yes | |
| attempt_count | int | no | 0 |
| last_error | text | yes | |
| successor_outbox_id | uuid | yes | |
| created_at / updated_at / completed_at | timestamptz | | |

- **FK:** `(site_id, config_version)` → config RESTRICT  

## `value_recompute_queue`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| channel | text | no | |
| window_days | int | no | |
| reason_codes | text[] | no | |
| trigger_refs | jsonb | no | |
| blocking_ga4_outbox_ids | uuid[] | no | default '{}' |
| merge_key | text | no | |
| payload_version | int | no | |
| lease_token | text | yes | |
| status | text | no | |
| lease_owner | text | yes | |
| lease_until | timestamptz | yes | |
| attempt_count | int | no | 0 |
| max_attempts | int | no | 8 |
| next_attempt_at | timestamptz | yes | |
| last_error | text | yes | |
| successor_queue_id | uuid | yes | |
| created_at / updated_at / completed_at | timestamptz | | |

- **FK:** `site_id` → sites（删站前 supersede）  
- 契约：`QUEUE_CONTRACTS.md`  

## `ga4_definition_date_status`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| date | date | no | |
| conversion_definition_id | uuid | no | |
| config_version | int | no | |
| requested_counting_mode | text | no | |
| status | text | no | complete\|partial\|failed |
| aggregate_count_capability | text | no | |
| event_level_unique_capability | text | no | |
| evaluated_at | timestamptz | no | |
| reason | text | yes | |

- **UK:** `(site_id, date, conversion_definition_id, config_version)`  
- **FK:** `(site_id, config_version)` → config RESTRICT  

## `source_date_coverage`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| source | text | no | gsc\|ga4\|crawl |
| dataset | text | no | |
| date | date | no | |
| status | text | no | |
| coverage_generation | bigint | no | |
| content_fingerprint | text | yes | |
| quality_flags | jsonb | yes | |
| ga4_binding_id | uuid | yes | GA4 必填 |
| ga4_binding_version | int | yes | GA4 必填 |
| sync_batch_id | uuid | no | |
| current_history_id | uuid | yes | |
| reason | text | yes | |

- **UK:** `(site_id, source, dataset, date)`  

## `source_date_coverage_history`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| source | text | no | |
| dataset | text | no | |
| date | date | no | |
| coverage_generation | bigint | no | |
| status | text | no | |
| content_fingerprint | text | yes | |
| quality_flags | jsonb | yes | |
| ga4_binding_id | uuid | yes | |
| ga4_binding_version | int | yes | |
| sync_batch_id | uuid | no | |
| evaluated_at | timestamptz | no | |

- **禁止 UPDATE**；append-only  

## `ga4_dedupe_scope_proof`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| conversion_definition_id | uuid | no | |
| config_version | int | no | |
| ga4_binding_id | uuid | no | |
| ga4_binding_version | int | no | |
| scope_start_date | date | no | |
| scope_end_date | date | no | |
| reconciliation_generation | bigint | no | |
| source_dataset | text | no | |
| source_coverage_fingerprint | jsonb | no | |
| status | text | no | |
| reason | text | yes | |
| reconciled_at | timestamptz | no | |

- **FK:** config + bindings；**禁止 UPDATE**  

## `ga4_dedupe_scope_coverage_head`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| site_id | uuid | no | |
| conversion_definition_id | uuid | no | |
| config_version | int | no | |
| current_proof_id | uuid | yes | FK proof |
| is_stale | bool | no | default false |
| updated_at | timestamptz | no | |

- **UK/PK:** `(site_id, conversion_definition_id, config_version)`

## `site_value_head`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| site_id | uuid | no | |
| channel | text | no | |
| window_days | int | no | |
| current_snapshot_id | uuid | yes | FK snapshots SET NULL |
| is_stale | bool | no | |
| stale_reason | text | yes | |
| expected_definition_revisions | jsonb | no | |
| expected_input_manifest | jsonb | no | |
| expected_input_fingerprint | text | no | |
| updated_at | timestamptz | no | |

- **PK:** `(site_id, channel, window_days)`  

## `page_value_snapshots`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| channel | text | no | |
| window_days | int | no | |
| config_version | int | no | |
| identity_rules_version | int | no | |
| normalization_algorithm_version | text | no | |
| url_relation_version | int | no | |
| calculation_version | text | no | |
| ga4_binding_id | uuid | no | |
| ga4_binding_version | int | no | |
| input_manifest | jsonb | no | |
| input_fingerprint | text | no | |
| snapshot_hash | text | no | |
| created_at | timestamptz | no | |

- FK config / identity / relation / binding：**RESTRICT**  
- **禁止** UPDATE  

## `page_value_rows`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| snapshot_id | uuid | no | FK CASCADE |
| url_identity_id | uuid | no | |
| canonical_url | text | no | |
| landing_page_realized_value | numeric(18,4) | yes | |
| landing_page_realized_value_status | text | no | known\|partial\|unknown\|failed |
| data_completeness | jsonb | no | |
| is_rankable | bool | no | |
| value_currency | char(3) | no | |
| reasons | jsonb | no | default [] |

- **禁止** 列 `value_status`  
- **UK:** `(snapshot_id, url_identity_id)`  

## `sync_jobs`

| 字段 | 类型 | null | 默认 | 含义 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen_random_uuid() | PK |
| site_id | uuid | no | | FK CASCADE |
| source | text | no | | gsc\|ga4 |
| status | text | no | | pending\|running\|complete\|failed\|cancelled |
| sync_batch_id | uuid | yes | null | |
| cursor_json | jsonb | yes | null | checkpoint |
| error | text | yes | null | |
| created_at | timestamptz | no | now() | |
| updated_at | timestamptz | no | now() | |
| completed_at | timestamptz | yes | null | |

- **部分唯一：** 每 site+source 至多一条 `status IN ('pending','running')`  

## `crawl_jobs` / `crawl_urls`

### `crawl_jobs`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| status | text | no | pending\|running\|partial\|complete\|failed\|cancelled |
| url_limit | int | no | default 5000 |
| robots_mode | text | no | respect\|ignore_approved |
| max_redirects | int | no | default 5 |
| sync_batch_id | uuid | yes | 与 coverage 批 |
| stats_json | jsonb | no | '{}' |
| created_at / updated_at / completed_at | timestamptz | | |

### `crawl_urls`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| job_id | uuid | no | FK CASCADE |
| url | text | no | |
| status | text | no | |
| http_status | int | yes | |
| error | text | yes | |
| fetched_at | timestamptz | yes | |

- **UK:** `(job_id, url)`  

## `audit_events`

| 字段 | 类型 | null | 含义 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id_historical | uuid | yes | **无** FK 至 sites |
| actor_user_id | uuid | yes | |
| action | text | no | |
| payload | jsonb | no | |
| created_at | timestamptz | no | |

- 删站前插入；**不**随 site CASCADE 删除  

---

## 评审清单

- [ ] 上表每实体字段无「待补」  
- [ ] 全部 FK/ON DELETE 已写  
- [ ] Binding 矩阵与计划一致  
- [ ] Raw CHECK / 部分唯一索引已写  
- [ ] Conversion 仅经 config 证明 binding 的理由已接受  
