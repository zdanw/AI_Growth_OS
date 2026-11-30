# Website Intelligence（统一数据层）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.  
> **禁止**单 Agent 从 T1 一口气做到 T17。必须按 **四个里程碑** 分段验收。  
> **禁止**自行重定义公共字段；以本计划数据字典与接口契约为准。

**Goal:** 交付 AI Growth OS 第一期 Website Intelligence：多站点接入 GSC/GA4、安全爬虫、业务配置，并产出带版本与完整性标记的 Landing Page Value 主榜与五页工作台。

**Architecture:** FastAPI + ARQ Worker + PostgreSQL + Redis + React。同步锁以 PostgreSQL 部分唯一索引为最终保障。GA4 **来源层**与 **转化定义层**分表。Coverage 按 **source+dataset+date** 记录。

**Tech Stack:** Python 3.12、FastAPI、SQLAlchemy 2 + Alembic、Pydantic v2、ARQ、httpx、PostgreSQL 16、Redis 7、React 18 + Vite + TypeScript、Docker Compose。

**Spec:** `docs/superpowers/specs/2026-11-30-data-foundation-design.md`（第四轮）

## Global Constraints

- Landing Page Value = 会话入口价值；禁止「页面直接收入」。
- 主榜只按 `landing_page_realized_value` 且 `is_rankable=true`。
- **known+0 / unknown / partial** 三者不得混淆；DB default 0 ≠ 业务已知零。
- 缺失行不得靠默认值伪造业务零；只有 API 返回的真实 0 才写入指标列。
- 无全局默认 2% CVR。
- 日期 = `Site.timezone` 的 `YYYY-MM-DD`。
- 币种规则同规格；fixed 必须 = Site.currency。
- GSC page / query / query×page **分存、分 coverage、禁跨粒度加总**。
- Coverage 粒度：`(site_id, source, dataset, date)`。
- Coverage completeness ≠ Capability；`source_date_coverage` 只表达来源是否到齐；定义级状态在 `ga4_conversion_daily`。
- **unique 去重 = 站内全局（同 Site+Definition+ConfigVersion）**；跨 landing 同 key **不得**双计；冲突 → `dedupe_attribution_conflict` → partial，不进 known。
- `SiteConfigVersion` 必须存 **不可变完整配置快照 JSON**；历史重算必须指定 version，禁止默默用「当前配置」覆盖历史语义。
- `landing_page_realized_value` 若伴随 partial：仅为 **已知贡献小计**，须有 `landing_page_realized_value_status`；默认主榜仅 `known`+`is_rankable`。
- OAuth state 用 Redis **原子 GETDEL**（或 Lua），禁止 GET+DEL 两步。
- 爬虫：统一 `SafeHttpClient`；**必须**绑定已验证 IP 连接（禁止「尽量」）；禁自动重定向；禁未受控环境代理绕过。
- 审计不随 Site cascade；备份 30 天 ≠ 审计 180 天。
- 生产禁止占位加密密钥。
- TDD；四里程碑强制；文末 **可靠性测试矩阵** 为必测；其中跨 LP unique 与历史配置重算为 **M3 必测**。

---

## 执行里程碑（强制）

| 里程碑 | Tasks | 集成验收 |
| --- | --- | --- |
| M1 基础平台 | T1–T8 | 登录、建站、业务配置、安全 OAuth |
| M2 数据采集 | T9–T12 | 入库真、不翻倍、缺失可解释、dataset coverage |
| M3 价值引擎 | T13–T15 | 会话入口价值可解释；Disconnect/删站/审计；**必过**：跨 LP unique 去重、历史配置版本重算 |
| M4 产品交付 | T16–T17 | 五页工作流；夹具 + 真实 Google 清单（或正式延期单） |

并行规则同前版（同阶段内有限并行；T13 单独集成；T17 最后）。

## 页面范围

五页工作台 = Dashboard / Pages / Data Sources / Business Profile / Sync Jobs。  
Login、Sites 另计。切换站点时 queryKey 含 `siteId` 并清除旧缓存。

