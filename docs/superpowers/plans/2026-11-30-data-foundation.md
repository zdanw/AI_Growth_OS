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
- Coverage completeness ≠ Capability（去重能力等）；算价值时两者都要满足。
- OAuth state 用 Redis **原子 GETDEL**（或 Lua），禁止 GET+DEL 两步。
- 爬虫：禁自动跟重定向；每跳解析→校验→尽量 **绑定已验证 IP 连接**；防 DNS 重绑定。
- 审计不随 Site cascade；备份 30 天 ≠ 审计 180 天。
- 生产禁止占位加密密钥。
- TDD；四里程碑强制。

---

## 执行里程碑（强制）

| 里程碑 | Tasks | 集成验收 |
| --- | --- | --- |
| M1 基础平台 | T1–T8 | 登录、建站、业务配置、安全 OAuth |
| M2 数据采集 | T9–T12 | 入库真、不翻倍、缺失可解释、dataset coverage |
| M3 价值引擎 | T13–T15 | 会话入口价值可解释；Disconnect/删站/审计 |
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
apps/web/src/pages/{Login,Sites,Dashboard,Pages,DataSources,BusinessProfile,SyncJobs}.tsx
docker-compose.yml
scripts/migrate.sh
docs/ops/backup-retention.md
docs/qa/manual-google-checklist.md
docs/qa/manual-deferral-template.md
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

**dedupe_scope（逻辑）** =  
`site_id + conversion_definition_id + conversion_definition_version + event_name + dedupe_key_value`  
（业务聚合范围仍限定在同一 `raw_path` + `channel_group` + `date`。）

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
`gsc_page` | `gsc_query` | `gsc_query_page` | `ga4_landing_event` | `ga4_conversion` | `crawl_pages`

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

### Task 7: Business / Conversions / Money Pages

- 保存时递增 `SiteConfigVersion.version`；定义行快照该 version  
- 异币种 422；`assumed_cvr` null 关闭估算  
- Commit `feat: business config with currency and versioning`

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
| Coverage | `source_date_coverage` | 数据是否到齐/截断 |
| Capability | `ga4_conversion_daily.capability_status` + 属性探测缓存 | 能否做某 counting_mode |

窗口规则：保留用户窗；确定性汇总只用 `is_rankable_day`；有缺口 → `window_completeness=partial`；缺日 ≠ 0。

- [ ] 测：page complete + query partial → 日仍可 rankable（若 ga4_landing_event complete）；query partial 单独可查  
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

### Task 11: GA4 — 来源层 + 定义层 + 能力门控

1. 写入 `ga4_landing_event_daily`（来源聚合）。  
2. 对每个 ConversionDefinition（当前 SiteConfigVersion）：  
   - 探测能力；  
   - unique 且能力足够 → raw 明细 + 去重 → `ga4_conversion_daily`（`unique_dedupe_claimed=true`, `capability_status=unique_ready`）；  
   - 否则 → `capability_status=aggregate_only|unsupported`，`unique_dedupe_claimed=false`，`value_status=partial`，**禁止宣称 unique**；  
   - null dedupe_key → 不计入 known 次数/价值。  
3. BigQuery = 后续可选（文档注明）。  
4. 次数与金额同一集合。

每个定义写入自己的 `ga4_conversion_daily` 行（含 definition_id + version）。

- [ ] 缺键 / 无能力 / 同 event 两定义两行 测试  
- [ ] Commit `feat: GA4 layered sync with capability-gated dedupe`

---

### Task 12: 爬虫 — DNS 重绑定防护

**冻结规则：**
1. HTTP 客户端 **`follow_redirects=False`**。  
2. 每一跳：解析 DNS → 校验全部 IP（禁私网/metadata/localhost）→ 校验 scheme/host/port ∈ allowed_hosts → **连接绑定到已验证 IP**（如 httpx 自定义 transport / 连接钩子），避免「检查后重解析」。  
3. 若必须用主机名 TLS：仍应在连接前后复核；测试覆盖「解析结果在检查与连接间被替换」的 mock。  
4. Location 重定向：对下一跳重复 2；跳数上限（如 5）。  
5. 默认 10s / 并发 2 / 2MB / 500–2000；skip_reason 必记。

