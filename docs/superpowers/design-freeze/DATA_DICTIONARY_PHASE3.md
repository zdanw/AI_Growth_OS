# DATA_DICTIONARY_PHASE3（三期增量 · 编制稿）

**状态：** **M0 FROZEN**（r7 · Formal PASS）· **ERRATA-1**（对接一/二期 JOIN 闭合）  
**性质：** 一/二期字典 **零修改**；append-only。  
**对齐：** 设计 v0.4.1+r7（D17–D36）· ruleset `phase3-r6-geo-v1` · 对接复核 G1–G8。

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
| lease_owner / lease_token / lease_until | | | fencing |
| attempt_count | int | no | default 0 |
| max_attempts | int | no | **NOT NULL DEFAULT 3**（与 geo_parse_jobs 同模型） |
| next_attempt_at | timestamptz | yes | |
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

| 字段 | 类型 | null | 说明 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK sites CASCADE；**UK (site_id, id)** |
| import_job_id | uuid | no | 复合 FK `(site_id, import_job_id)` → jobs |
| source_provider / extraction_scope_hash / competitor_key / generation | | no | scope 身份 |
| export_kind | text | no | |
| from_domain_raw | text | no | |
| from_domain | text | no | domain_norm_v1 结果；禁 linking/competitor 哨兵 |
| domain_norm_version / psl_version | text | no | |
| to_url | text | no | 目标页原文（规范化前 URL 字符串） |
| to_url_identity_id | uuid | yes | FK；解析失败可空，该边不计入页观测 |
| identity_rules_version | int | yes | 解析所用一期规则版本（与 IdentityResolver 一致） |
| freshness_status | text | no | fresh\|stale\|unknown |
| last_seen_at_source | timestamptz | yes | |
| last_observed_at | timestamptz | no | 系统再观测；**不作** freshness 证明 |
| raw_row_hash | text | no | |

```sql
CREATE UNIQUE INDEX uq_backlink_edges_scope_row
  ON backlink_edges (
    site_id, source_provider, extraction_scope_hash,
    (coalesce(competitor_key, '')), generation, raw_row_hash
  );
-- to 身份：与一期同站约束
ALTER TABLE backlink_edges
  ADD CONSTRAINT fk_backlink_edges_to_identity
  FOREIGN KEY (to_url_identity_id) REFERENCES url_identities(id) ON DELETE SET NULL;
```

**R4 可计数边：** export_kind ∈ linking_sites/competitor/manual ∧ from_domain ≠ `_gsc_aggregate_` ∧ **freshness=`fresh`** ∧ `to_url_identity_id IS NOT NULL`。

## 3. `backlink_page_observations`

| 字段 | 说明 |
| --- | --- |
| site_id, scope 身份, generation | |
| url_identity_id | **NOT NULL**；复合 FK 风格见下 |
| page_observation_status | `observed_with_links`\|`not_in_sample`\|`unknown`（GSC **禁** `observed_zero`） |
| has_linking_sites_sample | bool **存储列**：该页在本 generation 是否 ≥1 条 R4 可计数边 |
| referring_domain_count | int yes；仅 `has_linking_sites_sample` 时 = distinct fresh from_domain；否则 null |
| import_job_id | 复合 FK |

```sql
CREATE UNIQUE INDEX uq_backlink_page_obs_scope
  ON backlink_page_observations (
    site_id, source_provider, extraction_scope_hash,
    (coalesce(competitor_key, '')), generation, url_identity_id
  );
-- 站点一致性：identity 必须同站（实现：FK url_identities + CHECK/应用校验 site_id）
ALTER TABLE backlink_page_observations
  ADD CONSTRAINT fk_backlink_page_obs_identity
  FOREIGN KEY (url_identity_id) REFERENCES url_identities(id) ON DELETE RESTRICT;
```

**派生约定：** `observed_with_links` ⇔ `page_observation_status='observed_with_links'` ⇔ `has_linking_sites_sample=true`。  
Rules 中的 `observed_with_links` **不是**独立列。

## 4. `backlink_coverage`

