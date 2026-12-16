# DATA_DICTIONARY_PHASE3（三期增量 · 编制稿）

**状态：** **PRE-REVIEW DRAFT** — 非 FROZEN（**r5** 补丁）  
**性质：** 一/二期字典 **零修改**；append-only。  
**对齐：** 设计 v0.4.1+r5（D17–D28）。

**通用：** uuid PK；timestamptz；site_id FK CASCADE。

**Scope 身份：**  
`scope_id` 逻辑键 = `(source_provider, extraction_scope_hash, coalesce(competitor_key,''))`  
**generation：** 仅在 `(site_id, scope_id)` 内递增（由 `backlink_import_scopes` 分配）。

---

## 0. `backlink_import_scopes`（D25 · 方案 A）

每站点每个外链 scope 一行；**发布事务的锁对象**。

| 字段 | 类型 | null | 说明 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| source_provider | text | no | |
| extraction_scope_hash | text | no | |
| competitor_key | text | no | **存空串 `''` 代替 NULL**，避免 UK 歧义 |
| next_generation | int | no | 下一可用 generation；默认 1 |
| current_generation | int | yes | 当前头 generation；无头时 NULL |
| updated_at | timestamptz | no | |

```sql
CREATE UNIQUE INDEX uq_backlink_import_scopes_identity
  ON backlink_import_scopes (
    site_id, source_provider, extraction_scope_hash, competitor_key
  );
```

**发布事务（单事务，不可拆）：**

1. `BEGIN`  
2. `INSERT … ON CONFLICT DO NOTHING` 确保 scope 行存在  
3. `SELECT … FROM backlink_import_scopes WHERE … FOR UPDATE`  
4. `gen := next_generation`; `UPDATE … SET next_generation = gen+1`  
5. 写入 edges / observations / coverage（本 generation）；`coverage.is_current`：先把同 scope 旧行 `is_current=false`，再插/更本代 `is_current=true`  
6. job → `published`，`generation=gen`，`published_at=now()`  
7. `current_generation := gen`；audit（含 force_reimport / head_switch）  
8. `COMMIT`  

失败：`ROLLBACK`；旧 published / 旧头 **不变**。  
**禁止**对 `MAX(generation) … FOR UPDATE` 聚合加行锁。

---

## 1. `backlink_import_jobs`

| 字段 | 类型 | null | 说明 |
| --- | --- | --- | --- |
| id | uuid | no | PK；UK (site_id, id) |
| site_id | uuid | no | |
| source_provider | text | no | gsc\|competitor_csv\|manual_csv\|gsc_api |
| export_kind | text | no | `gsc_top_linked_pages`\|`gsc_linking_sites`\|`competitor_csv`\|`manual_csv` |
| import_mode | text | no | full_snapshot\|incremental_merge |
| extraction_scope | jsonb | no | |
| extraction_scope_hash | text | no | sha256_v1 |
| scope_hash_algorithm | text | no | `sha256_v1` |
| competitor_key | text | yes | 逻辑上与 scopes 对齐时 coalesce 为 `''` |
| is_sampled | bool | no | |
| source_snapshot_date | date | yes | **不得**用 created_at/imported_at 冒充；缺则 freshness→unknown |
| file_fingerprint | text | no | |
| force_reimport | bool | no | default false |
| generation | int | yes | 仅 published；由 scopes 分配 |
| status | text | no | queued\|running\|failed\|published\|rolled_back |
| row_count / error_summary | | yes | |
| lease_owner / lease_token / lease_until / attempt_count / next_attempt_at | | | 见 Queue |
| created_at / published_at | timestamptz | | |

**普通导入幂等（部分唯一索引，非表级 CONSTRAINT）：**

```sql
CREATE UNIQUE INDEX uq_backlink_jobs_idempotent_published
  ON backlink_import_jobs (
    site_id,
    source_provider,
    extraction_scope_hash,
    (coalesce(competitor_key, '')),
    file_fingerprint
  )
  WHERE status = 'published' AND force_reimport IS NOT TRUE;
```

**force_reimport：** 不进入上式；每次成功发布 **恰好一条** 新 generation；旧 published 保留；头切换在同事务；失败不破坏旧头。审计：`backlink.force_reimport`、`backlink.head_switch`。

## 2. `backlink_edges`

| 字段 | 说明 |
| --- | --- |
| scope 身份列 | source_provider, extraction_scope_hash, competitor_key, generation |
| from_domain | **规范化后**存库（见 §14）；禁 linking_sites/competitor 用哨兵 |
| freshness_status | `fresh`\|`stale`\|`unknown` |
| raw_row_hash | 基于规范化行 |

```sql
CREATE UNIQUE INDEX uq_backlink_edges_scope_row
  ON backlink_edges (
    site_id, source_provider, extraction_scope_hash,
    (coalesce(competitor_key, '')), generation, raw_row_hash
  );
```

**R4 可计数边：**  
`export_kind IN ('gsc_linking_sites','competitor_csv','manual_csv')`  
AND `from_domain <> '_gsc_aggregate_'`  
AND **`freshness_status = 'fresh'`**

## 3. `backlink_page_observations`

