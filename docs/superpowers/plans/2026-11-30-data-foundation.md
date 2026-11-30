# Website Intelligence（统一数据层）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans.  
> **禁止**单 Agent 跑完 T1–T17；按四里程碑验收。  
> **禁止**自行重定义公共字段。  
> **T2 未完成完整字段级 `DATA_DICTIONARY.md` 前，禁止开始 ORM 编码。**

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
- 全局去重以 `ga4_dedupe_attribution` **UNIQUE + 事务内原子插入** 为保证；raw 表唯一索引 **不能**单独保证不双计。
- `session_landing` 归属仅当能力探测证明可取得事件标识与会话入口；否则 unresolved → partial。
- `SiteConfigVersion`：完整不可变 `snapshot_json` + `snapshot_hash`；并发用 DB 序列/唯一约束递增；快照禁止 UPDATE。
- 重算必须钉住 `config_version` **与** 快照内 `identity_rules_version`（URL 归属按该版本解释，禁止用「当前关系」重放历史）。
- SafeHttpClient 唯一出站；钉住 IP；三层验收（DNS/Transport/TLS）。
- OAuth GETDEL；审计无 Site cascade；生产禁占位密钥。
- 四里程碑；可靠性矩阵必测；跨 LP unique + 历史配置重算 = **M3 必测**。

## 里程碑

| M | Tasks | 验收 |
| --- | --- | --- |
| M1 | T1–T8 | 登录、建站、业务+快照、OAuth |
| M2 | T9–T12 | 同步不翻倍、coverage、SafeHttp、GA4 能力门控 |
| M3 | T13–T15 | LPV 可解释；跨 LP unique；历史 config+identity 重算；Disconnect/删站 |
| M4 | T16–T17 | 五页工作流；夹具；真实 Google 或正式延期单 |

**并行（显式）：** T1→T2 串行；T2 字典完成后 T3∥T5 可有限并行；T4 在 T3 后；T6 在 T5 后；T7 在 T4 后；T8 在 T4 后；T9 在 T2 后；T10∥T12 在 T9 后；T11 在 T9+T7+字典后；T13 在 T5–T11 后单独集成；T14 在 T13 后；T15 在 T8+T2 后可与 T14 并行；T16 可基于 T14 冻结 OpenAPI 提前，合入在 T14 后；T17 最后。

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
| `ga4_dedupe_attribution` | **全局唯一计数权** |
| `ga4_definition_date_status` | **定义×日×config 评估完成凭证** |
| `source_date_coverage` | 来源 dataset 覆盖 |
| `site_config_versions` | 不可变配置快照 |
| `url_identities`, `url_relations`, … | URL |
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
| counts_toward_known | bool | no | default false；全局至多一 winner true |
| observed_at | timestamptz | no | |
| created_at | timestamptz | no | |
| **UK** | NULLS NOT DISTINCT 索引见下 | | 防重复观察行，**非**全局计数保证 |

```sql
CREATE UNIQUE INDEX uq_ga4_event_raw_obs ON ga4_landing_event_raw (
  site_id, date, raw_path, channel_group, event_name,
  conversion_definition_id, config_version,
  dedupe_key_name, dedupe_key_value
) NULLS NOT DISTINCT;
```

`dedupe_key_value` 规范化：trim；空串视为 NULL。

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
| created_at | timestamptz | no | |
| **UK** | (site_id, conversion_definition_id, config_version, event_name, dedupe_key_name, dedupe_key_value) | | **全局唯一计数权** |

归属在 **单事务** 内：`INSERT … ON CONFLICT DO NOTHING/UPDATE` 或先锁再写；只有拿到 attribution 行的 winner 可对 `ga4_conversion_daily` 计 known。  
`session_landing` **仅当** GA4_CAPABILITIES 五项探测通过；否则 `unresolved`/`conflict` → partial。

#### `ga4_definition_date_status`（定义级评估凭证 — 完整）

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| date | date | no | |
| conversion_definition_id | uuid | no | |
| config_version | int | no | |
| status | text | no | complete\|partial\|failed |
| capability_status | text | no | |
| evaluated_at | timestamptz | no | |
| reason | text | yes | |
| **UK** | (site_id, date, conversion_definition_id, config_version) | | |

**known zero** = 本表 `status=complete` + capability 满足 + 无 known 正贡献（可有 conversion_daily 全 0 或显式零结果）。  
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

#### `site_config_versions`

| 字段 | 类型 | null | 业务 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK CASCADE |
| version | int | no | |
| snapshot_json | jsonb | no | 完整不可变 |
| snapshot_hash | text | no | sha256(canonical json) |
| created_at | timestamptz | no | |
| **UK** | (site_id, version) | | 并发递增靠事务+UK |

快照含：ConversionDefinitions、MoneyPages、BusinessProfile、currency、估算配置、`identity_rules_version`、创建元数据。  
**禁止 UPDATE snapshot_json**（DB 触发器或无 update API）。

#### 其它表（字典中仍须完整展开，此处列约束要点）