---

## 文件结构（锁定）

```
apps/api/app/...（同前）
apps/api/docs/DATA_DICTIONARY.md
apps/api/docs/GA4_CAPABILITIES.md
apps/api/docs/openapi-frozen.md
apps/api/app/services/safe_http.py          # 唯一出站 HTTP 实现（爬虫强制使用）
apps/web/src/pages/{Login,Sites,Dashboard,Pages,DataSources,BusinessProfile,SyncJobs}.tsx
docker-compose.yml
scripts/migrate.sh
docs/ops/backup-retention.md
docs/ops/egress-firewall.md                # 出站网络第二道防线说明
docs/qa/manual-google-checklist.md
docs/qa/manual-deferral-template.md
docs/qa/reliability-test-matrix.md         # 与文末矩阵同步
```

---

### Task 1: 脚手架、健康检查、迁移、生产密钥

（内容同前一修订：healthcheck、`scripts/migrate.sh`、API/Worker 默认不抢跑 migrate、`APP_ENV=production` 拒绝 `"0"*64` 密钥、`VITE_API_BASE_URL` 指向宿主机。）

- [ ] 测试 health + prod secrets → 实现 → Commit `chore: scaffold stack with healthchecks and migrate entrypoint`

---

### Task 2: 字段级数据字典 + ORM + 迁移

**Files:** `DATA_DICTIONARY.md`, `models/*`, `alembic/*`, `tests/test_models_constraints.py`

**强制：** 先更新字典再写模型。

#### 分层原则（冻结）

| 层 | 表 | 含义 |
| --- | --- | --- |
| GSC 来源 | `gsc_page_daily` / `gsc_query_daily` / `gsc_query_page_daily` | 各维原始同步结果 |
| GA4 来源 | `ga4_landing_event_daily` | **不绑定** ConversionDefinition 的 GA4 事件×落地页聚合 |
| GA4 转化 | `ga4_conversion_daily` | **按 ConversionDefinition** 计算/去重后的日聚合 |
| GA4 明细 | `ga4_landing_event_raw` | unique 去重所需事件级/可去重维明细 |
| 覆盖 | `source_date_coverage` | 按 dataset 记完整度 |

#### `gsc_page_daily`

| 字段 | 类型 | null | 说明 |
| --- | --- | --- | --- |
| id | uuid PK | no | |
| site_id | uuid FK | no | |
| date | date | no | 站点时区日 |
| raw_url | text | no | GSC 原文 |
| url_identity_id | uuid | yes | |
| clicks | int | **no default 业务语义** | 仅当 API 返回该行时写入；**缺失行 = 不存在行，不是 0** |
| impressions | int | 同上 | 同上 |
| position | numeric(8,2) | yes | |
| timezone_at_write | text | no | |
| UNIQUE | (site_id, date, raw_url) | | |

> 实现注意：ORM 可对「已存在行」的列非空；**禁止**为「未返回的 URL」插入 clicks=0 来填洞。

`gsc_query_daily` / `gsc_query_page_daily` 同理（各自 UNIQUE；禁跨表加总）。

#### `ga4_landing_event_daily` — **来源层**（不绑定义）

粒度：site × date × raw_path × channel_group × event_name

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| sessions, event_count, actual_value, source_currency | | GA4 原文聚合 |
| UNIQUE | (site_id, date, raw_path, channel_group, event_name) | |

#### `ga4_conversion_daily` — **转化定义层**

粒度：来源键 + 转化定义

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| conversion_definition_id | uuid | 定义实体 id |
| conversion_definition_version | int | = 写入时所属 **`SiteConfigVersion.version`**（全站配置版本，非孤立「单定义版本号」） |
| event_count | int | 该定义 counting_mode 下的次数 |
| realized_value_component | numeric(18,4) nullable | 该定义对 realized 的贡献（币种一致时） |
| source_currency | char(3) | |
| unique_dedupe_claimed | bool | |
| aggregation_only | bool | |
| value_status | known\|unknown\|partial | |
| capability_status | text | e.g. `unique_ready` \| `aggregate_only` \| `unsupported` |
| UNIQUE | (site_id, date, raw_path, channel_group, event_name, conversion_definition_id, conversion_definition_version) | |

