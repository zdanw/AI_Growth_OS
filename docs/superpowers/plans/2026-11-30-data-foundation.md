# Website Intelligence（统一数据层）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans.  
> **禁止**单 Agent 跑完 T1–T17；按四里程碑验收。  
> **禁止**自行重定义公共字段。  
> **硬性门禁（非建议）：T2 必须产出并评审通过独立文件 `apps/api/docs/DATA_DICTIONARY.md`（每表字段/类型/null/默认/UK/索引/FK/ON DELETE 齐全）。本 Implementation Plan 中的表摘要 ≠ 已完成字典；不得因计划已列部分字段而提前放行 ORM。**

**Goal:** 交付第一期 Website Intelligence：GSC/GA4/爬虫/业务配置 → 可信 Landing Page Value 主榜 + 五页工作台。

**Architecture:** FastAPI + ARQ + PostgreSQL + Redis + React。DB 部分唯一索引保障 sync 锁。GA4 来源层 / 转化层 / 明细 / **定义日评估** / **全局 dedupe 归属** 分表。Coverage 仅来源 dataset。

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, ARQ, httpx, PostgreSQL 16, Redis 7, React 18 + Vite + TS, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-11-30-data-foundation-design.md`

## Global Constraints

- LPV = 会话入口价值；禁止「页面直接收入」。
- 默认主榜：`is_rankable=true` **且** `landing_page_realized_value_status=known`（后端强制，前端不推断）。
- **删除** PageValueRow 上泛化的 `value_status`；页面层用 `landing_page_realized_value_status` + `data_completeness` + `is_rankable`。
- known+0 / unknown / partial 三分法；缺行 ≠ 0。
- Unique scope = `site_id + conversion_definition_id + config_version + event_name + dedupe_key_name + dedupe_key_value`（**含 key_name**）；`config_version` **必须**不可变引用同一 `ga4_binding_id`+`ga4_binding_version`，禁跨 Property 合并。
- 全局去重以 `ga4_dedupe_attribution` **UNIQUE + 事务内原子归属** 为保证；raw 表唯一索引 **不能**单独保证不双计。
- **Binding 统一模型（P0）：** `site_google_bindings.id` = UUID PK；UK `(site_id, binding_version)`；Config **同时**存 `ga4_binding_id`+`ga4_binding_version` 且复合 FK 证明同属一行；Raw/Daily 用 `ga4_binding_id`，经复合 FK 与 config 对齐。
- **Winner 变更（P0）：** 默认可保留、禁随意覆盖；冲突同事务重评；撤销 → conflict/unresolved；同事务递增 **attribution_revision** + **GA4 Outbox**；聚合用 revision 判定 freshness，**不用**单 key epoch 的 max。
- **跨日去重（P0）：** 不可变 scope proof + head；指纹含 binding/质量；proof **只证明其实际起止范围**；定义生效但早于 `scope_start_date` 的日期 unique **保持 partial/unknown**；已签发 proof **禁静默缩短**。
- **GA4 Outbox ≠ LPV 完成：** Outbox done = 定义级归属/贡献重算完成；**不得**据此 clear LPV head。
- **Value Recompute Queue（P0，`tasks_value`）：** 所有使 head stale 的输入变更（GSC/GA4/crawl/config/identity/relation/calculation/attribution）必须入队可追踪的 LPV 重算请求；幂等合并、租约、重试；**仅**完整 `input_manifest` CAS 通过才可将 head 标 fresh。
- **`site_value_head` PK = (site_id, channel, window_days)**；`expected_definition_revisions` + **`expected_input_manifest` / fingerprint**；任一输入变更须标 stale **并**入 Value Recompute。
- **来源↔Coverage 原子性（P0，T9/T10/T11）：** 同 `sync_batch_id` 事务内写来源数据 + coverage history + 当前指针；失败不得部分提交；**事务提交后**才可触发依赖该 coverage 的重算。
- **Attribution↔Raw：** 复合一致引用 + ON DELETE RESTRICT；同 binding/config；无 key：DB 生成列 + CHECK。
- **Raw 幂等（P0）：** 部分唯一索引 WHERE has_dedupe_key；无 key 禁 NULLS NOT DISTINCT；无 observation_id → 无事件级幂等；无 key **不入** Attribution。
- **页面多定义汇总（P1 冻结）：** 全 complete→**known**；任一 partial→**partial**；必要 failed→**failed**；缺评估凭证→**partial**（不可判定时 **unknown**）；币种不一致→**partial**；未生效不计缺失；全 complete 无贡献→known+0。
- `session_landing` 仅当能力+数据质量门槛通过；否则 unresolved → partial。
- `SiteConfigVersion` 不可变；复合 FK → identity_rules + **(ga4_binding_id, ga4_binding_version)**。
- **`identity_rule_versions` + `url_relation_versions`** 不可变；重算钉住完整 input_manifest。
- **GA4 Property：** 验证 Property ID + timezone + currency；切换/口径变更 → 新 binding 行 + 新 SiteConfigVersion；Daily/Raw UK 含 binding。
- SafeHttpClient：开发←T1，集成验收←T9 后；OAuth GETDEL；审计无 Site cascade；生产禁占位密钥。
- **T2 `DATA_DICTIONARY.md` = P0 阻断条件**（ORM 前硬门禁）。
- 四里程碑；M3 必测含：跨 LP、历史钉住、归属失效、跨日+scope 缺口日 partial、coverage 原子批、Value Recompute、input_manifest CAS。

## 里程碑

| M | Tasks | 验收 |
| --- | --- | --- |
| M1 | T1–T8 | 登录、建站、业务+快照、OAuth |
| M2 | T9–T12 | 同步不翻倍、coverage、SafeHttp、GA4 能力+数据质量门控 |
| M3 | T13–T15 | LPV；跨 LP；历史全套版本钉住；归属失效；跨日+scope coverage；Disconnect/删站 |
| M4 | T16–T17 | 五页工作流；夹具；真实 Google 或正式延期单 |

**并行（显式，已校正）：**  
T1→T2 串行。T2 后仅 T3。`normalize_url` 纯函数单测可与 T3 并行；完整 T5（含 DB）←T4。T4←T3；T6←T5；T7←T4；T8←T4；T9←T2；T10←T9；**T12 可自 T1 开发 SafeHttp，集成验收与爬虫调用须在 T9 之后**；T11←T9+T7；T13←T5–T11；T14←T13；T15∥T14；T16←T14 合入；T17 最后。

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
| `ga4_recompute_outbox` | **GA4 定义级**归属/贡献重算任务（≠ LPV head fresh） |
| `value_recompute_queue` | **LPV 页面级**整页重算请求（`tasks_value`） |
| `ga4_definition_date_status` | **定义×日×config 评估完成凭证** |
| `ga4_dedupe_scope_proof` | **不可变**跨日去重范围完整性证明（append-only） |
| `ga4_dedupe_scope_coverage_head` | 当前 proof 指针（可变） |
| `source_date_coverage` | 来源 dataset 覆盖（当前指针） |
| `source_date_coverage_history` | 不可变 coverage generation / 质量证据 |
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
| ga4_binding_id | uuid | no | FK → `site_google_bindings.id`；**UK 维度**，防跨 Property 覆盖 |
| sync_batch_id | uuid | no | 与 coverage 同事务批次 |
| sessions | int | no | API 值 |
| event_count | int | no | API 聚合次数 |
| actual_value | numeric(18,4) | yes | API 价值 |
| source_currency | char(3) | yes | GA4 属性币种 |
| timezone_at_write | text | no | |
| created_at / updated_at | timestamptz | no | |
| **UK** | (site_id, date, raw_path, channel_group, event_name, **ga4_binding_id**) | | |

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
| aggregate_count_capability | text | no | ready\|degraded\|unsupported\|unknown |
| event_level_unique_capability | text | no | ready\|unsupported\|unknown |
| reasons | jsonb | no | default [] |
| attribution_revision | bigint | yes | 计算时所读定义级 revision；known unique 必填 |
| created_at / updated_at | timestamptz | no | |
| **UK** | (site_id, date, raw_path, channel_group, event_name, conversion_definition_id, config_version) | | |
| **Binding 口径** | 经 `(site_id, config_version)` → SiteConfig 的 `ga4_binding_id`/`version`；禁跨 binding 混算 | | |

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
| dedupe_key_name | text | **yes** | 无 key 时 **NULL**；有 key 时 trim 后非空 |
| dedupe_key_value | text | **yes** | NULL=缺键，**不入** attribution |
| has_dedupe_key | bool | no | **GENERATED ALWAYS**（见下）；禁止应用手写矛盾值 |
| event_value | numeric(18,4) | yes | |
| source_currency | char(3) | yes | |
| ga4_binding_id | uuid | no | = `site_google_bindings.id`；复合 FK 与 config 对齐（见下） |
| sync_batch_id | uuid | no | 与 coverage 同事务 |
| property_timezone_at_write | text | no | 事件所属属性时区 |
| session_id | text | yes | |
| session_landing_path | text | yes | |
| source_observation_id | text | yes | 无 key 幂等用 |
| counts_toward_known | bool | no | default false |
| observed_at | timestamptz | no | |
| created_at | timestamptz | no | |
| **复合 UK（有 key，供 attribution 引用）** | (site_id, conversion_definition_id, config_version, event_name, dedupe_key_name, dedupe_key_value, id) 或字典规定的可引用唯一键 | | 见 attribution FK |

**无 key 数据库约束（P0 冻结 — 禁止仅靠应用约定）：**

```sql
-- 写入前规范化：trim；空串 → NULL（应用或 BEFORE INSERT 触发器）
ALTER TABLE ga4_landing_event_raw
  ADD COLUMN has_dedupe_key boolean
  GENERATED ALWAYS AS (
    dedupe_key_name IS NOT NULL AND dedupe_key_value IS NOT NULL
  ) STORED;