- `users`, `sites`, `google_credentials`, `site_google_bindings`（含 ga4_property_currency）  
- `url_identities`, `url_relations`, `url_match_issues`  
- `business_profiles`, `money_pages`（运行时编辑表；权威历史在 snapshot）  
- `sync_jobs` 部分唯一 active(site_id,kind)；`crawl_jobs`, `crawl_pages`  
- `data_versions`, `page_value_snapshots`（含 config_version, snapshot_hash, identity_rules_version, calculation_version）, `page_value_rows`（**无**泛化 value_status）  
- `audit_events`（无 Site FK cascade）

- [ ] 写完整 `DATA_DICTIONARY.md`（每表全字段）并提交评审  
- [ ] 约束测试（NULLS NOT DISTINCT、attribution UK、definition_date_status UK）  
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

**目标：** normalize + upsert；保留 raw。  
**不做：** 冲突检测（T6）。  
**Files:** `url_identity.py`, `tests/test_url_identity.py`  
**依赖：** T2,T4  
**接口：** `normalize_url`, `upsert_identity`  
- [ ] utm/host 测试 → Commit `feat: URL normalization and identity`

---

### Task 6: URL 关系冲突

**目标：** relations + `detect_conflicts` + `recompute_conflicts`。  
**不做：** 人工修复审计 UI（P1）。  
**Files:** `url_relations.py`, `tests/test_url_relations.py`  
**依赖：** T5  
- [ ] mismatch/环测试 → Commit `feat: URL relation conflicts and recompute`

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

#### `GA4_CAPABILITIES.md` 探测契约（全部 true 才 `unique_ready`）

1. 能取得所需事件  
2. 能取得 dedupe key（name+value）  
3. 能确定会话入口（session_landing_path）  
4. 能将事件可靠归属到 date、channel、landing  
5. 次数与金额来自同一事件集合  

任一失败 → `aggregate_only` 或 `unsupported`，**禁止**伪装 unique。  
聚合与明细冲突时：**不以聚合猜测唯一入口**；unique 路径失败 → partial。

BigQuery Export = 后续可选，写入能力文档，一期不实现。

同步带 `config_version`；加载 snapshot；写 definition_date_status。

- [ ] 测：跨 LP 同 key；缺能力；缺 definition_date_status≠0；两定义同行  
- [ ] Commit `feat: GA4 sync with capability gates and atomic dedupe attribution`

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

**重算事务边界：** 读指定 `config_version` 的 snapshot_hash + identity_rules_version；URL 分组按该 identity 版本的关系快照/规则；结果写入新 PageValueSnapshot（config_version, snapshot_hash, identity_rules_version, calculation_version）；禁止 update 旧快照。

**公式：** Σ known 贡献；partial 时金额=小计且 status=partial，不进默认主榜。

**必测：** 跨 LP unique；历史 config+identity 重算；组合 known/partial/currency/unique unsupported；缺 definition_date_status≠0；immutable snapshot  
**依赖：** T5–T11  
- [ ] Commit `feat: page value engine with status field separation`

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
| landing complete, unique unsupported | 不进 known realized | T11/T13 |
| 同事件两定义 | 独立计算 | T11/T13 |
| **同 unique 跨 LP** | 不双计；冲突 partial | T11/T13 **M3** |
| **历史配置+identity 重算** | 指定 version | T7/T13 **M3** |
| 无 definition_date_status | ≠ known zero | T11/T13 |
| 一定义 known 另一 partial | 页面 realized_status=partial，不进主榜 | T13 |
| currency mismatch | 不进 realized | T13 |
| 重复同步 | 不翻倍 | T9–T11 |
| DNS 变化 | 阻止连接 | T12 Transport 层 |
| 聚合无法证明入口 | unique → unresolved/partial | T11 |

---

## 计划自检

| 要点 | Task |
| --- | --- |
| 完整数据字典闸门 | T2 |
| attribution 含 event/date/channel/method | T2/T11 |
| definition_date_status | T2/T11/T13 |
| GA4 五项能力硬门槛 | T11 + GA4_CAPABILITIES.md |
| 无 PageValueRow.value_status | T13/T14 |
| 快照事务/禁更新/identity 钉住 | T7/T13 |
| dedupe_key_name in scope | T2/T11 |
| SafeHttp 三层验收 | T12 |
| 任务无「同前」省略 | 全文展开 |
| M3 必测两项 | 矩阵 |

---

## 本轮修订

1. `ga4_dedupe_attribution` 补齐 winner 事件/日/渠道/method/conflict_reason；原子 UK  
2. 新增 `ga4_definition_date_status`  
3. GA4 能力五项硬门槛  
4. 删除页面 `value_status`；职责拆分  
5. 快照并发/事务/禁更新；重算钉住 identity  
6. dedupe_scope 含 `dedupe_key_name`  
7. T2 全表字段级字典，禁省略  
8. T12 DNS/Transport/TLS 三层验收  
9. T1/T3–T6/T15/T16 展开可执行说明  

---

**Plan:** `docs/superpowers/plans/2026-11-30-data-foundation.md`

请确认是否冻结并开始 **M1**；选择 Subagent-Driven 或 Inline。