同一 `event_name` 挂多个 ConversionDefinition → **多行**，互不覆盖。

#### `ga4_landing_event_raw`

| 字段 | 说明 |
| --- | --- |
| conversion_definition_id | uuid **必须** |
| conversion_definition_version | int（= SiteConfigVersion.version） |
| dedupe_key_name | text |
| dedupe_key_value | text **NULL 表示缺键** |
| … | path/channel/event/value/currency |

**迁移强制实现（非伪 SQL）：** PostgreSQL 15+

```sql
CREATE UNIQUE INDEX uq_ga4_event_raw_dedupe
ON ga4_landing_event_raw (
  site_id, date, raw_path, channel_group, event_name,
  conversion_definition_id, conversion_definition_version,
  dedupe_key_name, dedupe_key_value
)
NULLS NOT DISTINCT;
```

禁止用 `'\x00'` 哨兵替代 NULL。

#### Unique 去重范围（P0 冻结 — 站内全局）

**dedupe_scope（唯一性判定）** =

```
site_id + conversion_definition_id + conversion_definition_version
+ event_name + dedupe_key_value
```

**第一期策略（采纳）：**
1. 在同一 Site、同一 ConversionDefinition、同一 `SiteConfigVersion.version` 内 **全局去重**（跨 `raw_path` / `channel_group` / 同日多入口）。  
2. 同一 `dedupe_key_value` 若出现在多个 landing page： **只能归属一个** landing page。  
3. 冲突处理：写入/标记 `dedupe_attribution_conflict`（可落在 raw 行或旁路冲突表）；**禁止**向多个 landing 的 `ga4_conversion_daily` 各计一次。  
4. 归属规则（可确定时）：优先 **GA4 会话入口 landing**（与 LPV 归因一致）；若多条记录无法判定唯一入口 → **不定归属**，相关定义贡献 `value_status=partial`，`reasons+=dedupe_attribution_conflict`，**不进入 known realized**。  
5. `ga4_landing_event_raw` 可保留各 path 观察行，但「计入 known」标志至多一处为 true。

> 禁止再写「仅在 path 内去重」与「全站去重」并存的模糊表述。

另增表或字段：`ga4_dedupe_attribution(site_id, conversion_definition_id, conversion_definition_version, event_name, dedupe_key_value, winner_raw_path nullable, status, reasons)` UNIQUE 按 dedupe_scope。

#### `site_config_versions` — 不可变完整快照

| 字段 | 说明 |
| --- | --- |
| id | uuid PK |
| site_id | FK |
| version | int 递增 |
| snapshot_json | jsonb **不可变**完整配置 |
| created_at | timestamptz |

`snapshot_json` **至少**包含：全部 ConversionDefinition、Money Pages、Business Profile、`Site.currency`、估算相关配置（assumed_cvr 等）、`identity_rules_version` 引用、生效说明。  
**禁止**只存 version 数字而无快照。历史重算 / 再同步必须传入 `config_version`；缺省行为在 API 上显式选择「当前版本」或「数据写入时版本」，**禁止**静默用最新配置重写旧语义。

#### `source_date_coverage`

| 字段 | 说明 |
| --- | --- |
| site_id | |
| source | `gsc` \| `ga4` \| `crawl` |
| dataset | 见下枚举 |
| date | 站点时区日 |
| status | complete\|partial\|delayed\|failed |
| reason | text null |
| UNIQUE | (site_id, source, dataset, date) |

**dataset 枚举（冻结）：**  
`gsc_page` | `gsc_query` | `gsc_query_page` | `ga4_landing_event` | `crawl_pages`  

