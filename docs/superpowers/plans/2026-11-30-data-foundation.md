# Website Intelligence（统一数据层）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans.  
> **禁止**单 Agent 跑完 T1–T17；按四里程碑验收。  
> **禁止**自行重定义公共字段。  
> **硬性门禁（非建议）：T2 未完成完整字段级 `DATA_DICTIONARY.md` 并合并前，禁止开始 ORM 编码。**

**Goal:** 交付第一期 Website Intelligence：GSC/GA4/爬虫/业务配置 → 可信 Landing Page Value 主榜 + 五页工作台。

**Architecture:** FastAPI + ARQ + PostgreSQL + Redis + React。DB 部分唯一索引保障 sync 锁。GA4 来源层 / 转化层 / 明细 / **定义日评估** / **全局 dedupe 归属** 分表。Coverage 仅来源 dataset。

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, ARQ, httpx, PostgreSQL 16, Redis 7, React 18 + Vite + TS, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-11-30-data-foundation-design.md`

## Global Constraints

- LPV = 会话入口价值；禁止「页面直接收入」。
- 默认主榜：`is_rankable=true` **且** `landing_page_realized_value_status=known`（后端强制，前端不推断）。
- **删除** PageValueRow 上泛化的 `value_status`；页面层用 `landing_page_realized_value_status` + `data_completeness` + `is_rankable`。
- known+0 / unknown / partial 三分法；缺行 ≠ 0。
- Unique scope = `site_id + conversion_definition_id + config_version + event_name + dedupe_key_name + dedupe_key_value`（**含 key_name**）。
- 全局去重以 `ga4_dedupe_attribution` **UNIQUE + 事务内原子归属** 为保证；raw 表唯一索引 **不能**单独保证不双计。
- **Winner 变更（P0）：** 默认可保留、禁随意覆盖；冲突同事务重评；撤销 → conflict/unresolved；同事务递增 **attribution_revision** + Outbox 重算任务；聚合用 revision 判定 freshness，**不用**单 key epoch 的 max 冒充整体新鲜。
- **跨日去重（P0）：** 全 scope 扫库内观察 + **`ga4_dedupe_scope_coverage`** 证明范围完整；范围不全 → unique 不得 complete；日级重算禁整表重建 attribution。
- **Raw 幂等（P0）：** 有 key 用 **部分唯一索引 WHERE key IS NOT NULL**；无 key **禁止** NULLS NOT DISTINCT 压扁；无 key 观察用 source_observation_id 或只进 daily 聚合层。
- `session_landing` 仅当能力+数据质量门槛通过；否则 unresolved → partial。
- `SiteConfigVersion` 不可变快照；`(site_id, identity_rules_version)` **复合 FK** → `identity_rule_versions`。
- **`identity_rule_versions` + `url_relation_versions`（或 graph versions）** 均不可变；重算钉住 config / identity_rules / normalization_algorithm / **url_relation** / attribution_revision / calculation_version。
- **`ga4_property_timezone`** 存于 binding；与 Site.timezone 不一致时不得宣称日期数据完整（或按冻结映射规则，禁止 silently 改日桶）。
- SafeHttpClient 三层验收；OAuth GETDEL；审计无 Site cascade；生产禁占位密钥。
- 四里程碑；M3 必测含：跨 LP、历史钉住全套版本、归属失效、跨日联动、scope coverage 不全→partial。

## 里程碑

| M | Tasks | 验收 |
| --- | --- | --- |
| M1 | T1–T8 | 登录、建站、业务+快照、OAuth |
| M2 | T9–T12 | 同步不翻倍、coverage、SafeHttp、GA4 能力+数据质量门控 |
| M3 | T13–T15 | LPV；跨 LP；历史全套版本钉住；归属失效；跨日+scope coverage；Disconnect/删站 |
| M4 | T16–T17 | 五页工作流；夹具；真实 Google 或正式延期单 |

**并行（显式，已校正）：**  
T1→T2 串行。T2 后 **仅 T3** 启动。`normalize_url` **纯函数单测**可与 T3 并行准备；**`upsert_identity` / 含 DB 的 T5 必须等 T4**。T4←T3；T5←T4；T6←完整 T5；T7←T4；T8←T4；T9←T2；T10∥T12←T9；T11←T9+T7；T13←T5–T11 单独集成；T14←T13；T15∥T14（←T8+T2）；T16 可按冻结 OpenAPI 提前，合入←T14；T17 最后。

## 页面范围

五页工作台：Dashboard / Pages / Data Sources / Business Profile / Sync Jobs。  
另：Login、Sites（不计五页）。请求与缓存 key 必须含 `siteId`。

## 文件结构

```
apps/api/app/{main,config,db}.py
apps/api/app/security/{passwords,jwt,token_crypto}.py
apps/api/app/models/*.py
apps/api/app/schemas/*.py
apps/api/app/api/routes_{auth,sites,google,sync,crawl,business,urls,values,health}.py
apps/api/app/services/{url_identity,url_relations,conversions,page_value,coverage,data_health,google_oauth,google_gsc,google_ga4,safe_http,sync_lock,dedupe_attribution}.py
apps/api/app/workers/{settings,tasks_sync,tasks_crawl,tasks_value}.py
apps/api/docs/DATA_DICTIONARY.md          # T2 完整字段级，无省略号
apps/api/docs/GA4_CAPABILITIES.md         # 能力探测硬门槛
apps/api/docs/openapi-frozen.md
apps/web/src/...
docker-compose.yml
scripts/migrate.sh
docs/ops/{backup-retention,egress-firewall}.md
docs/qa/{manual-google-checklist,manual-deferral-template,reliability-test-matrix}.md
```

---

### Task 1: 脚手架

**目标：** Compose 可起；health；生产密钥校验；迁移入口。  
**不做：** 业务表、OAuth、前端五页逻辑。

**Files:** `docker-compose.yml`, `.env.example`, `scripts/migrate.sh`, `apps/api/app/{main,config,db}.py`, `apps/web` 最小壳, `apps/api/tests/test_health.py`, `test_prod_secrets.py`

**依赖：** 无  
**接口：** `GET /health` → `{status}`；`Settings` 在 `APP_ENV=production` 拒绝 `CREDENTIAL_ENCRYPT_KEY="0"*64`

- [ ] 写失败测试 → 实现（postgres/redis healthcheck；api/worker depends_on healthy；默认不抢跑 migrate；`VITE_API_BASE_URL=http://localhost:8000`）→ 绿  
- [ ] Commit: `chore: scaffold stack with healthchecks and migrate entrypoint`  
- [ ] 验收：compose up 后 health 200；生产占位密钥启动失败

---

### Task 2: 完整字段级数据字典 → 再 ORM

**目标：** 每张表完整字段（名/类型/null/默认/业务含义/UK/索引/FK/ON DELETE）；**无「同理」「…」**。字典合并进 git 并评审后才允许建模型。  
**不做：** 同步业务逻辑。

**闸门：** `DATA_DICTIONARY.md` 合并前禁止 ORM PR。

#### 分层

| 表 | 层 |
| --- | --- |
| `gsc_page_daily`, `gsc_query_daily`, `gsc_query_page_daily` | GSC 来源 |
| `ga4_landing_event_daily` | GA4 来源（不绑定义） |
| `ga4_conversion_daily` | 定义×落地×日 贡献行 |
| `ga4_landing_event_raw` | 可去重明细观察 |
| `ga4_dedupe_attribution` | **全局唯一计数权**（单 key epoch） |
| `ga4_attribution_revision` | **站点×定义×config 单调 revision** |
| `ga4_recompute_outbox` | 归属变更后的重算任务 |
| `ga4_definition_date_status` | **定义×日×config 评估完成凭证** |
| `ga4_dedupe_scope_coverage` | **跨日去重范围完整性证明** |
| `source_date_coverage` | 来源 dataset 覆盖 |
| `site_config_versions` | 不可变配置快照 |
| `identity_rule_versions` | 不可变 URL 规则 + 归一化算法版本 |
| `url_relation_versions` | **不可变关系图/变更快照** |
| `site_value_head` | 可变指针：当前默认 LPV 快照是否 stale |
| `url_identities`, `url_relations` | 运行时当前图（非历史权威） |
| `page_value_snapshots`, `page_value_rows` | 价值 |
| `audit_events`, `sync_jobs`, `crawl_*` | 运维 |

#### `gsc_page_daily`（完整）

| 字段 | 类型 | null | 默认 | 业务 |
| --- | --- | --- | --- | --- |
| id | uuid | no | gen | PK |
| site_id | uuid | no | | FK sites ON DELETE CASCADE；idx |
| date | date | no | | 站点时区日 |
| raw_url | text | no | | GSC 原文 |
| url_identity_id | uuid | yes | null | FK url_identities ON DELETE SET NULL |
| clicks | int | no | — | **仅 API 返回行**；禁止填洞 0 |
| impressions | int | no | — | 同上 |
| position | numeric(10,4) | yes | null | |
| timezone_at_write | text | no | | IANA |
| created_at | timestamptz | no | now() | |
| updated_at | timestamptz | no | now() | |
| **UK** | (site_id, date, raw_url) | | | 幂等 |
| **Idx** | (site_id, date) | | | |

#### `gsc_query_daily`（完整）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| date | date | no | |
| query | text | no | GSC query 原文 |
| clicks | int | no | 仅 API 行 |
| impressions | int | no | |
| position | numeric(10,4) | yes | |
| timezone_at_write | text | no | |
| created_at / updated_at | timestamptz | no | |
| **UK** | (site_id, date, query) | | |
| **Idx** | (site_id, date) | | |

#### `gsc_query_page_daily`（完整）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| date | date | no | |
| query | text | no | |
| raw_url | text | no | |
| url_identity_id | uuid | yes | SET NULL |
| clicks / impressions | int | no | 仅 API 行 |
| position | numeric(10,4) | yes | |
| timezone_at_write | text | no | |
| created_at / updated_at | timestamptz | no | |
| **UK** | (site_id, date, query, raw_url) | | |
| **禁止** | 与 page-only / query-only 加总 | | |

#### `ga4_landing_event_daily`（来源层完整）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| date | date | no | 站点时区日 |
| raw_path | text | no | GA4 landing 原文 |
| url_identity_id | uuid | yes | SET NULL |
| channel_group | text | no | 规范化渠道标签 |
| event_name | text | no | |
| sessions | int | no | API 值 |
| event_count | int | no | API 聚合次数 |
| actual_value | numeric(18,4) | yes | API 价值 |
| source_currency | char(3) | yes | GA4 属性币种 |
| timezone_at_write | text | no | |
| created_at / updated_at | timestamptz | no | |
| **UK** | (site_id, date, raw_path, channel_group, event_name) | | |

#### `ga4_conversion_daily`（定义层完整）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| date | date | no | |
| raw_path | text | no | 来源键 |
| channel_group | text | no | |
| event_name | text | no | |
| url_identity_id | uuid | yes | |
| conversion_definition_id | uuid | no | 快照内定义 id |
| config_version | int | no | = SiteConfigVersion.version |
| event_count | int | no | 该定义口径次数 |
| realized_value_component | numeric(18,4) | yes | |
| source_currency | char(3) | yes | |
| unique_dedupe_claimed | bool | no | default false |
| aggregation_only | bool | no | default true |
| row_result_status | text | no | known\|unknown\|partial\|failed — **行级**，非页面 LPV status |
| capability_status | text | no | unique_ready\|aggregate_only\|unsupported |
| reasons | jsonb | no | default [] |
| attribution_revision | bigint | yes | 计算时所读定义级 revision；known unique 必填 |
| created_at / updated_at | timestamptz | no | |
| **UK** | (site_id, date, raw_path, channel_group, event_name, conversion_definition_id, config_version) | | |

#### `ga4_landing_event_raw`（完整）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK；可被 attribution.winner_raw_event_id 引用 |
| site_id | uuid | no | FK CASCADE |
| date | date | no | |
| raw_path | text | no | |
| channel_group | text | no | |
| event_name | text | no | |
| conversion_definition_id | uuid | no | |
| config_version | int | no | |
| dedupe_key_name | text | no | |
| dedupe_key_value | text | **yes** | NULL=缺键，**不入** attribution 表、不入 known unique |
| event_value | numeric(18,4) | yes | |
| source_currency | char(3) | yes | |
| session_id | text | yes | 能力允许时 |
| session_landing_path | text | yes | 会话入口；能力允许时 |
| source_observation_id | text | yes | 数据源稳定观察 ID（无 key 时幂等用）；与 GA4 行指纹二选一策略写入字典 |
| counts_toward_known | bool | no | default false；全局至多一 winner true |
| observed_at | timestamptz | no | |
| created_at | timestamptz | no | |

**幂等索引（P0 — 禁止对 NULL key 使用 NULLS NOT DISTINCT）：**

```sql
-- 仅有 dedupe key 的观察：防重复写入
CREATE UNIQUE INDEX uq_ga4_event_raw_obs_with_key
ON ga4_landing_event_raw (
  site_id, date, raw_path, channel_group, event_name,
  conversion_definition_id, config_version,
  dedupe_key_name, dedupe_key_value
)
WHERE dedupe_key_value IS NOT NULL;

-- 无 key：必须有稳定 source_observation_id，另建部分唯一索引
CREATE UNIQUE INDEX uq_ga4_event_raw_obs_no_key
ON ga4_landing_event_raw (
  site_id, date, raw_path, channel_group, event_name,
  conversion_definition_id, config_version,
  source_observation_id
)
WHERE dedupe_key_value IS NULL AND source_observation_id IS NOT NULL;
```

规则：
- **禁止**把「仅聚合报告行」写入 raw 伪装成单次事件；聚合只进 `ga4_landing_event_daily`。
- 无 key 且无 `source_observation_id` → **不得**插入多行互相覆盖的 raw；应只更新 daily 聚合或标记 partial 无法事件级计数。
- `dedupe_key_value` 规范化：trim；空串视为 NULL；NULL key **不入** attribution。

#### `ga4_dedupe_attribution`（全局计数权 — 完整）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| conversion_definition_id | uuid | no | |
| config_version | int | no | |
| event_name | text | no | |
| dedupe_key_name | text | no | **纳入 scope** |
| dedupe_key_value | text | no | NOT NULL（NULL key 不建本行） |
| winner_raw_event_id | uuid | yes | FK raw.id；unresolved 时 null |
| winner_date | date | yes | 归属日 |
| winner_raw_path | text | yes | |
| winner_channel_group | text | yes | |
| attribution_method | text | no | `session_landing` \| `deterministic_fallback` \| `unresolved` |
| status | text | no | `attributed` \| `conflict` \| `unresolved` |
| conflict_reason | text | yes | 具体原因，禁笼统 |
| attribution_epoch | int | no | **仅该 key** 的变更次数（调试用）；**不得**用各 key epoch 的 max 判断聚合新鲜度 |
| created_at | timestamptz | no | |
| updated_at | timestamptz | no | |
| **UK** | (site_id, conversion_definition_id, config_version, event_name, dedupe_key_name, dedupe_key_value) | | **全局唯一计数权** |

#### `ga4_attribution_revision`（站点×定义×config 单调修订号）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| site_id | uuid | no | PK 部分 |
| conversion_definition_id | uuid | no | PK 部分 |
| config_version | int | no | PK 部分 |
| revision | bigint | no | 单调递增 |
| updated_at | timestamptz | no | |
| **PK** | (site_id, conversion_definition_id, config_version) | | |

#### `ga4_recompute_outbox`

| 字段 | 类型 | 业务 |
| --- | --- | --- |
| id | uuid PK | |
| site_id | uuid | |
| conversion_definition_id | uuid | |
| config_version | int | |
| affected_dates | date[] | 需重算的站点时区日 |
| attribution_revision | bigint | 入队时的 revision |
| status | pending\|processing\|done\|failed | |
| created_at | timestamptz | |

#### `site_value_head`（可变「当前默认快照」指针）

| 字段 | 类型 | 业务 |
| --- | --- | --- |
| site_id | uuid PK | |
| channel | text | 与 LPV 口径一致 |
| window_days | int | |
| current_snapshot_id | uuid null | FK page_value_snapshots |
| is_stale | bool | true 时 API **拒绝**将其当默认完整主榜 |
| stale_reason | text null | |
| expected_attribution_revision | jsonb | 各 definition_id→revision 或汇总 watermark |
| updated_at | timestamptz | |

**不可变** `page_value_snapshots` **永不**被改成 stale；过期通过 `site_value_head.is_stale` / 新快照替换指针表达。

##### Winner 变更 + Outbox（P0 冻结）

1. 普通重复同步、无冲突 → 保留 winner（`ON CONFLICT DO NOTHING`）；禁无证据覆盖。  
2. 发现冲突观察 → **同一事务**：重评归属；不可靠则撤销 winner + key `attribution_epoch++`；**递增** `ga4_attribution_revision.revision`；写入 `ga4_recompute_outbox`（受影响日）；将 `site_value_head.is_stale=true`（若当前头依赖该定义）。  
3. **禁止**静默改 winner 却不入队重算。  
4. `ga4_conversion_daily` / 新 LPV 快照记录计算时读取的 **`attribution_revision`**（按定义）；仅当与当前 revision **相等** 才可视为最新；**禁止**用 max(key epochs) 判断。  
5. Worker 消费 Outbox 重算 conversion 日行 + LPV；成功后更新 `site_value_head`（新 snapshot_id，`is_stale=false` 若已追上）。  
6. `session_landing` 仅当能力+数据质量门槛通过。

##### 跨日期去重 + scope coverage（P0 冻结）

1. 新观察须查询同 dedupe_scope 下库内 **全部日期** 记录。  
2. **额外**须满足 `ga4_dedupe_scope_coverage`：声明的 `[scope_start_date, scope_end_date]` 内，所有 GA4 来源日均已完整同步；否则 unique **不得** complete。  
3. winner 变化 → 所有受影响日入 Outbox；禁整表重建 attribution。  
4. 历史回补/延迟更新 → 提升 `reconciliation_generation` 并重新核对；缺失/截断 → partial。

#### `ga4_dedupe_scope_coverage`（完整）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| conversion_definition_id | uuid | no | |
| config_version | int | no | |
| scope_start_date | date | no | 如定义在该 config 下生效最早日 |
| scope_end_date | date | no | 已纳入核对的终止日 |
| status | text | no | complete\|partial\|failed |
| reconciliation_generation | bigint | no | 全范围核对代数 |
| reconciled_at | timestamptz | yes | |
| reason | text | yes | |
| **UK** | (site_id, conversion_definition_id, config_version) | | |

必测：`test_new_observation_invalidates_previous_unique_attribution_when_ambiguous`；`test_cross_date_unique_change_recomputes_all_affected_days`；`test_scope_coverage_incomplete_blocks_unique_complete`；`test_max_key_epoch_does_not_hide_stale_aggregate`。

#### `ga4_definition_date_status`（定义级评估凭证 — 完整）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| date | date | no | |
| conversion_definition_id | uuid | no | |
| config_version | int | no | |
| requested_counting_mode | text | no | 评估时所请求的 `event_count` \| `unique_conversion_id`（来自快照定义） |
| status | text | no | complete\|partial\|failed |
| capability_status | text | no | unique_ready\|aggregate_only\|unsupported\|unknown |
| evaluated_at | timestamptz | no | |
| reason | text | yes | |
| **UK** | (site_id, date, conversion_definition_id, config_version) | | |

##### 兼容矩阵（P1 冻结 — 写入 GA4_CAPABILITIES.md 与 T11）

| 请求口径 | 能力状态 | 来源完整 | 跨日 scope | 定义日 status |
| --- | --- | --- | --- | --- |
| event_count | aggregate_only | 是 | n/a | **complete**（可 known zero） |
| event_count | unique_ready | 是 | n/a | **complete** |
| event_count | unsupported | 任意 | n/a | partial 或 failed |
| unique_conversion_id | unique_ready | 是 | **scope complete** | **complete** |
| unique_conversion_id | aggregate_only | 是 | 任意 | **partial**（禁 known zero） |
| unique_conversion_id | unsupported | 任意 | 任意 | partial 或 failed |
| 任意 | unknown | 任意 | 任意 | **不得 complete** |
| 任意 | 任意 | 截断/缺失 | 任意 | **partial** |
| 任意 | 任意 | 请求失败 | 任意 | **failed** |

**complete + known zero 必须同时满足：**  
(1) 存在 `ga4_definition_date_status`；(2) 来源日完整；(3) capability 满足 `requested_counting_mode`；(4) unique 口径下 **scope coverage complete**；(5) 无已确认正向贡献。  
无本表行 → **不得**推断 known zero。

#### `source_date_coverage`

| 字段 | 类型 | null |
| --- | --- | --- |
| id | uuid | no |
| site_id | uuid | no |
| source | text | no | gsc\|ga4\|crawl |
| dataset | text | no | gsc_page\|gsc_query\|gsc_query_page\|ga4_landing_event\|crawl_pages |
| date | date | no |
| status | text | no | complete\|partial\|delayed\|failed |
| reason | text | yes |
| **UK** | (site_id, source, dataset, date) | |

#### `identity_rule_versions`（不可变 URL 规则）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| version | int | no | 站点内递增 |
| rules_json | jsonb | no | preferred_host、strip params、slash 等 |
| normalization_algorithm_version | text | no | 如 `norm-v1`；代码升级必须 bump |
| rules_hash | text | no | |
| created_at | timestamptz | no | |
| **UK** | (site_id, version) | | |
| **禁止** | UPDATE | | |

#### `url_relation_versions`（不可变关系图 — P0/P1 一期必建）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| version | int | no | |
| graph_json | jsonb | no | 完整关系边快照，或可还原的变更日志+基线 |
| graph_hash | text | no | |
| created_at | timestamptz | no | |
| **UK** | (site_id, version) | | |
| **禁止** | UPDATE | | |

运行时 `url_relations` 仅表示**当前**图；每次人工修复/重算冲突并提交后 **递增** `url_relation_versions` 并写入完整快照。  
历史 LPV 重算 **必须**钉住 `url_relation_version`，不得读当前 `url_relations` 表替代。

#### `site_config_versions`

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| version | int | no | |
| snapshot_json | jsonb | no | 完整不可变 |
| snapshot_hash | text | no | |
| identity_rules_version | int | no | |
| created_at | timestamptz | no | |
| **UK** | (site_id, version) | | |
| **FK** | `FOREIGN KEY (site_id, identity_rules_version) REFERENCES identity_rule_versions (site_id, version) ON DELETE RESTRICT` | | **真复合外键** |

快照含业务配置 + identity_rules_version 指针。禁止 UPDATE snapshot_json。

#### `site_google_bindings` 增补

| 字段 | 类型 | 业务 |
| --- | --- | --- |
| ga4_property_currency | char(3) | |
| **ga4_property_timezone** | text | IANA；绑定/同步时从 GA4 元数据写入 |

**日期口径（P1 冻结）：** 若 `ga4_property_timezone != Site.timezone` → **禁止**将该 property 的日数据标为日期完整（coverage 不得 complete），或仅允许在文档冻结的「禁止重桶」模式下存储属性本地日并在 UI 标明时区不一致；**禁止**把已按属性时区切好的日聚合 silent remap 到另一时区日桶。

#### 其它表要点

- `users`, `sites`, `google_credentials`, `site_google_bindings`  
- `url_identities`, `url_relations`（当前）, `url_match_issues`  
- `business_profiles`, `money_pages`  
- `sync_jobs` 部分唯一；`crawl_*`  
- `page_value_snapshots`：config_version, snapshot_hash, identity_rules_version, normalization_algorithm_version, **url_relation_version**, calculation_version, **attribution_revision_by_definition** (jsonb)  
- `page_value_rows`：无泛化 value_status  
- `ga4_conversion_daily`：含 **`attribution_revision`**（计算时所读），不用 max(key epoch)  
- `audit_events`：无 Site cascade  

- [ ] 写完整 `DATA_DICTIONARY.md`（每表全字段）并评审  
- [ ] 约束测试：部分唯一 raw 索引、attribution UK、revision、scope coverage、复合 FK、relation versions  
- [ ] **禁止**实现 NULLS NOT DISTINCT 压扁无 key 行  
- [ ] 再写 ORM + migration  
- [ ] Commit: `feat: complete data dictionary and ORM constraints`

---

### Task 3: Auth

**目标：** 管理员登录 JWT。  
**不做：** 多租户。  
**Files:** `security/*`, `routes_auth.py`, `tests/test_auth.py`  
**接口：** `POST /api/v1/auth/login` → `{access_token}`；受保护路由无 token → 401  
**依赖：** T1  
- [ ] 测试 login ok / 401 → 实现（启动种子 admin）→ Commit `feat: admin JWT auth`  
- [ ] 验收：错误密码失败；正确密码得 token

---

### Task 4: Sites CRUD

**目标：** 多站点；字段 domain/name/timezone/currency/allowed_hosts。  
**不做：** 删站级联业务（在 T15）。  
**Files:** `routes_sites.py`, `schemas/site.py`, `tests/test_sites.py`  
**依赖：** T3  
**接口：** CRUD `/api/v1/sites`  
- [ ] 创建列表测试；不存在 site → 404  
- [ ] Commit `feat: multi-site CRUD`

---

### Task 5: URL Identity

**目标：** normalize + upsert；保留 raw；创建/推进 `identity_rule_versions`。  
**不做：** 冲突检测（T6）；关系图版本在 T6 提交修复时写入。  
**Files:** `url_identity.py`, `tests/test_url_identity.py`  
**依赖：** **T2 + T4**（完整 T5 含 DB；`normalize_url` 纯函数单测可与 T3 并行准备，但不得提前标 T5 完成）  
**接口：** `normalize_url(rules, algorithm_version)`, `upsert_identity`  
- [ ] utm/host 测试；旧 algorithm_version 不被新代码 silent 替换  
- [ ] Commit `feat: URL normalization and identity`

---

### Task 6: URL 关系冲突 + 关系图版本

**目标：** relations + `detect_conflicts` + `recompute_conflicts`；每次提交的关系变更写入不可变 `url_relation_versions`。  
**不做：** 复杂 UI 审计（可只 API）。  
**Files:** `url_relations.py`, `tests/test_url_relations.py`  
**依赖：** 完整 T5  
- [ ] mismatch/环测试；历史 version 重读与当前图可分离  
- [ ] Commit `feat: URL relation conflicts and versioned graphs`

---

### Task 7: 业务配置 + 快照事务

**目标：** 保存业务/转化/MoneyPages；**同事务**写主数据+新 `SiteConfigVersion`（version 唯一、snapshot 完整）；禁止改旧快照。  
**并发：** `SELECT … FOR UPDATE` site 行或 `INSERT version` 遇 UK 重试。  
**依赖：** T4,T2  
**测试：** 并发双保存得 version 1 与 2；旧 snapshot fixed=100 不变；重算指定 version  
- [ ] Commit `feat: immutable site config snapshots with transactional versioning`

---

### Task 8: OAuth

**目标：** GETDEL state；固定 redirect；user+site 绑定；无 refresh 不覆盖；单事务 callback。  
**不做：** 多 Google 账号。  
**依赖：** T4  
**测试：** 重放 400 且 binding 仍为 1  
- [ ] Commit `feat: hardened Google OAuth with atomic one-time state`

---

### Task 9: Sync 锁 + Coverage + rankable 日

**目标：** DB 锁；幂等 upsert；`rankable_day_statuses`；定义评估缺行≠0（与 T11 协作）。  
**接口：** `is_rankable_day := gsc_page complete ∧ ga4_landing_event complete`  
**依赖：** T2  
- [ ] 测 page complete query partial；缺 conversion/definition_status ≠ zero  
- [ ] Commit `feat: dataset coverage and sync locks`

---

### Task 10: GSC 同步

**目标：** 三分页；per-dataset coverage；不填洞；退避。  
**依赖：** T9  
- [ ] Commit `feat: GSC sync with per-dataset coverage`

---

### Task 11: GA4 + 能力硬门槛 + 全局归属 + 定义日状态

**目标：** 来源日表；按 snapshot 评估每定义；写 `ga4_definition_date_status`；unique 经 `ga4_dedupe_attribution` 原子归属。  
**依赖：** T7,T9 + `GA4_CAPABILITIES.md`

#### `GA4_CAPABILITIES.md`（全部满足才 `unique_ready`）

**基础五项：** (1) 所需事件 (2) dedupe key name+value (3) 会话入口 (4) 归属到 date/channel/landing (5) 次数与金额同一事件集合  

**数据质量硬门槛（响应元数据）：**

| 检查 | 处理 |
| --- | --- |
| samplingMetadatas / 抽样 | 相关查询 → partial，不得 unique 完整 |
| dataLossFromOtherRow / `(other)` | 不得宣称完整 |
| dataTruncationReasons | partial |
| subjectToThresholding | 相关数据不得直接完整 |
| schemaRestrictionResponse / 缺自定义 dedupe 维 | 不得 unique_ready |
| 增维后事件集合变化 | 次数与金额必须可证明同源集合 |

`runReport` 行 **不是**天然单事件；高基数维可能折叠进 `(other)`。完整未抽样事件级数据优先路径为 BigQuery Export（**一期可选/文档化**，未接 BQ 则不得假装事件级全量）。

聚合≠明细入口；失败 → partial。同步写 definition_date_status、scope_coverage、revision/outbox。

- [ ] 测：跨 LP；能力/质量门槛；缺 definition_date_status≠0；两定义  
- [ ] 测：归属失效 Outbox；跨日重算；scope 不全；max epoch 不掩盖 stale；unique+aggregate_only≠known0；时区不一致不得 complete  
- [ ] Commit `feat: GA4 sync with capability, revision outbox, scope coverage`

---

### Task 12: SafeHttpClient 三层验收

**目标：** 唯一出站客户端；强制钉 IP。  
**验收分层：**  
1. **DNS：** 全部 IP 校验，任一非法即拒  
2. **Transport：** 实际 socket 对端 = 已校验 IP（非再解析域名）  
3. **TLS/HTTP：** SNI/Host/证书对应原始域名  

覆盖 IPv4/IPv6、DNS 变化、重定向、代理 env、非标准端口。防火墙仅第二道防线。  
**依赖：** T1  
- [ ] Commit `feat: SafeHttpClient with three-layer pin verification`

---

### Task 13: 价值引擎

**状态字段冻结（页面行）：**

| 字段 | 职责 |
| --- | --- |
| `landing_page_realized_value` | 金额（known 完整值或 partial 小计） |
| `landing_page_realized_value_status` | **仅**描述该金额是否完整 known / partial / unknown |
| `data_completeness` | 来源/覆盖完整度摘要 |
| `is_rankable` | 默认主榜门；**要求** realized_status=known（服务端强制） |
| ~~value_status~~ | **禁止**出现在 PageValueRow |

定义行用 `ga4_conversion_daily.row_result_status`；评估完成用 `ga4_definition_date_status`。

**重算钉住（完整）：**  
`config_version` + `identity_rules_version` + `normalization_algorithm_version` + **`url_relation_version`** + **`attribution_revision`（按定义）** + `calculation_version`。  
禁止读当前 `url_relations` / 当前 normalize 解释历史。新快照 insert；`site_value_head` 更新指针；旧快照不可变；stale 头不得作默认完整主榜。

**公式：** Σ known 贡献；partial 小计不进默认主榜。

**必测：** 跨 LP；历史全套版本钉住；归属失效→head stale→重算；跨日+scope；max epoch 不掩盖；组合状态；缺 definition_date_status≠0；unique+aggregate_only≠known0  
**依赖：** T5–T11  
- [ ] Commit `feat: page value engine with revision-aware freshness`

---

### Task 14: Values API

**目标：** dashboard / page-values / data-health；schema_version；`is_rankable` 服务端计算；OpenAPI 冻结。  
**依赖：** T13  
- [ ] Commit `feat: values APIs and frozen OpenAPI contract`

---

### Task 15: Disconnect / Revoke / 删站 / 审计

**目标：**  
- Disconnect：删本地 token；可选 Revoke（失败不恢复 token）  
- 删站：先写 `audit_events`（site_id_historical，无 FK cascade）→ 取消 running jobs → 级联删业务  
- Worker 见站点已删 → no-op  
**不做：** 软删回收站。  
**Files:** routes_google/sites, audit helpers, tests  
**依赖：** T8,T2  
- [ ] 测 revoke 失败仍无 token；删站后 audit 在  
- [ ] Commit `feat: disconnect revoke delete with durable audit`

---

### Task 16: React 五页

**目标：** 五页+Login+Sites；siteId 缓存隔离；展示 realized_status / partial 分区 / 按定义拆分；无 AI。  
**依赖：** T14 契约（可提前按冻结 OpenAPI 开发）  
- [ ] ranking + siteId 测试 → Commit `feat: Website Intelligence React console`

---

### Task 17: 验收

**目标：** 自动化夹具 + 手工清单或正式延期单（签字人/原因/未完成/责任人/日期）。  
**依赖：** M1–M4 代码  
- [ ] Commit `test: P0 acceptance fixtures and deferral template`

---

## 可靠性测试矩阵

| 场景 | 预期 | Task |
| --- | --- | --- |
| page complete, query partial | 日可排名 | T9/T10 |
| 无 key 多事件 | **不被**唯一索引压成 1 行；进 daily 或带 observation_id | T2/T11 |
| landing complete, unique unsupported / 抽样/(other) | 不进 known realized | T11/T13 |
| 同事件两定义 | 独立计算 | T11/T13 |
| **同 unique 跨 LP** | 不双计 | T11/T13 **M3** |
| **历史 config+identity+norm+relation 重算** | 全套版本钉住 | T6/T7/T13 **M3** |
| **归属歧义失效** | revision++；Outbox；head stale；重算 | T11/T13 **M3** |
| **跨日 unique + scope 不全** | 受影响日重算；不得 complete | T11 **M3** |
| **max(key epoch) 不变但某 key 变了** | 旧聚合仍被标 stale（靠 revision） | T11 **M3** |
| 无 definition_date_status | ≠ known zero | T11/T13 |
| unique + aggregate_only | ≠ known zero | T11/T13 |
| 时区不一致 | 日数据不得 complete | T11 |
| 一定义 known 另一 partial | 页面 partial，不进主榜 | T13 |
| 重复同步无冲突 | 不翻倍；不改 winner | T9–T11 |
| DNS 变化 | Transport 层阻止 | T12 |

---

## 计划自检

| 要点 | Task |
| --- | --- |
| 数据字典硬性门禁 | T2 |
| Raw 部分唯一索引（禁 NULLS NOT DISTINCT 压无 key） | T2/T11 |
| attribution_revision + Outbox + site_value_head | T2/T11/T13 |
| dedupe_scope_coverage | T2/T11 |
| url_relation_versions | T2/T6/T13 |
| 兼容矩阵 + 质量元数据门槛 | T11 |
| ga4_property_timezone | T2/T8/T11 |
| 并行：T5 等 T4；normalize 可与 T3 并行准备 | 依赖图 |
| 复合 FK (site_id, identity_rules_version) | T2 |
| M3 必测 | 矩阵 |

---

## 本轮修订（冻结前 v1.0 候选）

1. **P0** 修复 raw 唯一索引：有 key 部分唯一；无 key 不压扁  
2. **P0** `attribution_revision` + Outbox + `site_value_head`；禁用 max(epoch)  
3. **P0** `ga4_dedupe_scope_coverage` 证明跨日范围完整  
4. **P0** `url_relation_versions`；历史重算钉住关系图  
5. **P1** `ga4_property_timezone` 与日期口径  
6. **P1** GA4 抽样/(other)/截断/threshold 等质量门槛  
7. **P1** 完整 counting_mode×capability 兼容矩阵  
8. 校正 T3/T5 并行表述；复合 FK  

**不新增里程碑；仍为 17 Tasks。**

---

**Plan:** `docs/superpowers/plans/2026-11-30-data-foundation.md`

修完本轮后可作为 **v1.0 冻结候选**。请确认是否冻结并开始 **M1**；选择 Subagent-Driven 或 Inline。
