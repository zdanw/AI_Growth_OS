# Website Intelligence（统一数据层）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans.  
> **禁止**单 Agent 跑完 T1–T17；按四里程碑验收。  
> **禁止**自行重定义公共字段（以设计冻结包为准）。  
> **流程硬门禁：** **M0 设计冻结包**全部评审合并后，才允许声明 v1.0 冻结并开始 **任何实现**（含 T1 脚手架）。本计划内表摘要 ≠ 字典完成。

**Goal:** 交付第一期 Website Intelligence：GSC/GA4/爬虫/业务配置 → 可信 Landing Page Value 主榜 + 五页工作台。

**Architecture:** FastAPI + ARQ + PostgreSQL + Redis + React。DB 部分唯一索引保障 sync 锁。GA4 来源层 / 转化层 / 明细 / **定义日评估** / **全局 dedupe 归属** 分表。Coverage 仅来源 dataset。

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, ARQ, httpx, PostgreSQL 16, Redis 7, React 18 + Vite + TS, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-11-30-data-foundation-design.md`  
**Design Freeze Package:** `docs/superpowers/design-freeze/` → 实现期只读权威副本同步至 `apps/api/docs/`、`docs/ops/`、`docs/qa/`。

## 实现进度

> 回填：2026-12-02；续更：同日 11:10（含 bebcare 联调 WIP）。

| 里程碑 | 状态 | 说明 |
| --- | --- | --- |
| **M0** 设计冻结包 | **完成** | `docs/superpowers/design-freeze/` 八份文档齐；实现副本已同步 |
| **M1** T1–T8 | **完成** | 脚手架 → ORM → Auth → Sites → URL Identity/Relations → Config → OAuth |
| **M2** T9–T12 | **完成** | Coverage/Sync 锁 → GSC → GA4（能力/Outbox/scope）→ SafeHttp |
| **M3** T13–T15 | **完成** | LPV / Value Recompute → Values API → Disconnect/Revoke/删站审计 |
| **M4** T16–T17 | **完成** | 五页 React 工作台 + 验收夹具 / 手工清单 / 延期单模板 |

**主干锚点提交（计划约定 message）：**

| Task | Commit |
| --- | --- |
| T1 | `3167dbb` scaffold |
| T2 | `d4b05ac` ORM from frozen dictionary |
| T3 | `bed1e9d` admin JWT auth |
| T4 | `60fbeae` multi-site CRUD |
| T5 | `3a2657a` URL normalization and identity |
| T6 | `3f10175` URL relation conflicts and versioned graphs |
| T7 | `6f5786c` immutable site config snapshots |
| T8 | `cad6aa8` hardened Google OAuth |
| T9 | `6016461` dataset coverage and sync locks |
| T10 | `19a03a8` GSC sync |
| T11 | `72c6fd7` GA4 sync |
| T12 | `d99c3f8` SafeHttpClient |
| T13 | `5a246c7` page value engine |
| T14 | `4871a12` values APIs |
| T15 | `a2efa7c` disconnect / revoke / delete |
| T16 | `5fa34a9` React console |
| T17 | `80e3655` acceptance fixtures + deferral template |

**第一阶段后续增强（计划外但同属一期交付，已合入）：**

| 项 | Commit / 说明 |
| --- | --- |
| Google Binding 资源选择 | `1aa3e94`（计划 `2026-12-01-google-binding-resources.md`） |
| 中英双语 i18n | `714436b` / `677b390`（计划 `2026-12-01-i18n-bilingual.md`） |
| 商用数据台 UI | `6a0fede`（计划 `2026-12-01-commercial-ui-redesign.md`） |
| 爬虫 / 定时同步 / 硬化 / CI / 观测 | `30a2f55`（已合入 HEAD；后端约 207 测、前端约 21 测通过） |

### 联调收尾（bebcare 真站）

真实站点联调暴露「同步成功但 Dashboard 空」等流程缺口；以下已合入（`feat: materialize event_count conversions and seed identity rules`）：

| 项 | 状态 | 内容 |
| --- | --- | --- |
| Identity 自动种子 | **已合入** | 建站与首次保存业务资料时 `ensure_default_identity_rules` |
| Domain 主机名规范化 | **已合入** | `normalize_hostname`；拒绝 `https://…` 写入 domain / allowed_hosts |
| `event_count` → `conversion_daily` | **已合入** | GA4 同步后物化聚合转化；`test_event_count_conversion.py` |
| Coverage `schema_restriction` | **已合入** | 不再把仅 unique 受限当成整批 coverage 失败 |
| preferred_host 容错 | **已合入** | LPV 解析 path 时 `_host_only` |
| README Worker / 业务流 | **已合入** | 本地 `arq` 与「绑定 → 业务资料 → 同步 → LPV」说明 |
| bebcare 修复脚本 | **已合入（运维工具）** | `apps/api/scripts/repair_bebcare_pipeline.py` |