> **不再**用单一 `ga4_conversion` coverage 行概括所有定义。转化定义层状态只存在于 `ga4_conversion_daily` 的 `value_status` / `capability_status` / `unique_dedupe_claimed`。

#### Coverage → 定义层状态传播（冻结）

| 情况 | 判定 |
| --- | --- |
| `ga4_landing_event` coverage = complete，且同步已跑完该定义，结果为 0 次且能力满足 | 可写 `ga4_conversion_daily` known count=0 |
| 无 `ga4_conversion_daily` 行 | **不**自动 = known zero；结合：来源 coverage、该 event 是否在来源层出现、sync 是否完成、capability → 得到 known0 / unknown / partial |
| 同日定义 A unique_ready、B aggregate_only、C unsupported | 各行各自 status；互不合并成一个 coverage |
| 来源 coverage partial/failed | 相关定义不得宣称 known 完整 |

必测：`test_missing_conversion_row_is_not_assumed_zero`

#### 其它

- `page_value_snapshots` / `page_value_rows`：见 T13  
- `audit_events`：无 Site FK cascade  
- `sync_jobs`：部分唯一索引 active(site_id, kind)

- [ ] **Step 1:** 字典落盘；约束测试（含 `NULLS NOT DISTINCT`、conversion 唯一键、coverage dataset 唯一键）  
- [ ] **Step 2–4:** 模型+迁移  
- [ ] **Step 5:** Commit `feat: data dictionary with layered GA4 and dataset coverage`

---

### Task 3–4: Auth + Sites

同前（JWT、站点 CRUD、site_id 隔离测试）。  
Commits: `feat: admin JWT auth` / `feat: multi-site CRUD`

---

### Task 5–6: URL Identity + 关系冲突

同前；关系变更后 `recompute_conflicts`。  
Commits: `feat: URL normalization and identity` / `feat: URL relation conflicts and recompute`

---

### Task 7: Business / Conversions / Money Pages + 完整配置快照

- 每次成功保存：递增 `version`，写入 **完整** `snapshot_json`（不可变）  
- 异币种 422；`assumed_cvr` null 关闭估算  
- GET 可列出历史 version；重算 API 必须带 `config_version`  
- 测试：改 fixed_value 后旧 version 快照仍为 100；用旧 version 重算得旧语义  
- Commit `feat: immutable site config snapshots`

---

### Task 8: OAuth — 原子一次性 state

**规则：**
- Redis：`GETDEL state_key`（或 Lua：GET+DEL 原子）；重放无 payload → 400  
- state 含 user_id + site_id；固定 redirect_uri；不覆盖有效 refresh（无新 refresh 时）  
- callback 单事务；生产拒占位密钥  

**测试必须同时断言：**

```python
def test_state_one_time_consume_no_double_binding(client, auth_headers, site, redis, mock_google):
    start = client.get(f"/api/v1/sites/{site.id}/google/oauth/start", headers=auth_headers)
    state = parse_state(start.json()["authorize_url"])
    r1 = client.get("/api/v1/google/oauth/callback", params={"code": "ok", "state": state})
    assert r1.status_code == 200
    assert binding_count(site.id) == 1
    r2 = client.get("/api/v1/google/oauth/callback", params={"code": "ok", "state": state})
    assert r2.status_code == 400
    assert binding_count(site.id) == 1  # 无第二份 binding
```

- [ ] Commit `feat: hardened Google OAuth with atomic one-time state`

---

### Task 9: 锁、幂等、Coverage(dataset)、Coverage vs Capability

**Interfaces:**
- DB 部分唯一锁 + `reap_stale_jobs`  
- `set_coverage(site_id, source, dataset, date, status, reason)`  
- **`rankable_day_statuses(...) -> list[DayStatus]`**

```text
DayStatus:
  date
  datasets: dict[dataset, status]   # 至少含 gsc_page, ga4_landing_event
  is_rankable_day: bool
  exclude_reason: str | null
```

**默认 `is_rankable_day`（冻结 — 主榜用的「日期覆盖」）：**