| 字段 | 说明 |
| --- | --- |
| site_id + scope 身份 + generation | UK |
| import_job_id | 复合 FK → published job |
| export_kind | 本头主 export（linking_sites 优先） |
| is_current | bool；每 scope 至多一个 true |
| is_sampled | bool |
| source_snapshot_date | date yes |
| edge_count / page_observation_count | int |
| published_at | timestamptz |

```sql
CREATE UNIQUE INDEX uq_backlink_coverage_scope_gen ON backlink_coverage (...generation);
CREATE UNIQUE INDEX uq_backlink_coverage_one_current ON backlink_coverage (...) WHERE is_current IS TRUE;
```

仅 published generation 可 `is_current`；切换在 §0 事务内。

## 5. `backlink_competitor_sets`

| 字段 | 说明 |
| --- | --- |
| site_id, competitor_key, generation | |
| source_provider | competitor_csv |
| extraction_scope_hash | |
| import_job_id | |
| domain_count | int；fresh 真域数 |
| is_current | bool |

UK：`(site_id, competitor_key, extraction_scope_hash, generation)`。

---

## 6. Question banks

### `geo_question_banks`

| 字段 | 说明 |
| --- | --- |
| id, site_id | UK (site_id, id) |
| name | text |
| created_at / updated_at | |

### `geo_question_bank_versions`

| 字段 | 说明 |
| --- | --- |
| id, site_id, bank_id | 复合 FK → banks；**UK (site_id, id)** |
| version_no | int |
| status | draft\|published\|superseded |
| questions | jsonb（有序；含 question_id, text, locale?） |
| published_at | yes |
| created_at | |

每 bank 至多一个 published（部分唯一索引）。

## 7. `geo_runs`

| 字段 | 说明 |
| --- | --- |
| id, site_id | **UK (site_id, id)**（供 parse_jobs 复合 FK） |
| bank_version_id | 复合 FK → bank_versions |
| status | open\|closed\|failed |
| completion_status | complete\|partial\|null（open 时 null） |
| platforms | jsonb 集合语义 |
| expected_slots | int |
| idempotency_key | NOT NULL |
| request_fingerprint | NOT NULL |
| closed_at / created_at | |

```sql
CREATE UNIQUE INDEX uq_geo_runs_site_id ON geo_runs (site_id, id);
CREATE UNIQUE INDEX uq_geo_runs_idempotency ON geo_runs (site_id, idempotency_key);
```

Completion / partial / 幂等并发：见 GEO Contract · D32/D33/D35。

## 8. `geo_collection_slots` / events

| 字段 | 说明 |
| --- | --- |
| id, site_id, run_id | 复合 FK → geo_runs (site_id, id) |
| question_id, platform | |
| slot_status | pending\|captured\|unavailable\|skipped |
| status_reason | yes |
| UK | (run_id, question_id, platform) 且同站 |

`geo_slot_status_events`：append-only（slot_id, from_status, to_status, actor_user_id, reason, created_at）。

## 8b. `geo_parse_jobs`（D30）

| 字段 | 说明 |
| --- | --- |
| id, site_id | UK (site_id, id) |
| run_id | **复合 FK (site_id, run_id) → geo_runs** |
| status | queued\|running\|succeeded\|failed |
| attempt_count / max_attempts | DEFAULT 3 |
| next_attempt_at, lease_*, last_error, created_at, completed_at | |

```sql
CREATE UNIQUE INDEX uq_geo_parse_jobs_run ON geo_parse_jobs (site_id, run_id);
```

Close 同事务插 queued；禁止改 `geo_runs` 为 running/queued。

## 9–9b. answers / citation events

同前（write-once 正文；判定列 + append-only events）。  
`geo_raw_answers.slot_id` UK；复合 FK 含 site_id。

## 10. `geo_metric_snapshots`

| 字段 | 说明 |
| --- | --- |
| id, site_id, run_id | 复合 FK → geo_runs；UK (run_id) 或 (site_id, run_id) |
| metrics | jsonb：per-metric `{value, grade, N|Nc|Mc, …}` |
| parser_version | text |
| created_at | |

仅 parse job **succeeded** 后写入；write-once。

## 11. `geo_findings`