**联调实况（bebcare，2026-12-02）：** OAuth + GSC/GA4 同步已跑通。空榜根因：时区不一致、unique/`schema_restriction`、以及 **`event_count` 未写入 `ga4_conversion_daily`**（已修复）。

**复验（同日，commit `20ceb1a` 后）：**

1. `python scripts/repair_bebcare_pipeline.py` → 时区对齐 + 物化 + 重算 → 曾得 29 可排名行  
2. API 触发 GA4 sync **complete**（约 54s）→ 窗口含缺 GSC 的 11-03 → 整窗暂不可排名  
3. API 触发 GSC sync **complete** 补齐 11-03 → Value Recompute → **Dashboard `rankable_page_count=30`，合计 `555 USD`；`page-values` 30 行 known**（首页 240 USD 等）

清单见 `docs/qa/manual-google-checklist.md`（主榜相关已勾；Disconnect/Revoke/Crawl 等仍开放）。

**真机第二轮（同日下午）：**

| 项 | 结果 |
| --- | --- |
| 多站隔离 | 临时站 0 行 vs bebcare 30 行；删临时站后 bebcare 不变 |
| 重复同步锁 | 第二次 GA4 **409**；第一次 **complete** |
| currency_mismatch | EUR 定义 PUT **422**；真实页翻 EUR 后 **partial/掉榜**，恢复后回榜 |
| DST | 回拨/跳变均映射同一日历日；跨 DST 28 日窗完整 |
| 入队失败 503 | 停 Redis 后 **503** 且任务 **failed**（非 pending）；已恢复 Redis/Worker |
| Revoke/Disconnect | `revoke_status=succeeded`；本地 token 清空；同步 **failed（无 refresh token）**；历史榜仍可查 |
| Crawl | 链路至终态 **failed**，但本机 fake-IP DNS（`198.18.*`）被 SafeHttp `ssrf_blocked`，成功抓取待换网络 |

**当前状态：** Google 清单 **A–E 全勾**；bebcare 已 Revoke，**需重新 OAuth** 才能再同步（历史 29 页 / 538 USD 仍可查）。

**仍开放：**

- Crawl 成功抓取（非 fake-IP 网络下重跑；禁止放宽 SSRF）。
- bebcare 重新 OAuth（人工浏览器操作）。
- 二期：AI Chat / Agent / SEO 诊断建议（不在第一阶段范围；计划见 `2026-12-04-phase2-ai-growth-engine.md`）。

## M0 — 设计冻结包（实现前强制）

| 文档 | 路径（冻结权威） | 实现阶段职责 |
| --- | --- | --- |
| `DATA_DICTIONARY.md` | `docs/superpowers/design-freeze/DATA_DICTIONARY.md` | **T2** 按字典实现 ORM + Migration（**禁止**在 T2 首次编写字典） |
| `openapi-frozen.md` | `docs/superpowers/design-freeze/openapi-frozen.md` | **T14** 按契约实现/验收 API（冻结前已齐；T14 不发明字段） |
| `GA4_CAPABILITIES.md` | `docs/superpowers/design-freeze/GA4_CAPABILITIES.md` | **T11** 按矩阵实现探测与评估 |
| `reliability-test-matrix.md` | `docs/superpowers/design-freeze/reliability-test-matrix.md` | 各 Task 实现并跑通对应测项 |
| `backup-retention.md` | `docs/superpowers/design-freeze/backup-retention.md` | 按策略配置运维/Compose |
| `egress-firewall.md` | `docs/superpowers/design-freeze/egress-firewall.md` | 按策略配置部署与 SafeHttp 第二道防线 |
| `QUEUE_CONTRACTS.md` | `docs/superpowers/design-freeze/QUEUE_CONTRACTS.md` | Outbox + Value Recompute 并发/依赖/重试 |
| `LPV_STATUS_RULES.md` | `docs/superpowers/design-freeze/LPV_STATUS_RULES.md` | 日/窗口状态、rankable、适用性 |