```
gsc_page == complete
AND ga4_landing_event == complete
```

说明：
- **不**要求 `gsc_query` / `gsc_query_page` 完整才进入日期可排名（这两维服务诊断/查询分析，不阻塞 LPV 主榜日）。  
- `ga4_conversion` 的 complete/partial 与 **Capability** 在 T11/T13 按定义检查，**不能**用「ga4_landing_event complete」证明 unique 已就绪。

**Capability（与 Coverage 分离）：**

| 概念 | 存储/计算 | 用途 |
| --- | --- | --- |
| Coverage | `source_date_coverage`（仅来源 dataset） | 数据是否到齐/截断 |
| 定义结果 | `ga4_conversion_daily.value_status` | 该定义×日是否 known/partial/unknown |
| Capability | `ga4_conversion_daily.capability_status` + 属性探测缓存 | 能否做某 counting_mode |

窗口规则：保留用户窗；确定性汇总只用 `is_rankable_day`；有缺口 → `window_completeness=partial`；缺日 ≠ 0。

- [ ] 测：page complete + query partial → 日仍可 rankable；`test_missing_conversion_row_is_not_assumed_zero`  
- [ ] Commit `feat: dataset coverage and rankable day statuses`

---

### Task 10: GSC 同步 — 按 dataset 分页与 coverage

- 三套独立拉取；checkpoint `{dataset, date, start_row}`  
- 截断 → **该 dataset** 当日 `partial`（`gsc_page` / `gsc_query` / `gsc_query_page`）  
- 仅当 API 返回行时 upsert；不插入假 0 行填洞  
- 429/5xx 退避  

```python
def test_truncation_marks_only_that_dataset(fake_gsc):
    # page truncated, query complete
    assert coverage(site, "gsc", "gsc_page", day) == "partial"
    assert coverage(site, "gsc", "gsc_query", day) == "complete"
```

- [ ] Commit `feat: GSC sync with per-dataset coverage`

---

### Task 11: GA4 — 来源层 + 定义层 + 全局 unique 归属

1. 写入 `ga4_landing_event_daily`；更新 `ga4_landing_event` coverage。  
2. 同步参数必须带 `config_version`（默认「当前最新」须在 API 显式标明）。加载该 version 的 **snapshot_json**，不得读「表上最新定义行」覆盖快照。  
3. 对快照内每个 ConversionDefinition：  
   - 探测能力 → 写各定义 `ga4_conversion_daily`；  
   - unique：按 **站内全局 dedupe_scope** 去重；跨 LP 冲突 → `dedupe_attribution_conflict`，不双计；  
   - null dedupe_key → 不计入 known；  
   - 无能力 → 不宣称 unique。  
4. 次数与金额同一集合。BigQuery = 后续可选。

**必测：** 同 unique id 跨两个 landing → 总计 known 只计一次或双方 partial；两定义同 event 独立行。

- [ ] Commit `feat: GA4 sync with site-global unique attribution`

---

### Task 12: SafeHttpClient — 强制 IP 绑定（无「尽量」）

**统一实现：** `apps/api/app/services/safe_http.py` 的 `SafeHttpClient`。爬虫 Worker **禁止**直接 `httpx.get` / 自建 client。

**强制约束（可测试）：**
1. `follow_redirects=False`（库级关闭）。  
2. 每一跳：解析 DNS → 校验**全部** IP（禁私网/链路本地/metadata/localhost）→ host∈`allowed_hosts` → **TCP 连接到已验证 IP**（自定义 transport：connect 到 IP，TLS **SNI** 与 HTTP **Host** 仍为原始域名）。  
3. **禁止**依赖检查后再由客户端自动重新解析 host；连接目标 IP 必须是校验通过的集合之一。  
4. 重定向：手动读 Location，对下一跳重复 2；跳数上限 5；每跳复核 scheme/host/port。  
5. **禁止**通过未受控环境 HTTP(S)_PROXY 绕过目标 IP 校验；若部署使用出站代理，须在 `docs/ops/egress-firewall.md` 声明等价控制，否则应用层拒绝启用代理。  
6. 测试：DNS 重绑定（检查公网、连接变私网）、重定向到 metadata、IPv4/IPv6、非标准端口、allowed_hosts 拒绝。  
7. 默认 10s / 并发 2 / 2MB / 500–2000；skip_reason 必记。  
8. 部署层出站限制作为第二道防线（文档，非代码替代）。