ALTER TABLE ga4_landing_event_raw
  ADD CONSTRAINT chk_ga4_raw_dedupe_key_consistency CHECK (
    (has_dedupe_key = TRUE
      AND dedupe_key_name IS NOT NULL AND dedupe_key_name <> ''
      AND dedupe_key_value IS NOT NULL AND dedupe_key_value <> '')
    OR
    (has_dedupe_key = FALSE
      AND dedupe_key_name IS NULL
      AND dedupe_key_value IS NULL)
  );
```

**幂等索引（P0 — 禁止对 NULL key 使用 NULLS NOT DISTINCT）：**

```sql
CREATE UNIQUE INDEX uq_ga4_event_raw_obs_with_key
ON ga4_landing_event_raw (
  site_id, date, raw_path, channel_group, event_name,
  conversion_definition_id, config_version,
  dedupe_key_name, dedupe_key_value
)
WHERE has_dedupe_key = TRUE;

CREATE UNIQUE INDEX uq_ga4_event_raw_obs_no_key
ON ga4_landing_event_raw (
  site_id, date, raw_path, channel_group, event_name,
  conversion_definition_id, config_version,
  source_observation_id
)
WHERE has_dedupe_key = FALSE AND source_observation_id IS NOT NULL;
```

规则：
- **禁止**把「仅聚合报告行」写入 raw 伪装成单次事件；聚合只进 `ga4_landing_event_daily`。
- `has_dedupe_key=FALSE` **不得**进入 Attribution。
- 无 key 且无 `source_observation_id` → **不得**假装具备事件级幂等；只更新 daily 或标 partial。
- `dedupe_key_name` / `dedupe_key_value` 均 trim；空串视为 NULL。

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
| winner_raw_event_id | uuid | yes | 指向 raw.id；unresolved 时 null |
| winner_date | date | yes | 必须 = winner raw.date |
| winner_raw_path | text | yes | 必须 = winner raw.raw_path |
| winner_channel_group | text | yes | 必须 = winner raw.channel_group |
| attribution_method | text | no | session_landing \| deterministic_fallback \| unresolved |
| status | text | no | attributed \| conflict \| unresolved |
| conflict_reason | text | yes | |
| attribution_epoch | int | no | 仅该 key；禁用 max(epoch) 判新鲜 |
| created_at / updated_at | timestamptz | no | |
| **UK** | (site_id, conversion_definition_id, config_version, event_name, dedupe_key_name, dedupe_key_value) | | |

**Winner↔Raw 一致性（P0 — T2 必须建库约束）：**
1. `FOREIGN KEY (winner_raw_event_id) REFERENCES ga4_landing_event_raw(id) ON DELETE RESTRICT`（禁 CASCADE 静默拆归属）。  
2. 另建可引用复合唯一：attribution 的 (site_id, conversion_definition_id, config_version, event_name, dedupe_key_name, dedupe_key_value, winner_raw_event_id) 必须能匹配 raw 同行同 scope；用复合 FK 或触发器强制 winner 的 site/def/config/event/key 与 attribution 自身一致。  
3. 删除被引用 raw：**禁止**静默 CASCADE；须先跑归属失效事务（revision++、Outbox、head stale）再删，或 RESTRICT 失败。  
4. Attribution / Raw / Revision / Outbox / Conversion 的 (site_id, conversion_definition_id, config_version) 须复合 FK 或 CHECK，防跨站引用。  
5. **Binding 口径：** Raw / Daily / Attribution / ConversionDaily 均须能证明与所钉 `config_version` 的 **同一** `ga4_binding_id`（及 version）一致；禁止不同 Property 的观察落入同一 attribution scope（即便 event_name + dedupe key 碰巧相同）。  
6. Raw 复合 FK（示意）：`(site_id, config_version, ga4_binding_id)` → Config 暴露的 `(site_id, version, ga4_binding_id)` 唯一键（或触发器等价），保证 Raw 的 binding **就是** Config 引用的那一行。

#### `ga4_attribution_revision`（站点×定义×config 单调修订号）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| site_id | uuid | no | PK 部分 |
| conversion_definition_id | uuid | no | PK 部分 |
| config_version | int | no | PK 部分 |
| revision | bigint | no | 单调递增 |
| updated_at | timestamptz | no | |
| **PK** | (site_id, conversion_definition_id, config_version) | | |

#### `ga4_recompute_outbox`（**仅** GA4 定义级）

| 字段 | 类型 | 业务 |
| --- | --- | --- |
| id | uuid PK | |
| site_id | uuid | |
| conversion_definition_id | uuid | 触发定义 |
| config_version | int | |
| affected_dates | date[] | 任务载荷中的日期集合 |
| affected_dates_hash | text | 规范化排序后的 hash；**载荷指纹一部分** |
| payload_version | int | 任务创建时 =1；仅 pending 合并时递增 |
| attribution_revision | bigint | 该定义入队时 revision |
| status | pending\|leased\|processing\|done\|failed\|superseded | |
| lease_owner | text null | Worker id |
| lease_until | timestamptz null | 租约 |
| attempt_count | int | default 0 |
| last_error | text null | |
| successor_outbox_id | uuid null | 被 supersede 时指向后继 |
| created_at / updated_at / completed_at | timestamptz | |

**职责边界（P0/P1）：** `done` = 该定义受影响日的归属/conversion 贡献已按目标 revision 重算完毕。**不等于** LPV head fresh，**不得** CAS 更新 `site_value_head`。完成后须入队 / 唤醒 **Value Recompute**。

**入队 / 合并（P0 冻结）：**

1. **协调锁：** 事务内先对 `(site_id, conversion_definition_id, config_version)` 取 advisory/`FOR UPDATE` 行锁（如 revision 行），再合并/创建 Outbox。  
2. **pending：** 允许合并 `affected_dates`、重算 hash、`payload_version++`。  
3. **leased / processing：禁止**改已领取载荷；新变更 → **后继** pending。  
4. 旧任务标 `superseded` **仅当**后继已入队（同事务）。  
5. 完成时校验 `(affected_dates_hash, payload_version, attribution_revision)`；不一致 → 不得标 done。  
6. 有效任务键以协调锁 + status 为准；勿把可变 hash 当跨状态唯一主键。

#### `value_recompute_queue`（LPV 页面级 — `tasks_value`）

| 字段 | 类型 | 业务 |
| --- | --- | --- |
| id | uuid PK | |
| site_id | uuid | |
| channel | text | |
| window_days | int | |
| reason | text | attribution\|gsc_sync\|ga4_sync\|crawl\|config\|identity\|relation\|calculation\|… |
| trigger_ref | jsonb | 如 outbox_id / sync_batch_id / config_version |
| requested_input_fingerprint | text null | 可选目标 |
| status | pending\|leased\|processing\|done\|failed\|superseded | |
| lease_owner / lease_until | | |
| payload_version | int | pending 合并时递增 |
| attempt_count / last_error | | |
| created_at / updated_at / completed_at | | |

**P0 规则：**
1. **所有**使 head stale 的输入变化必须产生可追踪的 Value Recompute 请求（幂等合并、租约、重试）。  
2. Worker 整页重算 → 写 snapshot → **仅当** `input_manifest` 全等且无更新中的冲突任务时 CAS head → fresh。  
3. GA4 Outbox done **只是**触发原因之一，不是 head 完成条件。

#### `site_value_head`（可变当前默认快照指针）

| 字段 | 类型 | 业务 |
| --- | --- | --- |
| site_id | uuid | |
| channel | text | all \| organic \| google_organic |
| window_days | int | 28 \| 90 \| … |
| current_snapshot_id | uuid null | FK snapshots |
| is_stale | bool | true → API 拒绝当默认完整主榜 |
| stale_reason | text null | |
| expected_definition_revisions | jsonb | **仅** attribution 定义向量（防旧 Worker clear stale） |
| expected_input_manifest | jsonb | **完整** LPV 输入清单（新鲜度权威） |
| expected_input_fingerprint | text | manifest 规范化 hash |
| updated_at | timestamptz | |
| **PK** | **(site_id, channel, window_days)** | 每渠道×窗口一个 head |

**`expected_definition_revisions`（保留，非完整新鲜度凭证）：**

```json
{
  "config_version": 3,
  "definitions": {
    "<definition_uuid>": 12,
    "<definition_uuid>": 7
  }
}
```

比较：键集与参与定义一致；各 revision 数值全等。**单独不足以**证明快照仍新鲜。

**`expected_input_manifest` / fingerprint（P0 冻结 — 完整新鲜度凭证）：**

```json
{
  "site_id": "...",
  "channel": "organic",
  "window_days": 28,
  "config_version": 3,
  "ga4_binding_id": "...",
  "ga4_binding_version": 2,
  "identity_rules_version": 5,
  "normalization_algorithm_version": "norm-v1",
  "url_relation_version": 4,
  "calculation_version": "lpv-v1",
  "attribution_revision_by_definition": {
    "<definition_uuid>": 12,
    "<definition_uuid>": 7
  },
  "source_coverage": {
    "gsc_page": { "generations": { "2026-11-01": 3 }, "fingerprint": "..." },
    "ga4_landing_event": { "generations": { "2026-11-01": 9 }, "fingerprint": "..." },
    "crawl": { "generations": {}, "fingerprint": "..." }
  }
}
```

`page_value_snapshots` 同步写入同一 `input_manifest` + `input_fingerprint`。

**失效义务：** SiteConfig / identity / normalization / url_relation / calculation_version / 来源 coverage 或 attribution revision **任一变化**，必须在同一事务或可靠失效流程中：相关 head `is_stale=true` **且** 入队 `value_recompute_queue`（不得只标 stale 而无重算入口）。

非 head 的渠道/窗口查询：按需计算或读历史 snapshot，**不**占用/覆盖其他 head。  
**不可变** snapshots 永不改 stale；新鲜度只经 head + Value Recompute CAS。

##### Winner 变更 + GA4 Outbox 入队（P0）— 单事务

同一 DB 事务内按固定锁顺序（建议：`sites` → `ga4_attribution_revision` → `ga4_dedupe_attribution` → raw → ga4_outbox → value_recompute_queue → `site_value_head`）：  
归属变更 → key epoch++ → **definition revision++** → GA4 Outbox upsert/后继 → head stale → **Value Recompute 入队**。  
禁静默改 winner；禁 max(key epoch)。

##### GA4 Outbox Worker（P0）— 定义级

领取 → 重算该定义受影响日的 attribution/conversion → 校验 payload → 标 done → **确保 Value Recompute 已入队**。禁止更新 `site_value_head` 为 fresh。

##### Value Recompute Worker（P0，`tasks_value`）— 页面级 + input_manifest CAS

1. 领取 Value Recompute（租约）；固化载荷。  
2. **整页重算**全部适用定义与来源输入；组装 `input_manifest_at_start`。  
3. Manifest 已漂移 → 可写历史 snapshot，**不得** clear stale；任务 superseded（后继须已入队）。  
4. 写快照前再读 `manifest_now`；校验载荷未变。  
5. CAS 更新对应 head 为 fresh，**仅当**：  
   - `manifest_at_start == manifest_now ==` 快照 `input_manifest`；  
   - 不存在会抬高输入的 pending/leased/processing Value Recompute（及未完成的关键 GA4 Outbox，若仍影响本窗口）；  
   - `UPDATE … WHERE expected_input_fingerprint = $fp AND expected_definition_revisions = $vec AND …`。  
6. 旧 Worker 不得 clear 较新 stale（必测）。  
7. 消费幂等：同 queue id 完成两次不得双写矛盾 head。

#### `source_date_coverage` + `source_date_coverage_history`（P0）

**当前指针表 `source_date_coverage`（可变 UK 一行）：**

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| source | text | no | gsc\|ga4\|crawl |
| dataset | text | no | …\|ga4_landing_event\|… |
| date | date | no | |
| status | text | no | complete\|partial\|delayed\|failed |
| coverage_generation | bigint | no | 该日该 dataset 每次成功同步/状态变更递增 |
| content_fingerprint | text | yes | **对应本批实际提交数据集** |
| quality_flags | jsonb | yes | sampling/(other)/truncation/threshold/schema 等 |
| ga4_binding_id | uuid | yes | GA4 dataset 必填 |
| ga4_binding_version | int | yes | GA4 dataset 必填；与 id 同行 |
| sync_batch_id | uuid | no | 本批唯一 id |
| current_history_id | uuid | yes | 指向最新不可变历史行 |
| reason | text | yes | |
| **UK** | (site_id, source, dataset, date) | | |

**`source_date_coverage_history`（append-only）：** 每次 generation/status/quality/binding 变更 **insert** 完整证据行（含 generation、fingerprint、quality_flags、`ga4_binding_id`/`version`、`sync_batch_id`、evaluated_at）。禁止只保留当前状态却要求历史 proof 可审计。

**来源↔Coverage 原子批（P0 — T9/T10/T11 共同约束）：**
1. 每次同步批次有唯一 `sync_batch_id`。  
2. **同一 DB 事务**内完成：来源数据写入/upsert + Coverage History insert + Coverage 当前指针更新（`coverage_generation++`、fingerprint、quality）。  
3. `content_fingerprint` 必须对应本次实际提交的数据集。  
4. 事务失败 → 数据与 Coverage **均不得**部分可见。  
5. **仅事务提交成功后**，才允许触发依赖该 Coverage 的 Value Recompute / 下游重算。  
6. 禁止 Worker 读到「新 generation 指针」却读到旧/残缺来源行。

**complete 含义：** 该日通过完整性检查（非截断、非 delayed、非「仅有行存在」）；禁止「有记录即 complete」。

#### `ga4_dedupe_scope_proof`（不可变证明记录）+ `ga4_dedupe_scope_coverage_head`（当前指针）

**推荐模型（P0）：** 每轮核对写入 **append-only** `ga4_dedupe_scope_proof`；`ga4_dedupe_scope_coverage_head` 仅指向最新 proof id。

**`ga4_dedupe_scope_proof`：**

| 字段 | 类型 | 业务 |
| --- | --- | --- |
| id | uuid PK | 不可变 |
| site_id / conversion_definition_id / config_version | | |
| ga4_binding_id | uuid | 签发时钉住 |
| ga4_binding_version | int | 与 id 同行 |
| scope_start_date | date | **max(定义生效日, 数据源最早可验证完整日)**；签发后 **永久保留原边界** |
| scope_end_date | date | **已完整同步的水位日**（非「今天」） |
| reconciliation_generation | bigint | |
| source_dataset | text | 如 ga4_landing_event |
| source_coverage_fingerprint | jsonb | **完整指纹**（结构见下） |
| status | complete\|partial\|failed | 本轮结论 |
| reason | text | |
| reconciled_at | timestamptz | |
| **禁止 UPDATE** | | |

**`source_coverage_fingerprint` 至少覆盖（P0）：**
- GA4 Property ID / `ga4_binding_id` / `binding_version` / Property timezone  
- dataset 与查询维度定义  
- 分页及查询分片完成情况  
- sampling、`(other)`、truncation、thresholding、schema restriction 等质量结果  
- 每日 `coverage_generation` + status  

**`ga4_dedupe_scope_coverage_head`：** UK (site_id, conversion_definition_id, config_version) → `current_proof_id`；可变。

**语义：**
1. complete ⟺ **proof 自身起止范围内**每日均通过完整性检查，且 fingerprint 全字段绑定。Proof **只证明** `[scope_start_date, scope_end_date]`。  
2. **缺口日（P0）：** 若定义生效日 **早于** `scope_start_date`（例：定义 11-01 生效，最早可验证完整日 11-05 → proof 从 11-05 起），则 **11-01…scope_start_date-1** 的 unique 结果必须保持 **partial 或 unknown**；**禁止**因后续区间 scope complete 而把缺口日也判 complete。  
3. fingerprint **任一字段**变化 → 旧 proof **立即失效**；依赖其的 unique **不得**再 complete；触发重评、revision++、GA4 Outbox + Value Recompute。  
4. 恢复 complete 必须新 proof 全范围重核。  
5. 「有行」≠ complete。  
6. **边界不变性：** 已签发 proof 保留原起止。无法继续验证历史范围时 → **使 proof 失效**，**禁止**缩短起点后继续宣称完整。

必测：`test_source_coverage_change_invalidates_dedupe_scope_coverage`；`test_binding_change_invalidates_scope_proof`；`test_dates_before_scope_start_remain_partial`；`test_old_recompute_worker_cannot_clear_newer_stale_head`；跨日/歧义归属测试。

#### `ga4_definition_date_status`（定义级评估凭证）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| date | date | no | |
| conversion_definition_id | uuid | no | |
| config_version | int | no | |
| requested_counting_mode | text | no | event_count \| unique_conversion_id |
| status | text | no | complete\|partial\|failed |
| aggregate_count_capability | text | no | ready\|degraded\|unsupported\|unknown — **聚合计数能力** |
| event_level_unique_capability | text | no | ready\|unsupported\|unknown — **事件级 unique 能力** |
| evaluated_at | timestamptz | no | |
| reason | text | yes | |
| **UK** | (site_id, date, conversion_definition_id, config_version) | | |

> **废弃**单一模糊的 `capability_status` 作为唯一字段；若保留兼容列，必须明确映射自上述两维，禁止混用。

##### 兼容矩阵（P1 冻结 — 双能力维度）

| 请求口径 | 聚合能力 | Unique 能力 | 来源完整 | 跨日 scope | 定义日 status |
| --- | --- | --- | --- | --- | --- |
| event_count | ready | unsupported | 是 | n/a | **complete**（可 known zero） |
| event_count | ready | ready | 是 | n/a | **complete** |
| event_count | degraded/unsupported | 任意 | 任意 | n/a | partial 或 failed |
| unique_conversion_id | ready | ready | 是 | **scope complete 且未 stale** | **complete** |
| unique_conversion_id | ready | unsupported | 是 | 任意 | **partial**（禁 known zero；**不**因 unique 不可用而否定「若改用 event_count 本可 complete」——但本行仍按 unique 请求判 partial） |
| unique_conversion_id | 非 ready | 任意 | 任意 | 任意 | partial 或 failed |
| 任意 | unknown | 任意 | 任意 | 任意 | **不得 complete** |
| 任意 | 任意 | 任意 | 截断/缺失 | 任意 | **partial** |
| 任意 | 任意 | 任意 | 失败 | 任意 | **failed** |

**原则：** Unique 不可用 ≠ 否定 Event Count 完整性；聚合完整 ≠ Unique 完整。  
**`status=complete` 含义（P1 冻结）：** 该定义在该日所需的 **全部渠道、landing path、分页与查询分片** 均已评估且通过；**禁止**某一部分查询完成就写 complete。  
**complete + known zero：** 有 definition_date_status；来源日完整；**对应请求口径的能力维 ready**；unique 时 scope complete 且未 stale；无正向贡献。  
无本表行 → 不得推断 known zero。

##### 页面多定义状态汇总（P1 冻结 — 最终映射）

页面某日 / 窗口的 `landing_page_realized_value_status`：

| 条件 | 页面状态 |
| --- | --- |
| 所有适用定义 complete，且其他必要来源完整、归属可信、币种一致 | **known** |
| 任一适用 definition 为 **partial** | **partial** |
| 任一**必要** definition 为 **failed** | **failed**（保留失败原因码；API/前端/测试不得另释） |
| 缺少某适用定义的 `definition_date_status` 行 | **partial**；若连是否适用都不可判定 → **unknown** |
| 定义在该日 **未生效** | **不**当作缺失定义 |
| 所有适用定义均 complete **且**无正向金额贡献 | **known + 0** |
| 币种不一致 / `currency_mismatch` | **partial**；禁止相加与静默换汇；**不得**进默认主榜 |

「适用」= config 快照中启用、且日期落在定义生效区间内、且与请求 channel/window 相关。  
「必要」：由 **SiteConfigVersion 内明确标记**（默认：所有适用定义均为必要）；**禁止** Worker 临时判定。

**币种（T13）：** 汇总仅同一 `value_currency`；`source_currency` ≠ 定义 `value_currency` → `currency_mismatch`，不得作 known contribution；诊断小计可展示，禁入主榜。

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
| **禁止** | UPDATE / DELETE（应用层禁权 + DB 触发器或 revoke）；被快照引用时 **ON DELETE RESTRICT** | | |

`normalization_algorithm_version` 必须映射到仓库内 **可执行** 的历史实现（registry：`norm-v1` → 模块路径）；仅存字符串而无实现 → 历史重算失败。

#### `url_relation_versions`（不可变关系图 — 一期必建）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | |
| version | int | no | |
| graph_json | jsonb | no | 完整关系边快照，或可还原变更日志+基线 |
| graph_hash | text | no | |
| created_at | timestamptz | no | |
| **UK** | (site_id, version) | | |
| **禁止** | UPDATE / DELETE；被 `page_value_snapshots` 引用时 **ON DELETE RESTRICT** | | |

运行时 `url_relations` = 当前图；提交修复后递增版本快照。  
历史重算钉住 `url_relation_version`；**任一钉住版本对象缺失 → 重算失败**，禁止回退读当前图（`test_historical_recompute_fails_if_pinned_version_unavailable`）。

#### `site_google_bindings` / GA4 Property 绑定（P0 — 统一 ID 模型）

| 字段 | 类型 | 业务 |
| --- | --- | --- |
| **id** | uuid | **PK**；Raw/Daily/Config 引用的权威 UUID |
| site_id | uuid | |
| ga4_property_id | text | **必填**；元数据验证后写入 |
| ga4_property_currency | char(3) | |
| **ga4_property_timezone** | text | IANA |
| binding_version | int | 站点内递增；属性/时区/币种变更 → **新行**（新 id + 新 version） |
| valid_from / valid_to | timestamptz | 历史区间；旧行只读 |
| **UK** | (site_id, binding_version) | |
| **UK** | (site_id, binding_version, id) | 供 Config 复合 FK：证明 id 与 version 同属一行 |

**禁止**让「裸整数 version」或「无 FK 的 UUID」各自单独充当引用而不互相校验。

#### `site_config_versions`

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| version | int | no | |
| snapshot_json | jsonb | no | 完整不可变 |
| snapshot_hash | text | no | |
| identity_rules_version | int | no | |
| **ga4_binding_id** | uuid | no | = bindings.id |
| **ga4_binding_version** | int | no | = 同行 binding_version |
| created_at | timestamptz | no | |
| **UK** | (site_id, version) | | |
| **UK** | (site_id, version, ga4_binding_id) | | 供 Raw 复合 FK 引用 |
| **FK** | `(site_id, identity_rules_version)` → `identity_rule_versions` ON DELETE RESTRICT | | |
| **FK** | `(ga4_binding_id)` → `site_google_bindings(id)` ON DELETE RESTRICT | | |
| **FK** | `(site_id, ga4_binding_version, ga4_binding_id)` → `site_google_bindings(site_id, binding_version, id)`（或等价复合唯一） ON DELETE RESTRICT | | **证明 id 与 version 同属一行** |

禁止 UPDATE snapshot_json。

**强制规则（P0）：** Property 切换或 timezone/currency 变更 → **新 binding 行**（新 UUID id + 新 binding_version）+ **新 SiteConfigVersion**（同时写入 id+version）。旧 config 下 Raw/Daily/Attribution/Conversion **不得**与新 Property 混 scope。Daily UK 含 `ga4_binding_id`，禁止同日同 path 跨 Property 覆盖。

**T11：** 同步前验证 Property ID/timezone/currency；不一致 → 新 binding+config，禁 silent 改写。  
**日期口径：** property timezone ≠ Site.timezone → 不得宣称日完整（或冻结「禁重桶」模式）；禁 silent remap。  
**原始事件：** Raw/Daily 钉住 `ga4_binding_id` + `property_timezone_at_write`。

#### 其它表要点

- `users`, `sites`, `google_credentials`, `site_google_bindings`  
- `url_identities`, `url_relations`（当前）, `url_match_issues`  
- `business_profiles`, `money_pages`  
- `sync_jobs` 部分唯一；`crawl_*`；**`sync_batch_id` 贯穿来源写与 coverage**  
- `page_value_snapshots`：`input_manifest`（含 `ga4_binding_id`+version）+ fingerprint；FK RESTRICT  
- `page_value_rows`：无泛化 value_status；币种与 mismatch；页面 status 映射见上  
- `ga4_conversion_daily`：经 config 证明 binding 口径  
- `value_recompute_queue`；`source_date_coverage_history`  
- `audit_events`：无 Site cascade  

**T2 完成定义（再次强调 — P0 阻断）：**  
本计划内的字段表是设计摘要。**真正门禁交付物**是独立 `DATA_DICTIONARY.md`，须覆盖 **全部** 表（含 users/sites/credentials/business/money/sync/crawl/snapshots/rows/outbox/revision/scope/coverage_history…）的字段、约束、索引、FK、删除策略，经评审合并后才可 ORM。摘要齐全 ≠ 字典完成。**未通过 = 禁止进入 ORM。**

- [ ] 写并评审通过完整 `DATA_DICTIONARY.md`（**P0 阻断**）  
- [ ] 约束测试：raw CHECK/生成列、attribution、revision、scope fingerprint 失效、复合 FK、版本 RESTRICT、禁删历史版本、coverage history  
- [ ] 禁止 NULLS NOT DISTINCT 压无 key  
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
**共同约束（P0）：** 来源写入 + coverage history + 当前指针 **同 `sync_batch_id` 事务**；提交后才触发 Value Recompute；head stale 必须有队列入口。  
**依赖：** T2  
- [ ] 测 page complete query partial；缺 conversion/definition_status ≠ zero；`test_sync_batch_atomic_data_and_coverage`  
- [ ] Commit `feat: dataset coverage and sync locks`

---

### Task 10: GSC 同步

**目标：** 三分页；per-dataset coverage；不填洞；退避。  
**共同约束：** 同 T9 原子批；成功提交后入队 Value Recompute（非仅标 stale）。  
**依赖：** T9  
- [ ] Commit `feat: GSC sync with per-dataset coverage`

---

### Task 11: GA4 + 能力硬门槛 + 全局归属 + 定义日状态

**目标：** 来源日表（UK 含 `ga4_binding_id`）；按 snapshot 评估每定义；写 `ga4_definition_date_status`；unique 经 `ga4_dedupe_attribution` 原子归属。  
**共同约束：** 同 T9 原子批；GA4 Outbox ≠ LPV fresh；Outbox 完成后入 Value Recompute。  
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

聚合≠明细入口；失败 → partial。同步写 definition_date_status、scope proof/head、revision、**GA4 Outbox**；事务提交后再触发 Value Recompute。  
同步前验证 Property ID / timezone / currency；Raw/Daily 钉住 `ga4_binding_id`。  
Property/timezone/currency 变更 → **新 binding 行（新 UUID）+ 新 SiteConfigVersion（id+version）**；禁跨 Property 覆盖 Daily 或入同一 attribution scope。

- [ ] 测：跨 LP；能力/质量门槛；缺 definition_date_status≠0；两定义  
- [ ] 测：归属失效 Outbox；跨日重算；scope 不全；`test_dates_before_scope_start_remain_partial`；`test_source_coverage_change_invalidates_dedupe_scope_coverage`；`test_binding_change_invalidates_scope_proof`；`test_sync_batch_atomic_data_and_coverage`；`test_ga4_outbox_done_does_not_clear_lpv_head`；`test_old_recompute_worker_cannot_clear_newer_stale_head`；leased 合并竞态；max epoch 不掩盖；event_count 在 unique unsupported 时仍可 complete；unique+unique-unsupported≠known0；时区不一致不得 complete；Property 变更新 binding id  
- [ ] Commit `feat: GA4 sync with capability, revision outbox, scope coverage`

---

### Task 12: SafeHttpClient 三层验收

**目标：** 唯一出站客户端；强制钉 IP。  
**验收分层：**  
1. **DNS：** 全部 IP 校验，任一非法即拒  
2. **Transport：** 实际 socket 对端 = 已校验 IP（非再解析域名）  
3. **TLS/HTTP：** SNI/Host/证书对应原始域名  

覆盖 IPv4/IPv6、DNS 变化、重定向、代理 env、非标准端口。防火墙仅第二道防线。  

**依赖（统一表述）：**  
- **开发：** 可自 **T1** 起实现与单元验收（不依赖 sync）。  
- **集成验收：** 必须在 **T9 之后**、爬虫实际调用 SafeHttp **之前**完成（与并行图一致：`T12 可自 T1 开发，集成验收与爬虫调用须在 T9 之后`）。  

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

**重算入口：** `value_recompute_queue` / `tasks_value`（与 GA4 Outbox **分界**，见上）。  

**重算钉住（完整 = `input_manifest`）：**  
`config_version` + **`ga4_binding_id` + `ga4_binding_version`** + `identity_rules_version` + `normalization_algorithm_version` + **`url_relation_version`** + **`attribution_revision`（按定义）** + `calculation_version` + **source coverage generations/fingerprints**。  
禁止读当前图/normalize。新快照 insert；**仅 Value Recompute Worker** 用 input_fingerprint CAS 更新 head；GA4 Outbox done ≠ head fresh。  
任一输入变更 → head stale **且** 入队 Value Recompute。

**公式：** Σ **同币种** known 贡献；partial / failed / `currency_mismatch` 不进默认主榜。  
**状态汇总：** 最终映射表（必要 failed→**failed**；缺凭证→partial/unknown；币种不一致→partial）。

**必测：** 跨 LP；历史全套版本钉住；`test_historical_recompute_fails_if_pinned_version_unavailable`；归属失效→stale→Value Recompute→旧 Worker 不能 clear；`test_ga4_outbox_done_does_not_clear_lpv_head`；跨日+scope 缺口日；input_manifest CAS；双能力维；缺 status≠0；必要 failed→页面 failed；`currency_mismatch`  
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
| **来源 coverage 变更** | 旧 scope coverage 失效 | T11 **M3** |
| **旧 Outbox 完成时已有更新 revision** | 不得把更新的 stale head 清成 fresh | T11/T13 **M3** |
| **max(key epoch) 不变但某 key 变了** | 靠 revision 标 stale | T11 **M3** |
| **钉住版本对象缺失** | 历史重算失败，不读当前 | T13 **M3** |
| 无 definition_date_status | ≠ known zero | T11/T13 |
| event_count + unique 能力 unsupported | 仍可 complete（聚合维 ready） | T11/T13 |
| unique + unique 能力 unsupported | ≠ known zero（partial） | T11/T13 |
| 时区不一致 | 日数据不得 complete | T11 |
| 一定义 known 另一 partial | 页面 partial，不进主榜 | T13 |
| 必要定义 failed | 页面 **failed** | T13 |
| 缺适用 definition_date_status | partial（不可判定→unknown） | T13 |
| 未生效定义无 status 行 | 不视为缺失 | T13 |
| head 复合键多 channel/window | 互不覆盖 | T2/T13 |
| 非 GA4 输入变更 | head stale **且** Value Recompute 入队 | T9–T13 |
| GA4 Outbox done | ≠ LPV head fresh | T11/T13 |
| config/identity/relation/coverage 变更 | stale + Value Recompute；manifest CAS | T13 |
| 同步批数据与 coverage | 同事务；失败无部分提交 | T9–T11 |
| Outbox pending 重复入队 | 合并 dates（协调锁） | T11 |
| Outbox leased 时新变更 | 不改载荷；后继任务 | T11 |
| 跨 Property 同日同 path | Daily UK 含 binding_id，不覆盖 | T2/T11 |
| 跨 Property 同 event+key | 不得入同一 attribution scope | T2/T11 |
| 定义生效早于 scope_start | 缺口日 unique 保持 partial/unknown | T11 |
| 空串 dedupe key | DB CHECK / 规范为 NULL | T2 |
| currency_mismatch | 页面 partial；不得进主榜 | T13 |
| 已签发 proof 保留期不足 | 失效，不缩短起点 | T11 |
| 重复同步无冲突 | 不翻倍；不改 winner | T9–T11 |
| DNS 变化 | Transport 层阻止 | T12 |

---

## 计划自检

| 要点 | Task |
| --- | --- |
| 数据字典硬性门禁（P0 阻断） | T2 |
| Binding：UUID PK + (site, version) UK；Config 双字段复合 FK；Daily UK 含 binding_id | T2/T11 |
| Raw 生成列 + CHECK + 部分唯一索引 | T2/T11 |
| 来源↔Coverage 同 sync_batch 事务 | T9/T10/T11 |
| GA4 Outbox（定义级）≠ Value Recompute（LPV 级） | T11/T13 |
| Value Recompute：全输入入队；manifest CAS 才 fresh | T13 |
| scope proof 只证实际范围；缺口日 partial；禁静默缩短 | T2/T11 |
| Attribution↔Raw 复合一致 + RESTRICT | T2 |
| 页面映射：必要 failed→failed；币种→partial | T13 |
| 双能力维矩阵 | T11/T13 |
| 历史版本 RESTRICT + 算法 registry | T2/T6/T7/T13 |
| T12 开发←T1 / 集成←T9 | 依赖图 |
| M3 必测 | 矩阵 |

---

## 本轮修订（v1.0 冻结前）

1. **P0** Binding 统一：`bindings.id` UUID PK；Config 同时存 id+version 复合 FK；Daily/Raw 用 `ga4_binding_id`；Daily UK 含 binding  
2. **P0** 来源数据与 Coverage 同 `sync_batch_id` 事务；提交后才触发重算（T9/T10/T11）  
3. **P0** `value_recompute_queue`：全输入变更入队；GA4 Outbox done ≠ LPV head fresh  
4. **P0** Scope：proof 只证实际范围；生效日至 scope_start 前缺口日保持 partial/unknown  
5. **P1** 页面状态最终映射：必要 failed→**failed**；缺凭证→partial/unknown；币种不一致→partial  
6. **P1** Outbox 与 Value Recompute 完成条件分界写死  

**不新增里程碑；仍为 17 Tasks**（Value Recompute 落在 T13/`tasks_value`，不另开 Task）。

---

## 冻结前检查清单（最终验收）

> 全部勾选后才可声明 **v1.0 冻结**。当前：**0/12 已确认**（人工勾选）。

| # | 项 | 优先级 |
| --- | --- | --- |
| [ ] | Binding：UUID PK + version UK；Config 双字段复合 FK；Raw/Daily 引用一致；Daily UK 含 binding | P0 |
| [ ] | 来源写入与 Coverage generation 同事务；`sync_batch_id`；提交后才触发重算 | P0 |
| [ ] | Value Recompute Queue 覆盖全部使 head stale 的输入；manifest CAS 才 fresh | P0 |
| [ ] | GA4 Outbox done ≠ LPV head fresh；二者完成条件分界明确 | P0 |
| [ ] | Scope proof 只证实际范围；缺口日 partial/unknown；禁静默缩短；coverage history | P0 |
| [ ] | `site_value_head` 复合键 + definition vector + input_manifest；Attribution↔Raw RESTRICT/CHECK | P0 |
| [ ] | 独立 `DATA_DICTIONARY.md` 全表评审通过（**ORM 前阻断**） | P0 |
| [ ] | 页面状态最终映射（含必要 failed→failed、币种→partial） | P1 |
| [ ] | Outbox pending/leased 合并与后继规则 | P1 |
| [ ] | GA4 Property 元数据与 binding 历史 | P1 |
| [ ] | T12 开发←T1 / 集成←T9 | P1 |
| [ ] | 相关必测列入可靠性矩阵 | P1 |

---

**Plan:** `docs/superpowers/plans/2026-11-30-data-foundation.md`

请确认是否冻结 **v1.0** 并开始 **M1**；选择 Subagent-Driven 或 Inline。