同前 + scope 身份。`referring_domain_count` = 该页 **fresh** R4 可计数边的 distinct `from_domain`。

```sql
CREATE UNIQUE INDEX uq_backlink_page_obs_scope
  ON backlink_page_observations (
    site_id, source_provider, extraction_scope_hash,
    (coalesce(competitor_key, '')), generation, url_identity_id
  );
```

**CHECK：** `source_provider='gsc' ⇒ page_observation_status <> 'observed_zero'`

## 4. `backlink_coverage`

```sql
CREATE UNIQUE INDEX uq_backlink_coverage_scope_gen
  ON backlink_coverage (
    site_id, source_provider, extraction_scope_hash,
    (coalesce(competitor_key, '')), generation
  );

CREATE UNIQUE INDEX uq_backlink_coverage_one_current
  ON backlink_coverage (
    site_id, source_provider, extraction_scope_hash,
    (coalesce(competitor_key, ''))
  )
  WHERE is_current IS TRUE;
```

仅 published generation 可 `is_current`；切换必须在 §0 发布事务内。

## 5. `backlink_competitor_sets`

不变。

---

## 6–8. GEO banks / runs / slots

**Question bank：** versions 表；状态 `draft|published|superseded`。  
**Runs：** `status` ∈ `open|closed|failed`；`completion_status` ∈ `complete|partial`（close 时结算）。  
**Run 创建幂等：** 请求头 **强制** `Idempotency-Key`；DB：

```sql
CREATE UNIQUE INDEX uq_geo_runs_idempotency
  ON geo_runs (site_id, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
```

Slots 状态机见 GEO Contract。  
`geo_slot_status_events`：append-only（slot_id, from_status, to_status, actor_user_id, reason, created_at）。

## 9. `geo_raw_answers`

| 字段 | 说明 |
| --- | --- |
| answer_text / cited_urls | **write-once** |
| citation_status 等判定列 | 当前值；变更必须追加 §9b 事件 |
| citation_list_completeness | complete\|partial\|unknown |
| verified_by / citation_verified_at / citation_verification_note | manual 必填 |
| parser_version | 自动路径必填 |

**CHECK：** manual ⇒ by/at/note 非空；自动 `confirmed_none` ⇒ list_completeness=`complete`。

## 9b. `geo_citation_verification_events`（D26 · append-only）

| 字段 | 说明 |
| --- | --- |
| id, answer_id, site_id | |
| previous_status / new_status | |
| verification_source | cited_urls\|answer_text\|manual |
| verified_by | uuid；manual 必填 |
| verification_note | text |
| parser_version | text yes |
| list_completeness | |
| created_at | |

每次 citation 判定变更 **先插事件再更新** answer 当前列。正文/cited_urls 仍不可改。

## 10–12. snapshots / findings / agent_tasks

同前；Agent 部分 UK 与 D18 不变。

## 13. scope_hash 规范化（sha256_v1 · D27）

| 节点类型 | 规则 |
| --- | --- |
| 对象 | 键按 Unicode 码点排序后递归 |
| **保序数组** | 保持输入顺序（默认） |
| **集合语义数组** | 字段名 ∈ {`target_pages`, `platforms`（若作为 scope 成员）}：**去重**后按 Unicode 码点 **排序** |
| 字符串 | NFC；无首尾空白修剪（除非字段另有 URL 规范） |
| 数字 | **Canonical JSON number**：整数无小数点/指数（`1` 非 `1.0`）；非整数为最短小数表示、无尾随 0、无指数（`1.5` 非 `1.50`）；禁 NaN/Infinity |
| bool / null | `true`/`false`/`null` |
| 编码 | UTF-8 字节 → SHA-256 小写 hex |

`extraction_scope` **必须**含 `export_kind`。  
**Golden fixtures：** `docs/qa/fixtures/backlinks/scope_hash_golden.json`。

## 14. 域名规范化（D28 · domain_norm_v1）

导入写入 `from_domain` **之前**统一：

1. trim；小写；去 scheme/userinfo/port/path/query/fragment；去末尾 `.`  
2. 若含 `/` 或非法 host → 行校验失败  
3. 输出 **registrable domain（eTLD+1 / Public Suffix List）** — 与 GSC「按 root domain 归并」对齐  
4. 例：`WWW.Blog.Example.COM.` → `example.com`；`news.example.org` → `example.org`  
5. GSC / competitor_csv / manual_csv **同一** `domain_norm_v1`  
6. 哨兵 `_gsc_aggregate_` **不**做 PSL 变换  

Fixture：`docs/qa/fixtures/backlinks/domain_norm_golden.json`。

## 15. Freshness 赋值

| 条件 | freshness_status |
| --- | --- |
| full_snapshot 且 `source_snapshot_date` 非空，且站点日历日差 ≤ τ_snap | fresh |
| full_snapshot 且 snapshot 超 τ_snap | stale |
| full_snapshot 且 snapshot **NULL** | **unknown**（禁用 imported_at） |
| incremental：`last_observed_at` 在 τ_edge 内 | fresh；超出 stale；缺观测日 → unknown |

R4 **只计 fresh**；unknown/stale 不计入域集合（见 Rules）。