```python
def test_connect_ip_pinned_after_validation(...): ...
def test_dns_rebinding_blocked(...): ...
def test_redirect_to_metadata_blocked(): ...
def test_proxy_env_ignored_or_rejected(...): ...
```

- [ ] Commit `feat: SafeHttpClient with mandatory pinned-IP egress`

---

### Task 13: 价值引擎 — 公式、状态、计数拆分、不可变快照

#### 每定义贡献门控（冻结）

计算某 `ConversionDefinition` 的 realized 贡献前必须：

| counting_mode / value_source | 需要 Coverage | 需要 Capability |
| --- | --- | --- |
| event_count + ga4_actual/fixed | 日 ∈ rankable（gsc_page∧ga4_landing_event）且该定义 conversion 行非 failed | `capability_status` 允许聚合路径 |
| unique_conversion_id + * | 同上 | **必须** `unique_ready` 且 `unique_dedupe_claimed`；否则贡献为 **unknown/partial，不进 known realized** |

#### 公式

```
# 仅 is_rankable_day；配置从指定 SiteConfigVersion.snapshot_json 读取
for each definition D in snapshot:
  ...（none / currency mismatch / ga4_actual|fixed 规则同前）
  # unique 跨 LP 冲突的贡献不得进入 known

landing_page_realized_value = Σ known contributions only
landing_page_realized_value_status =
    known   当且仅当所有相关定义贡献均为 known（无 partial/unknown/冲突）
    partial 当存在任一 partial/冲突/能力不足但仍有部分 known 小计
    unknown 当没有任何 known 贡献且整体不可信

landing_page_estimated_value = Σ estimates or null
```

**语义（API 契约必须写明）：**  
当 `landing_page_realized_value_status != known` 时，`landing_page_realized_value` 只是 **已知贡献小计**，**不是**完整商业价值。  
默认主榜：**仅** `landing_page_realized_value_status=known` 且 `is_rankable=true`。  
partial 小计只进 `partial_rows` / `include_partial=true`，文案标注「部分已知」。

**状态三分法：** known+0 / unknown / partial — 同前。

#### 转化次数

- 总和允许跨定义重复计入同一 GA4 事件；必须附 `conversion_counts_by_definition`  
- UI 展示拆分

#### PageValueRow 字段

`landing_page_realized_value`, **`landing_page_realized_value_status`**, `landing_page_estimated_value`, `landing_page_conversion_count`, `conversion_counts_by_definition`, `value_status`, `is_rankable`, `data_completeness`, `attribution`, `currency`, `currency_mismatch`, `unique_dedupe_claimed`, `reasons`, `gsc_clicks`, `config_version`

#### 测试（含组合场景）

```python
def test_estimated_does_not_outrank_realized(...): ...
def test_partial_subtotal_not_on_default_leaderboard():
    # Purchase known 100, Lead partial, Other known 50
    # realized_value == 150, realized_value_status == partial, is_rankable == False
def test_combo_known_partial_currency_unique_unsupported(...): ...
def test_unique_id_across_two_landings_not_double_counted(...): ...  # M3 必测
def test_recompute_with_historical_config_version(...): ...  # M3 必测
def test_missing_conversion_row_is_not_assumed_zero(...): ...
def test_recompute_immutable_snapshot(...): ...
```

- [ ] Commit `feat: page value engine with partial subtotal semantics`

---

### Task 14: Dashboard / page-values / data-health