```python
def test_dns_rebinding_blocked(monkeypatch):
    # first resolve public, connect resolve private → blocked
    ...

def test_redirect_to_metadata_blocked():
    ...
```

- [ ] Commit `feat: crawler DNS rebinding and pinned-IP fetches`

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
# 仅 is_rankable_day 上的 ga4_conversion_daily 行
for each definition D:
  if D.value_source == none:
      # 配置为不计价值：若 coverage+capability 满足 → known 贡献 0
      # 若数据不完整 → 不把页面标成 known 真零；抬升 partial/unknown
      contrib = 0 with status depending on completeness
  elif currency mismatch:
      skip; reasons += currency_mismatch; status partial/unknown
  elif D.kind/purchase|lead|other with ga4_actual|fixed:
      apply deduped count/value rules (spec)
  estimated only if assumed_cvr configured

landing_page_realized_value = Σ known contributions only
landing_page_estimated_value = Σ estimates or null
```

**状态三分法：**
- `known` + value `0`：门控全过，确认无价值  
- `unknown`：无法得出可信价值  
- `partial`：有部分数据，不能确认完整  

#### 转化次数

- `landing_page_conversion_count` = 各定义次数之和（**允许**同一 GA4 事件被多个定义重复计入总和）  
- 同时输出 `conversion_counts_by_definition: [{definition_id, event_name, count, value_status}]`  
- UI 必须可展示按定义拆分，避免误解「唯一用户数」

#### PageValueRow 字段

含：realized / estimated / conversion_count / counts_by_definition / value_status / is_rankable / data_completeness / attribution / currency / currency_mismatch / unique_dedupe_claimed / reasons / gsc_clicks（仅 gsc_page 表汇总）

#### 测试

```python
def test_estimated_does_not_outrank_realized(...):  # A=100/0, B=50/10000, C=partial
def test_none_with_incomplete_data_is_not_known_zero(...):
def test_recompute_immutable_snapshot(...):
def test_double_definition_count_sum_and_breakdown(...):
```

- [ ] Commit `feat: page value engine with gated contributions`

---

### Task 14: Dashboard / page-values / data-health

- schema_version `wi-page-values-v1`  
- 默认主榜无 partial；`include_partial=true`  
- 返回按定义计数拆分  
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

## 计划自检

| 规格要点 | 对应 Task | 验收测试 |
| --- | --- | --- |
| 五页工作台（+Login/Sites） | T16 | 烟测 / siteId 隔离 |
| GSC/GA4 分层同步 | T9–T11 | dataset coverage、定义层唯一键 |
| Coverage vs Capability | T9、T11、T13 | unique 未就绪不进 known |
| 假零 / known0 | T2、T10、T13 | 无填洞；none+不完整≠known0 |
| 价值与估算分离 | T13–T14 | A/B/C 排序 |
| 转化计数拆分 | T13–T14 | sum + by_definition |
| URL / 爬虫 | T5–T6、T12 | 冲突；DNS 重绑定 |
| OAuth 原子 state | T8 | 重放无双 binding |
| 审计 / 删站 | T15 | audit 残留 |
| 快照不可变 | T13 | 新旧 ID |
| P0 交付 | T17 | 夹具 + 清单或正式延期单 |

---

## 本轮相对上一版计划的修订

1. GA4 **来源表**与 **转化定义表**分离；定义层 UNIQUE 含 `conversion_definition_id` + `SiteConfigVersion.version`  
2. Coverage 增加 `dataset`；主榜日仅依赖 `gsc_page` ∧ `ga4_landing_event`  
3. raw 唯一索引 `NULLS NOT DISTINCT`；禁止 NULL 哨兵  
4. Coverage 与 Capability 分离；按定义门控 known 贡献  
5. OAuth `GETDEL` + 双 binding 断言  
6. 爬虫禁自动重定向、IP 绑定、DNS 重绑定测试  
7. 指标不填洞；none 与不完整数据的状态；转化计数可重复计入总和但必须拆分展示  
8. 真实 Google 延期需正式延期单  

---

**Plan updated:** `docs/superpowers/plans/2026-11-30-data-foundation.md`

请确认是否 **冻结本计划** 并开始 **Milestone 1（T1–T8）**。确认后选择 Subagent-Driven 或 Inline。
