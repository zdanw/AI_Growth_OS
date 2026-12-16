# DATA_DICTIONARY_PHASE3（三期增量 · 编制稿）

**状态：** **M0 FROZEN**（r7 · Formal PASS 2026-12-16）  
**性质：** 一/二期字典 **零修改**；append-only。  
**对齐：** 设计 v0.4.1+r7（D17–D36）· ruleset `phase3-r6-geo-v1`。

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

| 字段 | 说明 |
| --- | --- |
| scope 身份列 | source_provider, extraction_scope_hash, competitor_key, generation |
| from_domain_raw | text；导入原文（规范化前） |
| from_domain | **规范化后**存库（= normalized；见 §14）；禁 linking_sites/competitor 用哨兵 |
| domain_norm_version | text；如 `domain_norm_v1` |
| psl_version | text；钉扎标识（如 `psl-2026-12-01`）；与 `include_private=true` 配套 |
| freshness_status | `fresh`\|`stale`\|`unknown` |
| last_seen_at_source | timestamptz yes；**仅**源文件可验证的来源观测日 |
| last_observed_at | timestamptz；本系统再次见到该边的导入时刻（**不得**单独决定 freshness） |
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

**Runs（采集生命周期，D32）：**  
`status` ∈ `open|closed|failed`（**不含** queued/running — 解析见 §8b）。  
`completion_status` ∈ `complete|partial`：  
- close 时 **无 pending** → `complete`  
- close 时 **仍有 pending** 且 `allow_partial=true` → `partial`，**保留 pending**（不得批量改 skipped）  
- close 后：禁止 PUT answer / PATCH slot（含 pending）；覆盖率分母仍用 expected_slots  

**Run 创建幂等（D33 + D35 并发）：** 强制非空 `idempotency_key` + `request_fingerprint`。

```sql
CREATE UNIQUE INDEX uq_geo_runs_idempotency
  ON geo_runs (site_id, idempotency_key);
```

| 列 | 说明 |
| --- | --- |
| idempotency_key | text NOT NULL |
| request_fingerprint | text NOT NULL；sha256_v1(canonical `{bank_version_id, platforms}` 集合排序) |

**并发仲裁：** UK 为最终裁判。插入冲突 → 再读已有行 → 指纹相同则返回原 Run（**不**再建 slots）；不同 → 409 `idempotency_key_conflict`。

Slots 状态机见 GEO Contract。  
`geo_slot_status_events`：append-only。

## 8b. `geo_parse_jobs`（D30 · 与 Run 分离）

| 字段 | 说明 |
| --- | --- |
| id, site_id, run_id | UK `(site_id, run_id)` |
| status | `queued`\|`running`\|`succeeded`\|`failed` |
| attempt_count / max_attempts | 默认 max=3 |
| next_attempt_at | |
| lease_owner / lease_token / lease_until | fencing |
| last_error | yes |
| created_at / completed_at | |

```sql
CREATE UNIQUE INDEX uq_geo_parse_jobs_run
  ON geo_parse_jobs (site_id, run_id);
```

**Close 事务：** `run.status→closed` + 插 `geo_parse_jobs(status=queued)` **同事务**；再对 worker 可见。  
**状态机：** `queued→running→succeeded|failed`；失败可 `→queued`（退避后重试）；succeeded/failed 为终态（除非显式 requeue 运维，MVP 无）。  
**禁止**把 `geo_runs.status` 改成 `running`/`queued`。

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