**冻结声明条件：** 上表文档全部存在、无「…/同理/待定」缺口、人工评审勾选通过。  
**未完成 M0 = 不得开始 T1。**  
**进度回填：** M0 已满足；T1–T17 已实现（见上方「实现进度」）。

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
- **M0 设计冻结包 = 实现前 P0 阻断**；T2 = 按已冻结字典实现 ORM（不再编写字典）。
- 失效入队原子性：输入变更事务内写 head stale + `value_recompute_queue`（或同事务 transactional outbox）；禁「已 stale 无任务」。
- Manifest 读取：一致性快照 / 版本锁；禁拼出从未同时存在的输入组合。
- 四里程碑 + **M0**；M3 必测含：跨 LP、历史钉住、归属失效、缺口日 partial、coverage 原子批、Outbox↔Value 依赖、manifest CAS。

## 里程碑

| M | Tasks | 验收 | 进度 |
| --- | --- | --- | --- |
| **M0** | 设计冻结包 | 字典/OpenAPI/能力/矩阵/运维/队列契约/LPV 规则评审通过；**才可 v1.0 冻结** | **完成** |
| M1 | T1–T8 | 登录、建站、业务+快照、OAuth（**T2=ORM from 冻结字典**） | **完成** |
| M2 | T9–T12 | 同步不翻倍、coverage 原子批、SafeHttp、GA4 按已冻结能力矩阵 | **完成** |
| M3 | T13–T15 | LPV；Value Recompute；跨 LP；历史钉住；Disconnect/删站 | **完成** |
| M4 | T16–T17 | 五页；夹具；真实 Google 或延期单 | **完成**（真站部分联调；清单/签字与 WIP 复验仍开放） |