对齐二期 `diagnosis_findings` 粒度（无 causal_layer 整数）：

| 字段 | 说明 |
| --- | --- |
| id, site_id | **UK (site_id, id)** |
| run_id | 复合 FK → geo_runs |
| finding_identity_hash | text；UK (run_id, finding_identity_hash) |
| rule_id | GEO-* |
| severity | low\|medium\|high |
| title / detail | text |
| evidence | jsonb |
| status | open\|acknowledged\|dismissed\|blocked\|insufficient_data |
| blocked_reason | yes |
| metric_grade_at_open | official\|observational |
| ruleset_version | text（geo 规则集，可与 SEO ruleset 同串或 `phase3-r6-geo-v1`） |
| created_at | |

**禁止**写入 `diagnosis_findings`（避免突破 causal_layer 1..6 CHECK）。

## 12. `agent_tasks` 增量（D18 · 双写期）

| 阶段 | 列 |
| --- | --- |
| 现网（二期） | `finding_id NOT NULL` → diagnosis_findings |
| A–B | 新增可空 `source_kind`, `seo_finding_id`, `geo_finding_id`；回填 SEO 行：`source_kind='seo_finding'`, `seo_finding_id=finding_id` |
| C 后 | `finding_id` 可空；读路径按 `source_kind` |
| 稳态 | SEO 用 `seo_finding_id`；GEO 用 `geo_finding_id`；旧 `finding_id` 可保留作别名至 G |

部分 UK 与 task_type CHECK：见 `AGENT_TASK_CONTRACT_PHASE3.md`。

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

## 14. 域名规范化（D28 · domain_norm_v1 + PSL 钉扎）

导入写入前统一；**同时**保存 raw / normalized / 版本：

1. trim；小写；去 scheme/userinfo/port/path/query/fragment；去末尾 `.`  
2. IP 字面量、空 host、非法 host → **行失败**（不入库）  
3. IDN：先 Unicode NFC，再 **IDNA2008 ToASCII** 后做 PSL  
4. 输出 **eTLD+1**；**统一：`include_private=true`**（PRIVATE 启用；`myuser.github.io` → `myuser.github.io`）。  
5. PSL 钉扎：`psl_version=psl-2026-12-01`，并记录冻结包内 **PSL 文件 SHA-256**（见 `domain_norm_golden.json` 的 `psl_content_sha256`；同名版本不得换内容）。  
6. GSC / competitor / manual **同一**算法、同一 `psl_version`、同一 `include_private`。  
7. 哨兵 `_gsc_aggregate_` 原样。  
8. **历史边不因 PSL 升级自动重算**；新导入用当前钉扎；跨版本 GAP 声明风险。  

Fixture：`docs/qa/fixtures/backlinks/domain_norm_golden.json`。

## 15. Freshness 赋值（D29 门禁 + D31/D36 增量优先级）

**禁止**用 `created_at` / `imported_at` / **`last_observed_at`** 证明来源新鲜度。

**`last_seen_at_source` 语义：** 仅当源字段表示「来源侧最近可见/最近抓取」时可作 freshness 锚点；若仅为历史首次发现日 → **不得**当作 last-seen，应忽略并回退下一优先级。

**Incremental 时间证明优先级（D36）：**

| 优先 | 来源 |
| --- | --- |
| 1 | 行级可验证 `last_seen_at_source`（语义符合最近可见） |
| 2 | Job 级 `source_snapshot_date` |
| 3 | 无证明 → **unknown** |

未来日期、非法日期、超出合理时钟偏差（默认站点日 ±1 天容差外的未来日）→ **拒绝该行或 freshness=unknown**（导入契约：坏日期 422 或行跳过+审计；不得当 fresh）。

| 模式 | 证明结果 | freshness |
| --- | --- | --- |
| full_snapshot | snapshot ≤τ_snap | fresh |
| full_snapshot | snapshot 超 τ | stale |
| full_snapshot | snapshot NULL | unknown |
| incremental | 按上表优先级得到锚点后与 τ_edge 比 | fresh/stale |
| incremental | 无锚点 / 坏日期 | unknown |

R4 **只计 fresh**。`incremental_old_export_imported_today` → unknown。