- schema_version `wi-page-values-v1`  
- 字段含 `landing_page_realized_value_status`；OpenAPI 描述「非 known 时为小计」  
- 默认主榜无 partial；`include_partial=true`  
- 返回按定义计数拆分；重算支持 `config_version`  
- 冻结 `openapi-frozen.md`  
- Commit `feat: values APIs and frozen OpenAPI contract`

---

### Task 15: Disconnect / Revoke / 删站 / 审计

同前（审计独立、先停 job）。  
Commit `feat: disconnect revoke delete with durable audit`

---

### Task 16: React 五页 + 站点切换

同前；展示 known/unknown/partial；按定义转化拆分。  
Commit `feat: Website Intelligence React console`

---

### Task 17: 验收夹具 + 真实 Google 清单 / 正式延期

- 自动化夹具  
- `manual-google-checklist.md`  
- **延期不得口头了事**：使用 `docs/qa/manual-deferral-template.md`，必填：  
  - 延期签字人  
  - 延期原因  
  - 未完成项目列表  
  - 后续责任人与目标日期  
  - 明确「未验证项不得在对外材料中称为已验收」  

- [ ] Commit `test: P0 acceptance fixtures and deferral template`

---

## 可靠性测试矩阵（必测；同步到 `docs/qa/reliability-test-matrix.md`）

| 测试场景 | 预期结果 | 主要 Task |
| --- | --- | --- |
| GSC page complete，query partial | LPV 日期仍可排名 | T9/T10 |
| GA4 landing complete，unique unsupported | unique 转化不进 known realized | T11/T13 |
| 同一事件挂两个定义 | 两定义独立计算 | T11/T13 |
| **同一 unique ID 跨 landing page** | **不得重复计入**；冲突则 partial | T11/T13 **M3** |
| **历史配置修改后重算** | **使用指定 config_version 快照** | T7/T13 **M3** |
| Conversion 行缺失 | 不自动视为零 | T9/T13 |
| 一定义 known、另一 partial | 页面 `realized_value_status=partial`，不进默认主榜；小计可展示 | T13 |
| currency mismatch | 不进 realized，reasons 可解释 | T13 |
| 重复同步同一日期 | 数值不翻倍 | T9/T10/T11 |
| DNS 检查后解析结果改变 | 请求被阻止 | T12 |

---

## 计划自检

| 规格要点 | 对应 Task | 验收测试 |
| --- | --- | --- |
| 五页工作台（+Login/Sites） | T16 | 烟测 / siteId 隔离 |
| GSC/GA4 分层同步 | T9–T11 | dataset coverage、定义层唯一键 |
| 站内全局 unique + 归属冲突 | T11、T13 | 跨 LP 不双计 |
| 完整配置快照 | T7、T13 | 历史 version 重算 |
| Coverage vs 定义状态 | T9、T11、T13 | 缺行≠0；多定义多 status |
| partial 小计语义 | T13–T14 | status 字段；主榜过滤 |
| SafeHttpClient | T12 | 钉住 IP、重绑定、代理 |
| OAuth 原子 state | T8 | 重放无双 binding |
| 审计 / 删站 | T15 | audit 残留 |
| P0 交付 | T17 | 夹具 + 清单或正式延期单 |

---

## 本轮修订（相对上一版）

1. Unique：**站内全局去重** + 跨 LP 单归属 / `dedupe_attribution_conflict`  
2. `SiteConfigVersion.snapshot_json` 完整不可变；重算指定 version  
3. 取消模糊的 `ga4_conversion` 总 coverage；定义状态在行上；缺行≠0  
4. `landing_page_realized_value_status`；partial 小计不进默认主榜  
5. `SafeHttpClient` 强制钉住 IP（删除「尽量」）；代理与出站文档  
6. 可靠性测试矩阵；跨 LP unique 与历史配置重算为 M3 必测  

---

**Plan updated:** `docs/superpowers/plans/2026-11-30-data-foundation.md`

请确认是否 **冻结本计划** 并开始 **Milestone 1（T1–T8）**。确认后选择 Subagent-Driven 或 Inline。