**并行（M0 通过后）：**  
T1→T2 串行。T2 后仅 T3。`normalize_url` 纯函数单测可与 T3 并行；完整 T5（含 DB）←T4。T4←T3；T6←T5；T7←T4；T8←T4；T9←T2；T10←T9；**T12 可自 T1 开发 SafeHttp，集成验收与爬虫调用须在 T9 之后**；T11←T9+T7（对照冻结 `GA4_CAPABILITIES.md`）；T13←T5–T11；T14←T13（对照冻结 OpenAPI）；T15∥T14；T16←T14 合入；T17 最后。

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
docs/superpowers/design-freeze/*          # M0 权威；实现前必须齐
apps/api/docs/{DATA_DICTIONARY,GA4_CAPABILITIES,openapi-frozen}.md  # 自冻结包同步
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

**依赖：** **M0 已冻结**  
**接口：** `GET /health` → `{status}`；`Settings` 在 `APP_ENV=production` 拒绝 `CREDENTIAL_ENCRYPT_KEY="0"*64`

- [x] 写失败测试 → 实现（postgres/redis healthcheck；api/worker depends_on healthy；默认不抢跑 migrate；`VITE_API_BASE_URL=http://localhost:8000`）→ 绿  
- [x] Commit: `chore: scaffold stack with healthchecks and migrate entrypoint`  
- [x] 验收：compose up 后 health 200；生产占位密钥启动失败

---

### Task 2: 按已冻结数据字典实现 ORM + Migration

**目标：** 严格按 `design-freeze/DATA_DICTIONARY.md`（已同步至 `apps/api/docs/`）实现 SQLAlchemy 模型与 Alembic migration；约束/索引/FK/ON DELETE/生成列与字典一字不差。  
**不做：** 编写或「补充发明」字典字段；同步业务逻辑。

**闸门：** 字典已在 **M0** 评审通过；ORM PR 若偏离字典 → 拒绝。字典缺口 → **回 M0**，禁止在实现 Task 内补设计。

**下列「分层 / 表摘要」仅便于阅读；权威字段级定义以冻结字典为准。**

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
| reason_codes | text[] | 合并后的原因集合 |
| trigger_refs | jsonb | 数组：outbox_id / sync_batch_id / config_version / … |
| blocking_ga4_outbox_ids | uuid[] | 必须先 done/superseded 的 GA4 Outbox（可空） |
| merge_key | text | 规范化 `(site_id, channel, window_days)` |
| payload_version | int | pending 合并时递增 |
| lease_token | text null | 领取时生成；完成须带回 |
| status | pending\|leased\|processing\|done\|failed\|dead\|superseded | |
| lease_owner / lease_until | | default 租约 **60s**；可续约 |
| attempt_count | int | |
| max_attempts | int | **默认 8** |
| next_attempt_at | timestamptz | 退避后可领时间 |
| last_error | text null | |
| successor_queue_id | uuid null | |
| created_at / updated_at / completed_at | | |

##### Value Recompute 可靠性契约（P0 — 详见 `QUEUE_CONTRACTS.md`）

| 项 | 规则 |
| --- | --- |
| **合并键** | 逻辑范围 = `(site_id, channel, window_days)`；协调锁同此三元组 |
| **pending 合并** | 合并 `reason_codes`、`trigger_refs`、`blocking_ga4_outbox_ids`（并集）；`payload_version++`；不新建第二条 pending |
| **leased/processing** | **禁止**改已领载荷；新输入 → 后继 pending（同 merge_key）；旧任务仅在后继已入队后可 `superseded` |
| **失败重试** | 指数退避：`min(300, 2^attempt)` 秒；`attempt_count >= max_attempts` → `dead`；恢复入口：运维/API `requeue_dead` 或新输入再入队 pending |
| **Worker 崩溃** | `lease_until` 过期且 status∈{leased,processing} → 可被其他 Worker 重新领取（`attempt_count++`，新 lease_token） |
| **完成 CAS** | 须 `lease_token` 匹配 + `payload_version` 未变 + manifest fingerprint CAS；失败不得标 done |
| **重复消费** | 同 id 已 done → no-op；禁止用过期 lease_token 更新 head |

##### GA4 Outbox → Value Recompute 依赖（P0）

1. 归属变更事务：GA4 Outbox upsert **且** Value Recompute 入队，`blocking_ga4_outbox_ids` 含该 outbox（及同窗口未完成相关 outbox）。  
2. Value Worker **领取后**：若任一 `blocking_ga4_outbox_ids` 仍为 pending/leased/processing → **等待**（续租或放回 pending，`next_attempt_at` 短延迟）；**禁止**用旧 `ga4_conversion_daily` 写出并 CAS fresh。  
3. Outbox 变 done/superseded → 唤醒/允许 Value 任务推进（轮询或 notify）。  
4. Outbox `dead`/`failed` 超过策略 → Value 任务不得假装成功；页面保持 stale/partial，记录 blocker。  
5. **Outbox done ≠ head fresh**；仅 Value Worker manifest CAS 成功才 fresh。

##### 非 GA4 输入失效入队原子性（P0）

| 触发 | 同事务必须完成 |
| --- | --- |
| GSC/GA4/crawl sync_batch 提交 | 来源+coverage 提交 **或** 其后紧随的同一应用事务：相关 head stale + Value Recompute 入队；推荐 **事务内写 queue**，提交后 worker 只轮询 DB（禁只发易丢的 Redis 消息） |
| Config / identity / relation 新版本提交 | 同事务：head stale（受影响 channel×window）+ Value Recompute |
| calculation_version 变更 | 同事务：站点所有 LPV head stale + 全窗口 Value Recompute |
| 站点删除 | 同事务：取消/supersede 该 site 队列任务 → audit → 级联删；执行中 Worker 见 site 不存在 → no-op 且不写 head |

**禁止**「输入已提交、head 已 stale、queue 未入队」的永久卡死；若用 transactional outbox 表，flush 必须有至少一次投递保证。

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

##### Input Manifest 一致性读取（P0 — T13）

1. Worker 组装 `manifest_at_start` / `manifest_now` 必须来自 **同一数据库一致性视图**：`REPEATABLE READ` 或更高，或对相关行（coverage 指针、attribution_revision、config/identity/relation 版本行、head）在同一事务内 `FOR SHARE`/`FOR UPDATE` 锁定后再读。  
2. **禁止**跨多次非事务查询拼接「从未同时存在」的 coverage generation × revision × config 组合。  
3. 来源数据行、coverage generation、definition revision 必须属于同一可验证输入版本（manifest 内记录的 generations/revisions 互相指称）。  
4. 最终 CAS：`lease_token` + `payload_version` + `expected_input_fingerprint` + `expected_definition_revisions` 全部匹配。  
5. 新输入已使 head 进入更新 stale / 更高 fingerprint 后，旧 Worker **无权** clear。

**失效义务：** 见上表；必须 stale **且** 入队。

非 head 渠道/窗口：按需或历史 snapshot，不覆盖其他 head。  
**不可变** snapshots 永不改 stale。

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
2. **同一 DB 事务**内完成：来源数据写入/upsert/删除 + Coverage History insert + Coverage 当前指针更新（`coverage_generation++`、fingerprint、quality、`current_history_id`）。  
3. **并发：** 对 `(site_id, source, dataset, date)` coverage 行 `FOR UPDATE` 后再递增 generation；禁两批次交错写同一日。  
4. **`content_fingerprint`：** 覆盖本批实际提交结果，含 upsert、删除、分页与查询分片完成集合的规范化摘要；部分分片失败 → status=`partial`（或 failed），**禁止**误写 complete。  
5. History.insert 与当前指针 `current_history_id` 同事务一致。  
6. 事务失败 → 数据与 Coverage **均不得**部分可见。  
7. **提交后下游：** 同事务写入 Value Recompute（推荐）或 transactional outbox；**提交成功 ≠ 下游已入队**除非入队在同一事务。禁只依赖易丢的进程内回调。  
8. 禁止 Worker 读到「新 generation」却读到旧/残缺来源行。

**complete 含义：** 该日通过完整性检查（非截断、非 delayed、非「仅有行存在」、全部分片成功）；禁止「有记录即 complete」。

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

「适用」= **对该历史日**所钉住的 `config_version` 快照中启用、且日期落在该快照内定义生效区间、且与 channel 相关。定义变更后：**历史日按该日计算时钉住的 config** 判断适用，禁止用「当前 config」回写历史适用性。  
「必要」：由 **该 config 快照**明确标记（默认：所有适用定义均为必要）；**禁止** Worker 临时判定。

**币种（T13）：** 汇总仅同一 `value_currency`；`source_currency` ≠ 定义 `value_currency` → `currency_mismatch`，不得作 known contribution；诊断小计可展示，禁入主榜。

##### LPV 窗口状态汇总（P1 冻结 — 28/90 天）

窗口 `[end_date - window_days + 1, end_date]` 内，对每个适用日先算「页面日状态」，再汇总：

| 窗口内日状态集合 | 窗口 `landing_page_realized_value_status` |
| --- | --- |
| 全部 known（含 known+0） | **known**（金额 = 各日 known 之和） |
| 存在任一 **failed**（必要定义失败映射到日） | **failed** |
| 无 failed，但存在 partial | **partial**（诊断可展示已知日小计；**不得**进默认主榜） |
| 无 failed/partial，但存在 unknown / 缺日评估 | **unknown** 或 **partial**（冻结：**缺评估凭证的日 → 窗口至少 partial**；完全无法判定窗口边界时 → unknown） |
| 定义仅在窗口中间段生效 | 未生效日 **不**计入缺失；仅对生效日应用上表 |
| head `is_stale` | API 拒绝将该窗口当默认完整主榜（即使行上曾有 known） |

##### Rankable（P1 冻结）

日级：`is_rankable_day := gsc_page coverage complete ∧ ga4_landing_event coverage complete`（按当日 binding）。  
特例：
- **未绑定 GA4 / 无 Property：** `ga4_landing_event` 不得 complete → 日不可 rankable。  
- **已绑定但无启用 ConversionDefinition：** 来源日仍可 rankable（流量日）；**LPV known 主榜**要求有适用定义且窗口状态 known；无适用定义 → LPV status=`unknown`（或配置允许的 empty），**不得** known+0 冒充「无转化＝零价值完整」。  
- 默认主榜行：`is_rankable=true` **且** 窗口 LPV status=`known` **且** head 非 stale。

#### Binding / Config 引用矩阵（P0 — 字典必须逐表写死 FK）

| 表 | Binding 约束 |
| --- | --- |
| `site_google_bindings` | PK `id`；UK `(site_id, binding_version)`；UK `(site_id, binding_version, id)` |
| `site_config_versions` | 列 `ga4_binding_id`+`ga4_binding_version`；复合 FK 证明同属一行 |
| `ga4_landing_event_raw` | `ga4_binding_id` NOT NULL；复合 FK `(site_id, config_version, ga4_binding_id)` → config 暴露 UK |
| `ga4_landing_event_daily` | `ga4_binding_id` NOT NULL；UK 含该列；FK → bindings.id |
| `ga4_conversion_daily` | **不存**独立 binding_id；**必须** `FOREIGN KEY (site_id, config_version) REFERENCES site_config_versions(site_id, version)`；binding 仅经不可变 config 推导——字典写明「间接引用，禁止应用层跳过 FK」 |
| `ga4_dedupe_attribution` | FK `(site_id, config_version)` → config；winner raw 复合 scope 一致（raw 已钉 binding） |
| `ga4_attribution_revision` | PK 含 `config_version`；FK → config |
| `ga4_recompute_outbox` | FK `(site_id, config_version)` → config |
| `ga4_definition_date_status` | FK `(site_id, config_version)` → config |
| `ga4_dedupe_scope_proof` | 存 `ga4_binding_id`+`version`；FK → bindings；并 FK config |

**禁止**部分表 DB 约束、部分表仅应用约定。

#### Crawl / URL Identity / 删站 / API（P1 冻结摘要）

- **Crawl：** URL 上限默认 5000/站/任务；遵守 robots.txt（可配置严格模式）；重定向最多 5；SafeHttp 三层；状态 `pending|running|partial|complete|failed`；部分失败 → coverage partial；指纹含成功/失败 URL 集合摘要。  
- **URL Identity：** 规则升级 → 新 `identity_rules_version`；旧 `url_identities` 行保留；新观察映射到新 identity；历史快照钉住旧 version，**禁止**把旧 identity 静默改写成新规则结果。  
- **删站：** 锁 site 行 → supersede 队列与 running sync/crawl → audit → 级联删；与进行中 sync_batch 互斥（batch 持有 site 锁或失败回滚）。  
- **API：** 权威契约见冻结 `openapi-frozen.md`（每 endpoint 请求/响应/错误码/分页/过滤/权限/缓存）；T14 只实现不扩 scope。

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

**T2 完成定义：**  
对照 **M0 已冻结** `DATA_DICTIONARY.md` 实现模型与 migration；跑约束测试。计划摘要仅供导航。**字典未在 M0 完成 = 本 Task 不得开始。**

- [x] 同步冻结字典至 `apps/api/docs/DATA_DICTIONARY.md`  
- [x] ORM + migration 与字典逐字段一致  
- [x] 约束测试：raw CHECK/生成列、attribution、revision、scope、复合 FK（含 conversion→config、raw→config+binding）、版本 RESTRICT、coverage history  
- [x] 禁止 NULLS NOT DISTINCT 压无 key  
- [x] Commit: `feat: ORM and migrations from frozen data dictionary`

---

### Task 3: Auth

**目标：** 管理员登录 JWT。  
**不做：** 多租户。  
**Files:** `security/*`, `routes_auth.py`, `tests/test_auth.py`  
**接口：** `POST /api/v1/auth/login` → `{access_token}`；受保护路由无 token → 401  
**依赖：** T1  
- [x] 测试 login ok / 401 → 实现（启动种子 admin）→ Commit `feat: admin JWT auth`  
- [x] 验收：错误密码失败；正确密码得 token

---

### Task 4: Sites CRUD

**目标：** 多站点；字段 domain/name/timezone/currency/allowed_hosts。  
**不做：** 删站级联业务（在 T15）。  
**Files:** `routes_sites.py`, `schemas/site.py`, `tests/test_sites.py`  
**依赖：** T3  
**接口：** CRUD `/api/v1/sites`  
- [x] 创建列表测试；不存在 site → 404  
- [x] Commit `feat: multi-site CRUD`

---

### Task 5: URL Identity

**目标：** normalize + upsert；保留 raw；创建/推进 `identity_rule_versions`。  
**不做：** 冲突检测（T6）；关系图版本在 T6 提交修复时写入。  
**Files:** `url_identity.py`, `tests/test_url_identity.py`  
**依赖：** **T2 + T4**（完整 T5 含 DB；`normalize_url` 纯函数单测可与 T3 并行准备，但不得提前标 T5 完成）  
**接口：** `normalize_url(rules, algorithm_version)`, `upsert_identity`  
- [x] utm/host 测试；旧 algorithm_version 不被新代码 silent 替换  
- [x] Commit `feat: URL normalization and identity`

---

### Task 6: URL 关系冲突 + 关系图版本

**目标：** relations + `detect_conflicts` + `recompute_conflicts`；每次提交的关系变更写入不可变 `url_relation_versions`。  
**不做：** 复杂 UI 审计（可只 API）。  
**Files:** `url_relations.py`, `tests/test_url_relations.py`  
**依赖：** 完整 T5  
- [x] mismatch/环测试；历史 version 重读与当前图可分离  
- [x] Commit `feat: URL relation conflicts and versioned graphs`

---

### Task 7: 业务配置 + 快照事务

**目标：** 保存业务/转化/MoneyPages；**同事务**写主数据+新 `SiteConfigVersion`（version 唯一、snapshot 完整）；禁止改旧快照。  
**并发：** `SELECT … FOR UPDATE` site 行或 `INSERT version` 遇 UK 重试。  
**依赖：** T4,T2  
**测试：** 并发双保存得 version 1 与 2；旧 snapshot fixed=100 不变；重算指定 version  
- [x] Commit `feat: immutable site config snapshots with transactional versioning`

---

### Task 8: OAuth

**目标：** GETDEL state；固定 redirect；user+site 绑定；无 refresh 不覆盖；单事务 callback。  
**不做：** 多 Google 账号。  
**依赖：** T4  
**测试：** 重放 400 且 binding 仍为 1  
- [x] Commit `feat: hardened Google OAuth with atomic one-time state`

---

### Task 9: Sync 锁 + Coverage + rankable 日

**目标：** DB 锁；幂等 upsert；`rankable_day_statuses`；定义评估缺行≠0（与 T11 协作）。  
**接口：** `is_rankable_day := gsc_page complete ∧ ga4_landing_event complete`  
**共同约束（P0）：** 来源写入 + coverage history + 当前指针 **同 `sync_batch_id` 事务**；提交后才触发 Value Recompute；head stale 必须有队列入口。  
**依赖：** T2  
- [x] 测 page complete query partial；缺 conversion/definition_status ≠ zero；`test_sync_batch_atomic_data_and_coverage`  
- [x] Commit `feat: dataset coverage and sync locks`

---

### Task 10: GSC 同步

**目标：** 三分页；per-dataset coverage；不填洞；退避。  
**共同约束：** 同 T9 原子批；成功提交后入队 Value Recompute（非仅标 stale）。  
**依赖：** T9  
- [x] Commit `feat: GSC sync with per-dataset coverage`

---

### Task 11: GA4 + 能力硬门槛 + 全局归属 + 定义日状态

**目标：** 来源日表（UK 含 `ga4_binding_id`）；按 snapshot 评估每定义；写 `ga4_definition_date_status`；unique 经 `ga4_dedupe_attribution` 原子归属。  
**共同约束：** 同 T9 原子批；GA4 Outbox ≠ LPV fresh；Outbox 完成后入 Value Recompute（含 blocking ids）。  
**依赖：** T7,T9 + **M0 已冻结** `GA4_CAPABILITIES.md`（本 Task **只实现**，不改门槛）。

能力五项、质量元数据门槛、双能力维矩阵：以冻结包为准（计划内矩阵为导航摘要）。

聚合≠明细入口；失败 → partial。同步写 definition_date_status、scope proof/head、revision、**GA4 Outbox**；同事务/可靠 outbox 入 Value Recompute。  
同步前验证 Property ID / timezone / currency；Raw/Daily 钉住 `ga4_binding_id`。  
Property/timezone/currency 变更 → **新 binding 行（新 UUID）+ 新 SiteConfigVersion（id+version）**；禁跨 Property 覆盖 Daily 或入同一 attribution scope。

- [x] 测：跨 LP；能力/质量门槛；缺 definition_date_status≠0；两定义  
- [x] 测：归属失效 Outbox；跨日重算；scope 不全；`test_dates_before_scope_start_remain_partial`；`test_source_coverage_change_invalidates_dedupe_scope_coverage`；`test_binding_change_invalidates_scope_proof`；`test_sync_batch_atomic_data_and_coverage`；`test_ga4_outbox_done_does_not_clear_lpv_head`；`test_old_recompute_worker_cannot_clear_newer_stale_head`；leased 合并竞态；max epoch 不掩盖；event_count 在 unique unsupported 时仍可 complete；unique+unique-unsupported≠known0；时区不一致不得 complete；Property 变更新 binding id  
- [x] Commit `feat: GA4 sync with capability, revision outbox, scope coverage`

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

- [x] Commit `feat: SafeHttpClient with three-layer pin verification`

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
- [x] Commit `feat: page value engine with revision-aware freshness`

---

### Task 14: Values API（按已冻结 OpenAPI）

**目标：** 按 M0 `openapi-frozen.md` 实现 dashboard / page-values / data-health；schema_version；`is_rankable` 服务端计算。  
**不做：** 在实现中新增未冻结字段或改错误码语义。  
**依赖：** T13 + M0 OpenAPI  
- [x] 契约测试对照冻结 OpenAPI → Commit `feat: values APIs per frozen OpenAPI`

---

### Task 15: Disconnect / Revoke / 删站 / 审计

**目标：**  
- Disconnect：删本地 token；可选 Revoke（失败不恢复 token）  
- 删站：先写 `audit_events`（site_id_historical，无 FK cascade）→ 取消 running jobs → 级联删业务  
- Worker 见站点已删 → no-op  
**不做：** 软删回收站。  
**Files:** routes_google/sites, audit helpers, tests  
**依赖：** T8,T2  
- [x] 测 revoke 失败仍无 token；删站后 audit 在  
- [x] Commit `feat: disconnect revoke delete with durable audit`

---

### Task 16: React 五页

**目标：** 五页+Login+Sites；siteId 缓存隔离；展示 realized_status / partial 分区 / 按定义拆分；无 AI。  
**依赖：** T14 契约（可提前按冻结 OpenAPI 开发）  
- [x] ranking + siteId 测试 → Commit `feat: Website Intelligence React console`

---

### Task 17: 验收

**目标：** 自动化夹具 + 手工清单或正式延期单（签字人/原因/未完成/责任人/日期）。  
**依赖：** M1–M4 代码  
- [x] Commit `test: P0 acceptance fixtures and deferral template`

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
| Value 先于 Outbox 完成 | 须等待 blocking outbox；禁用旧 conversion CAS fresh | T13 |
| Manifest 跨非事务拼接 | 禁止；须一致性快照 | T13 |
| 输入更新但 queue 未入队 | 禁止；同事务 stale+enqueue | T9–T13 |
| 窗口 27 known + 1 partial | 窗口 partial；不进主榜 | T13 |
| 窗口含必要 failed 日 | 窗口 failed | T13 |
| 无启用定义 | LPV ≠ known+0 冒充完整 | T13 |
| config/identity/relation/coverage 变更 | stale + Value Recompute；manifest CAS | T13 |
| 同步批数据与 coverage | 同事务；失败无部分提交；入队同事务 | T9–T11 |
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
| **M0 设计冻结包**（字典/OpenAPI/能力/矩阵/运维/队列/LPV 规则） | 实现前 |
| T2 = 按冻结字典 ORM（不写字典） | T2 |
| Binding FK 矩阵全表写死 | M0 字典 |
| Value Recompute 契约 + Outbox 依赖等待 | M0/T13 |
| Manifest 一致性快照读取 | T13 |
| 失效入队同事务 | T9–T13 |
| Coverage 并发锁 + fingerprint + partial | T9–T11 |
| 窗口状态 / rankable / 适用性 | M0 LPV 规则 / T13 |
| T12 开发←T1 / 集成←T9 | 依赖图 |
| M3 必测 | 矩阵 |

---

## 本轮修订（v1.0 冻结前）

1. **流程：** 引入 **M0 设计冻结包**；字典/OpenAPI/能力等 **实现前**完成；**T2 改为按字典实现 ORM**  
2. **P0** Value Recompute 完整契约（合并键、后继、租约、重试、dead、Outbox 依赖等待）  
3. **P0** Manifest 一致性读取（RR / 行锁）；CAS 含 lease+payload+fingerprint  
4. **P0** 非 GA4 失效入队同事务；删站与队列串行  
5. **P0** Binding 引用矩阵；`conversion_daily` 经 config FK 间接 binding  
6. **P0** Coverage 并发锁、fingerprint 范围、partial、入队同事务  
7. **P1** 窗口状态、rankable 特例、历史适用性钉住 config、crawl/identity/API 摘要  

**仍为 17 实现 Tasks + M0 门禁。**

---

## 冻结前检查清单（最终验收）

> **先完成 M0 文档包，再声明 v1.0。** 当前：**14/14 已确认**（实现已落地；对照冻结包与提交记录回填）。

| # | 项 | 优先级 |
| --- | --- | --- |
| [x] | **M0** `DATA_DICTIONARY.md` 全表字段/UK/索引/FK/ON DELETE（含 users/sites/…）无摘要缺口 | P0 |
| [x] | **M0** `openapi-frozen.md` / `GA4_CAPABILITIES.md` / `reliability-test-matrix.md` / ops 两份 | P0 |
| [x] | **M0** `QUEUE_CONTRACTS.md` + `LPV_STATUS_RULES.md` | P0 |
| [x] | Value Recompute：合并/后继/租约/重试/dead；Outbox 依赖等待；完成 CAS | P0 |
| [x] | Manifest 一致性快照读取 + 旧 Worker 不得 clear 新 stale | P0 |
| [x] | 输入变更同事务 stale+enqueue；Coverage 批与下游入队不丢 | P0 |
| [x] | Binding FK 矩阵覆盖 Raw/Daily/Conversion/Attribution/Outbox/Status/Proof | P0 |
| [x] | Scope 缺口日 / proof 边界；head+input_manifest；Raw CHECK | P0 |
| [x] | T2 定义为「按冻结字典实现」，非「编写字典」 | P0 |
| [x] | 窗口状态 + rankable 特例 + 历史适用性 | P1 |
| [x] | 两类队列状态机分界 | P1 |
| [x] | Crawl / URL Identity 迁移 / 删站串行 | P1 |
| [x] | T12 开发←T1 / 集成←T9 | P1 |
| [x] | 矩阵含 Outbox↔Value 竞态与窗口汇总测项 | P1 |

---

**Plan:** `docs/superpowers/plans/2026-11-30-data-foundation.md`

**状态（2026-12-02）：** M0–M4 / T1–T17 已合入；bebcare Dashboard 主榜已复验；手工 Google 清单 **A–E 全勾**。开放：Crawl 成功抓取（网络）、bebcare 重新 OAuth。  
**正式延期/签字：** 若仍缺签字归档，使用 `docs/qa/manual-deferral-template.md`（禁止伪造签字）。
