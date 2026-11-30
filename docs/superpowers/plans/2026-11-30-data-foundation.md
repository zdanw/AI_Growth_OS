# Website Intelligence（统一数据层）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.  
> **禁止**单 Agent 从 T1 一口气做到 T17。必须按下方 **四个里程碑** 分段验收。  
> **禁止**在任务中自行重定义公共字段；以本计划「数据字典」与接口契约为准。

**Goal:** 交付 AI Growth OS 第一期 Website Intelligence：多站点接入 GSC/GA4、安全爬虫、业务配置，并产出带版本与完整性标记的 Landing Page Value 主榜与五页工作台。

**Architecture:** FastAPI API + ARQ Worker + PostgreSQL + Redis；React 管理前端。同步与爬虫异步入队；价值计算写入不可变 `PageValueSnapshot`；前端只读 REST。同步锁以 **PostgreSQL 部分唯一索引** 为最终保障，Redis 仅辅助调度。

**Tech Stack:** Python 3.12、FastAPI、SQLAlchemy 2 + Alembic、Pydantic v2、ARQ、httpx、PostgreSQL 16、Redis 7、React 18 + Vite + TypeScript、Docker Compose。

**Spec:** `docs/superpowers/specs/2026-11-30-data-foundation-design.md`（第四轮）

## Global Constraints

- 归因：Landing Page Value = 会话入口价值；禁止「页面直接收入」。
- 主榜只按 `landing_page_realized_value` 且 `is_rankable=true`；估算不得混入默认主榜。
- 无全局默认 2% CVR；未配置 `assumed_cvr` 不生成估算。
- 日期为 `Site.timezone` 的 `YYYY-MM-DD`；未覆盖日 ≠ 业务零。
- 币种：`ConversionDefinition.value_currency` 必须 = `Site.currency` 否则 422；GA4 属性币种不一致的收入不进 realized。
- raw 指标永不因 normalize 删除；`relation_conflict` 不自动合并。
- GSC 的 page / query / query×page **三套分存分统，禁止跨粒度加总**。
- 爬虫：超时 10s、并发 2、体 2MB、500–2000 URL；DNS 后再检 IP；跟随重定向后再次校验。
- Disconnect 删本地 token；Revoke 另调 Google；Revoke 失败不得恢复 token。
- 审计记录 **不** 随 Site 级联删除；备份 30 天 ≠ 审计 180 天。
- 日志禁止 token / Authorization / OAuth code。
- `APP_ENV=production` 时禁止使用示例 `credential_encrypt_key` / 弱 `jwt_secret`。
- 第一期不做：AI Chat、SEO 建议、外链、汇率、完整 Indexing/Links、未验证的 unique 伪装。
- TDD；公共字段以本计划数据字典为准。

---

## 执行里程碑（强制）

| 里程碑 | Tasks | 验收结果（集成，不只是单测绿） |
| --- | --- | --- |
| **M1 基础平台** | T1–T8 | 可登录、建站点、配业务、安全连 Google（OAuth） |
| **M2 数据采集** | T9–T12 | 数据入库存真；重跑不翻倍；失败/缺失可解释 |
| **M3 价值引擎** | T13–T15 | 可算会话入口价值并解释来源；Disconnect/删站/审计正确 |
| **M4 产品交付** | T16–T17 | 五页工作台完整工作流；夹具验收 + 真实 Google 手工清单 |

**并行策略（仅同阶段内）：**

| 阶段 | 可并行 | 先决 |
| --- | --- | --- |
| 基础 | T1 后可搭 web 壳；T5∥T7（约定字典后）；T8 可与 URL 部分并行 | T1→T2→T3→T4 |
| 采集 | T10∥T12；T11 在字典与 T9 完成后 | T9 |
| 价值 | T13 单独集成 | T5–T11 |
| 交付 | T16 可基于冻结 OpenAPI 提前；合入需 T14 | T14 契约；T17 最后 |

---

## 页面范围（消除歧义）

| 页面 | 角色 | 是否计入「五页工作台」 |
| --- | --- | --- |
| Dashboard / Pages / Data Sources / Business Profile / Sync Jobs | 核心工作台 | **是** |
| Login | 认证 | 否 |
| Sites | 站点选择/管理 | 否 |

切换站点时：所有请求必须带当前 `site_id`；前端丢弃上一站点缓存（query key 含 `siteId`）。

---

## 文件结构（锁定）

```
apps/api/app/{main,config,db}.py
apps/api/app/security/{passwords,jwt,token_crypto}.py
apps/api/app/models/{user,site,google,gsc,ga4,crawl,url,business,sync,value,coverage,audit}.py
apps/api/app/schemas/...
apps/api/app/api/routes_{auth,sites,google,sync,crawl,business,urls,values,health}.py
apps/api/app/services/{url_identity,url_relations,conversions,page_value,coverage,data_health,google_oauth,google_gsc,google_ga4,crawl_safe,sync_lock}.py
apps/api/app/workers/{settings,tasks_sync,tasks_crawl,tasks_value}.py
apps/api/docs/DATA_DICTIONARY.md   # Task 2 产出，后续任务只读
apps/api/docs/openapi-frozen.md    # Task 14 冻结契约摘要
apps/web/src/pages/{Login,Sites,Dashboard,Pages,DataSources,BusinessProfile,SyncJobs}.tsx
docker-compose.yml
scripts/migrate.sh                 # 唯一推荐迁移入口
docs/ops/backup-retention.md
```

---

### Task 1: 仓库脚手架、健康检查、迁移策略

**Files:**
- Create: `docker-compose.yml`, `.env.example`, `scripts/migrate.sh`, `apps/api/pyproject.toml`, `apps/api/app/{main,config,db}.py`, `apps/web/*` 最小壳, `README.md`
- Test: `apps/api/tests/test_health.py`, `apps/api/tests/test_prod_secrets.py`

**Interfaces:**
- Produces: `Settings`；`GET /health` → `{status, db?, redis?}`；compose healthcheck；`scripts/migrate.sh` 跑 Alembic；API/Worker **默认不**在启动时抢跑 migrate（`RUN_MIGRATIONS_ON_START=false`）

- [ ] **Step 1: 写失败测试**

```python
def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

def test_production_rejects_placeholder_encrypt_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", "0" * 64)
    with pytest.raises(ValueError, match="CREDENTIAL_ENCRYPT_KEY"):
        Settings()  # 或 validate_settings()
```

- [ ] **Step 2: 运行确认失败** — `pytest apps/api/tests/test_health.py apps/api/tests/test_prod_secrets.py -v`

- [ ] **Step 3: 实现**
  - compose：`postgres`/`redis` healthcheck；`api`/`worker` `depends_on: condition: service_healthy`
  - API 启动可 `wait_for_db` 重试，但不自动 migrate（除非显式 env）
  - `web` 的 `VITE_API_BASE_URL` 默认 `http://localhost:8000`（宿主机），禁止写死容器内 hostname 给浏览器
  - `.env.example` 标明生产必须改密钥

- [ ] **Step 4: 测试通过**

- [ ] **Step 5: Commit** — `chore: scaffold stack with healthchecks and migrate entrypoint`

---

### Task 2: 字段级数据字典 + ORM + 迁移

**Files:**
- Create: `apps/api/docs/DATA_DICTIONARY.md`, `apps/api/app/models/*.py`, `apps/api/alembic/*`, `apps/api/tests/test_models_constraints.py`

**交付物强制：** 先写/更新 `DATA_DICTIONARY.md`，再写模型。后续 Task **禁止**新增与字典冲突的同名异义字段。

#### 数据字典（核心表 — 实现必须一致）

##### `gsc_page_daily` — 粒度：site × 站点时区日 × raw_url（GSC page 维）

| 字段 | 类型 | null | 约束 |
| --- | --- | --- | --- |
| id | uuid PK | no | |
| site_id | uuid FK→sites | no | idx |
| date | date | no | 站点时区日历日 |
| raw_url | text | no | **保留 GSC 原文** |
| url_identity_id | uuid FK nullable | yes | |
| clicks | int | no | default 0 |
| impressions | int | no | default 0 |
| position | numeric(8,2) | yes | |
| timezone_at_write | text | no | |
| UNIQUE | (site_id, date, raw_url) | | 幂等键 |
| 来源 | GSC Search Analytics `dimensions=[page]` | | **勿与 query 维加总** |

##### `gsc_query_daily` — site × date × query

| 字段 | 类型 | 要点 |
| --- | --- | --- |
| raw 键 | query text | UNIQUE(site_id, date, query) |
| clicks/impressions/position | | 来源 dimensions=`[query]` |

##### `gsc_query_page_daily` — site × date × query × raw_url

| 字段 | 类型 | 要点 |
| --- | --- | --- |
| UNIQUE | (site_id, date, query, raw_url) | 来源 dimensions=`[query,page]` |
| 禁止 | 与 page-only / query-only 行相加 | |

##### `ga4_landing_daily` — **聚合行** site × date × raw_path × channel_group × event_name

| 字段 | 类型 | null | 说明 |
| --- | --- | --- | --- |
| id | uuid | no | PK |
| site_id | uuid | no | FK |
| date | date | no | 站点时区日 |
| raw_path | text | no | GA4 landing path **原文** |
| url_identity_id | uuid | yes | |
| channel_group | text | no | e.g. Organic Search / (all) 规范化标签 |
| event_name | text | no | |
| sessions | int | no | default 0 |
| event_count | int | no | 聚合次数（event_count 模式可用） |
| actual_value | numeric(18,4) | yes | GA4 返回价值 |
| source_currency | char(3) | yes | GA4 属性币种快照 |
| unique_dedupe_claimed | bool | no | default false；仅明细去重成功为 true |
| aggregation_only | bool | no | default true；仅有聚合、无可靠明细时 true |
| value_status | text | no | known\|unknown\|partial |
| UNIQUE | (site_id, date, raw_path, channel_group, event_name) | | |

##### `ga4_landing_event_raw` — **去重明细**（unique 模式必需）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | uuid PK | |
| site_id | uuid FK | |
| date | date | |
| raw_path | text | |
| channel_group | text | |
| event_name | text | |
| dedupe_key_name | text | = ConversionDefinition.deduplication_key |
| dedupe_key_value | text nullable | **null = 不可唯一去重** |
| event_value | numeric(18,4) nullable | |
| source_currency | char(3) | |
| conversion_definition_id | uuid | |
| conversion_definition_version | int | 配置版本 |
| observed_at | timestamptz | |
| UNIQUE | (site_id, date, raw_path, channel_group, event_name, conversion_definition_version, dedupe_key_name, coalesce(dedupe_key_value,'\x00')) | 同键只留一行 |

**dedupe_scope（逻辑）** =  
`site_id + event_name + dedupe_key_value + conversion_definition_version`  
（实现去重时必须带上 path/channel 的业务范围：同一 landing×channel 内按上式。）

##### 其它表要点

- `source_date_coverage(site_id, source, date, status, reason)` UNIQUE(site_id,source,date)；status∈complete|partial|delayed|failed  
- `page_value_snapshots`：不可变；含 gsc/ga4/crawl/config/identity 版本 FK、currency、窗口、rankable 元数据、`window_completeness`∈complete|partial  
- `page_value_rows`：见 Task 13 字段契约（含 reasons JSON）  
- `audit_events`：`id`, `action`, `actor_user_id`, `site_id_historical uuid null`, `site_domain_historical text`, `payload jsonb`, `created_at` — **无 FK 到 sites ON DELETE CASCADE**  
- `sync_jobs`：`status` active 时部分唯一索引 `UNIQUE(site_id, kind) WHERE status IN ('pending','running')`

- [ ] **Step 1: 将上述字典写入 `DATA_DICTIONARY.md`；写失败的唯一约束测试**

```python
def test_gsc_page_daily_unique(session, site):
    ...
def test_ga4_landing_daily_unique(session, site):
    ...
def test_sync_jobs_partial_unique_one_active(session, site):
    session.add(SyncJob(site_id=site.id, kind="gsc_performance", status="running"))
    session.commit()
    session.add(SyncJob(site_id=site.id, kind="gsc_performance", status="pending"))
    with pytest.raises(IntegrityError):
        session.commit()
```

- [ ] **Step 2–4: 红→模型+迁移→绿**

- [ ] **Step 5: Commit** — `feat: data dictionary, ORM models, and constraints`

---

### Task 3: 管理员认证

**Files:** `security/*`, `routes_auth.py`, `tests/test_auth.py`

**Interfaces:** `POST /api/v1/auth/login` → JWT；未授权 401

- [ ] **Step 1–5:** 标准 TDD（login ok / sites 401）+ Commit `feat: admin JWT auth`

另测：种子用户仅 Settings 指定账号。

---

### Task 4: Sites CRUD + 隔离

**Files:** `routes_sites.py`, `tests/test_sites.py`

**Interfaces:** CRUD `/api/v1/sites`；字段 `domain,name,timezone,currency,allowed_hosts`

- [ ] **Step 1:** 创建/列表测试  
- [ ] **Step 2:** `test_cannot_access_other_users_site` — 单管理员下仍校验 site 属于会话（为未来多用户预留：所有路由 `site_id` 必须存在）  
- [ ] **Step 3–5:** 实现 + Commit `feat: multi-site CRUD`

---

### Task 5: URL Identity

**Files:** `services/url_identity.py`, `tests/test_url_identity.py`

**Interfaces:** `normalize_url`, `upsert_identity`（保留 raw）

- [ ] TDD 去 utm、小写 host、preferred_host  
- [ ] Commit `feat: URL normalization and identity`

---

### Task 6: URL 关系与冲突 + 冲突重算

**Files:** `services/url_relations.py`, `tests/test_url_relations.py`

**Interfaces:** `add_relation`, `detect_conflicts`, `recompute_conflicts(site_id)`（关系变更后必须调用）

- [ ] canonical≠redirect → conflict；环 → conflict；自引用不单独冲突  
- [ ] **修复边后** `recompute_conflicts` 清除已解决标记  
- [ ] Commit `feat: URL relation conflicts and recompute`

---

### Task 7: Business / Conversions / Money Pages + 配置版本

**Files:** `services/conversions.py`, `routes_business.py`, `tests/test_conversions.py`

**Interfaces:**
- PUT business-profile / conversion-definitions / money-pages  
- `value_currency != site.currency` → 422  
- 每次成功保存 → 新 `SiteConfigVersion`（version 递增）；ConversionDefinition 行记录所属 `config_version`  
- MoneyPage.category 枚举  
- `assumed_cvr` 可 null；null 时估算路径关闭

- [ ] 异币种拒存；config version 递增测试  
- [ ] Commit `feat: business config with currency and versioning`

---

### Task 8: OAuth 安全边界

**Files:** `token_crypto.py`, `google_oauth.py`, `routes_google.py`, `tests/test_oauth_security.py`

**Interfaces / 规则：**
- `state` 存 Redis，**一次性消费**（GET 后 DEL）；重放 → 400  
- state payload 含 `user_id` + `site_id`；callback 必须匹配当前登录用户与站点  
- `redirect_uri` **仅**来自 Settings 固定值，禁止请求体传入  
- scopes：GSC+GA4 只读固定列表  
- 若 Google 未返回 refresh_token：**不得**覆盖已有有效 refresh；返回需重新 consent 提示  
- access 过期：刷新；刷新失败 → binding `status=needs_reauth`，清 access 保留或按 Disconnect 策略文档化（第一期：标记 needs_reauth，下次 sync fail）  
- callback 事务：失败则不写半成品 binding（单事务）  
- 生产禁止占位加密密钥（复用 T1 校验）

- [ ] **Step 1:**

```python
def test_state_replay_rejected(client, auth_headers, site, redis):
    start = client.get(f"/api/v1/sites/{site.id}/google/oauth/start", headers=auth_headers)
    state = parse_state(start.json()["authorize_url"])
    # first callback mocked success...
    r2 = client.get("/api/v1/google/oauth/callback", params={"code": "x", "state": state})
    assert r2.status_code == 400  # replay
```

- [ ] **Step 2–4:** 实现  
- [ ] **Step 5:** Commit `feat: hardened Google OAuth with one-time state`

---

### Task 9: DB 级同步锁、幂等 UPSERT、Coverage、rankable 日状态

**Files:** `sync_lock.py`, `coverage.py`, `routes_sync.py`, `tests/test_sync_lock.py`, `tests/test_coverage.py`

**Interfaces:**
- `acquire_sync_lock(session, site_id, kind) -> SyncJob`：依赖部分唯一索引；冲突 → 409；Redis 锁可选  
- Worker 崩溃：`running` 超过 `lock_timeout`（默认 2h）可被 `reap_stale_jobs()` 标 `failed` 并释放  
- job 终态必须释放（status∉pending|running）  
- `upsert_*` 同键替换不累加  
- `set_coverage(...)`  
- **`rankable_day_statuses(session, site_id, start, end) -> list[DayStatus]`**  
  其中 `DayStatus = {date, gsc_status, ga4_status, is_rankable_day: bool, exclude_reason: str|null}`  
  `is_rankable_day` 当且仅当 gsc=complete ∧ ga4=complete  
- **业务规则（冻结）：**
  1. 保留用户请求窗口 `window_start/end`  
  2. 确定性汇总只使用 `is_rankable_day=true` 的日期  
  3. 若请求窗内存在非 rankable 日 → 快照 `window_completeness=partial`  
  4. **默认主榜**只含 `is_rankable=true` 的页面行；partial 数据可另接口/参数 `include_partial=true` 查看，**不得**混入默认主榜排序  
  5. 禁止把「缺日」当成 0

- [ ] **Step 1:**

```python
def test_db_rejects_second_active_job(session, site): ...

def test_gap_day_not_rankable_but_window_marked_partial(session, site):
    # 28 days gsc complete; ga4 day 21 partial
    days = rankable_day_statuses(session, site.id, d1, d28)
    assert days[20].is_rankable_day is False
    assert days[20].exclude_reason
    assert sum(1 for d in days if d.is_rankable_day) == 27
```

- [ ] **Step 2–4:** 实现  
- [ ] **Step 5:** Commit `feat: DB sync locks and ranked day coverage statuses`

---

### Task 10: GSC 同步 — 分页、截断、重试、分数据集

**Files:** `google_gsc.py`, `tasks_sync.py`, `tests/test_gsc_sync.py`

**Interfaces / 策略（冻结）：**
- 三次独立拉取：`page` / `query` / `query_page`，写入三张表，**禁止跨表加总**  
- `rowLimit=25000`（或 API 允许最大值）；`startRow` 递增分页直至返回行数 < rowLimit  
- 若单日单维在 `startRow>0` 后仍满行且无法证明耗尽 → 该日该维 `coverage=partial`，reason=`row_limit_truncation`  
- checkpoint JSON：`{dataset, date, start_row}`  
- 429/5xx：指数退避（1s,2s,4s… 上限 60s，最多 5 次）后 fail 或 partial  
- FakeGscClient 可注入截断

- [ ] **Step 1:**

```python
def test_pagination_uses_start_row(fake_gsc):
    fake_gsc.pages = {0: full_25000, 25000: short_10}
    run_gsc_performance_sync(job_id)
    assert fake_gsc.calls_start_rows == [0, 25000]

def test_truncation_marks_day_partial(fake_gsc_always_full):
    run_gsc_performance_sync(job_id)
    assert coverage_status(site, "gsc", day) == "partial"
```

- [ ] **Step 2–4:** 实现  
- [ ] **Step 5:** Commit `feat: GSC sync with pagination and dataset isolation`

---

### Task 11: GA4 同步 — 能力边界与去重

**Files:** `google_ga4.py`, `tests/test_ga4_dedupe.py`, `docs/GA4_CAPABILITIES.md`

**能力边界（冻结）：**
1. 启动/绑定后探测：当前 property 是否能对所需 `event_name` + `deduplication_key` 拉到事件级/可去重维（Data API dimensions/metrics 探测或试拉）。  
2. 能取得 → 写入 `ga4_landing_event_raw`，按 dedupe_scope 去重后回填 `ga4_landing_daily`，`unique_dedupe_claimed=true`，`aggregation_only=false`。  
3. 不能取得 → **禁止**把聚合报告标成唯一转化；`aggregation_only=true`，`unique_dedupe_claimed=false`，`value_status=partial`；若 ConversionDefinition 为 `unique_conversion_id`，API/UI 显示「本属性不支持唯一去重」。  
4. BigQuery Export = **P1/P2 可选**，第一期不实现，仅在 `GA4_CAPABILITIES.md` 注明后续路径。  
5. `dedupe_key_value is null`：该事件 **不计入** unique 的 known 次数/价值；抬升 `partial`；**不得**把未知当成 0 次 known。  
6. 次数与金额使用**同一**去重后集合。

```python
def aggregate_unique(events, fixed_value, value_source):
    # events with null dedupe_key_value -> excluded from known totals; status partial
    ...
```

- [ ] **Step 1:**

```python
def test_unique_same_id_once(): ...
def test_missing_dedupe_key_excluded_from_known_value():
    events = [{"dedupe_key_value": None, "event_value": 0}]
    out = aggregate_unique(events, fixed_value=500, value_source="fixed")
    assert out.known_count == 0
    assert out.known_value == 0
    assert out.value_status == "partial"
    assert out.unique_dedupe_claimed is False

def test_capability_false_blocks_unique_claim(monkeypatch):
    monkeypatch.setattr(Ga4Client, "supports_dedupe_dimension", lambda *a, **k: False)
    run_ga4_sync(job_id)
    row = get_daily(...)
    assert row.unique_dedupe_claimed is False
    assert row.aggregation_only is True
```

- [ ] **Step 2–4:** 实现 + 写 `GA4_CAPABILITIES.md`  
- [ ] **Step 5:** Commit `feat: GA4 sync with capability-gated unique dedupe`

---

### Task 12: 安全爬虫（含重定向后再检）

**Files:** `crawl_safe.py`, `tasks_crawl.py`, `routes_crawl.py`, `tests/test_crawl_ssrf.py`

**规则：** 默认 10s / 并发 2 / 2MB / 500–2000；DNS 后再检全部 IP；**每跳重定向**后对 Location 再做安全检查；记录 skip_reason。

- [ ] 测 metadata IP、localhost、redirect-to-metadata  
- [ ] Commit `feat: safe crawler with post-redirect checks`

---

### Task 13: 价值引擎 — 完整计算契约 + 不可变快照

**Files:** `page_value.py`, `tasks_value.py`, `tests/test_page_value.py`

#### 计算契约（冻结，勿只引用规格）

对每个展示页（默认按 canonical 组，冲突组不合并）：

```
# 仅在 is_rankable_day 的日期上取数
purchase_realized = Σ purchase 贡献
  - kind=purchase & value_source=ga4_actual & source_currency==site.currency
      → Σ actual_value（与 count 同一去重集合）
  - kind=purchase & value_source=fixed → count × fixed_value
  - value_source=none → 0
  - currency mismatch → 不计入；reasons += currency_mismatch

lead_realized = Σ
  - value_source=ga4_actual（币种一致）→ actual_value
  - value_source=fixed → deduped_count × fixed_value
  - none → 0

other_realized = 同上规则

landing_page_realized_value = purchase_realized + lead_realized + other_realized

landing_page_estimated_value =
  - 仅当显式启用估算且 assumed_cvr 非 null 时计算对应项
  - 否则 null（或 0 且 estimated_enabled=false）
  - purchase 不自动估算

landing_page_conversion_count = Σ deduped counts（按各 definition counting_mode）
```

**窗口：** 存 `window_start/end`；`rankable_dates` 列表或 bitset；若有缺口 → `window_completeness=partial`。  
**默认主榜：** `is_rankable=true` 仅当：行 value_status 允许确定性、无 relation_conflict、且（产品选择）该行所用数据落在完整策略内——冻结为：页面对 **rankable 日集合** 有已知数据或合法真零；`value_status=partial|unknown` → `is_rankable=false`。

#### PageValueRow 字段（冻结）

| 字段 | 类型 |
| --- | --- |
| landing_page_realized_value | numeric |
| landing_page_estimated_value | numeric null |
| landing_page_conversion_count | int |
| value_status | known\|unknown\|partial |
| is_rankable | bool |
| data_completeness | text |
| attribution | 常量 `ga4_landing_page_session` |
| currency | char(3) |
| currency_mismatch | bool |
| unique_dedupe_claimed | bool |
| reasons | jsonb  # e.g. ["currency_mismatch","missing_dedupe_key","coverage_gap"] |
| gsc_clicks / impressions | 同窗口 rankable 日汇总（分自 page 表） |

快照不可变：服务层无 update API；重算只 insert。

- [ ] **Step 1: 真正的业务排序测试**

```python
def test_estimated_does_not_outrank_realized(session, site):
    # A realized=100 estimated=0 rankable
    # B realized=50 estimated=10000 rankable
    # C realized=0 partial not rankable
    snap = compute_page_values(...)
    ordered = [r.url for r in snap.rows if r.is_rankable]
    ordered.sort(key=lambda u: -realized_of(snap, u))
    assert ordered == ["A", "B"]
    assert "C" not in ordered
    # 显式：按 realized 排序的第一名不是靠 estimated 抬上去的 B
    assert realized_of(snap, "A") > realized_of(snap, "B")

def test_recompute_creates_new_snapshot_leaves_old_rows(session, site):
    s1 = compute_page_values(...)
    old_val = s1.rows[0].landing_page_realized_value
    s2 = compute_page_values(...)
    assert s1.id != s2.id
    assert session.get(PageValueRow, s1.rows[0].id).landing_page_realized_value == old_val
```

- [ ] **Step 2–4:** 实现  
- [ ] **Step 5:** Commit `feat: page value engine with immutable snapshots`

---

### Task 14: Dashboard / page-values / data-health + 冻结契约

**Files:** `routes_values.py`, `data_health.py`, `docs/openapi-frozen.md`, `tests/test_values_api.py`

**Interfaces:**
- GET page-values / dashboard / data-health  
- 响应含 schema_version=`"wi-page-values-v1"`  
- 默认不含 partial 进主榜数组；`?include_partial=true` 另附 `partial_rows`  
- 站点隔离：只返回该 site_id

- [ ] schema 字段断言；跨 site 403/404  
- [ ] Commit `feat: values APIs and frozen OpenAPI contract`

---

### Task 15: Disconnect / Revoke / 删站 / 独立审计 / 停 Worker

**Files:** `routes_google.py`, `routes_sites.py`, `audit` helpers, `tests/test_disconnect_revoke.py`

**规则：**
1. 删站前：`audit_events` 写入 action=`site_deleted`，`site_id_historical` + `site_domain_historical`，**无 FK cascade**  
2. 取消/失败该站点所有 `pending|running` jobs，再级联删业务表  
3. Worker 取任务时若 site 已删 → no-op  
4. Disconnect / Revoke 语义同规格；审计保留 180 天；备份 30 天见 `docs/ops/backup-retention.md`

- [ ] revoke 失败仍删本地 token；删站后 audit 仍在  
- [ ] Commit `feat: disconnect revoke delete with durable audit`

---

### Task 16: React 五页工作台 + 站点切换

**Files:** `apps/web/src/**`, `ranking.test.ts`, `siteScope.test.ts`

**范围：** 五页工作台 + Login + Sites（后两者不计入五页）。  
**站点切换：** React Query（或等价）`queryKey` 必须含 `siteId`；切换时 `removeQueries` 旧 siteId。  
加载中 / 错误态 / partial 分区 UI。无 AI Chat。

- [ ] ranking 业务测试（同 T13 场景）  
- [ ] siteId 缓存隔离测试  
- [ ] Commit `feat: Website Intelligence React console`

---

### Task 17: P0 验收夹具 + 真实 Google 手工清单

**Files:** `tests/test_acceptance_p0.py`, `docs/qa/manual-google-checklist.md`, README

- 自动化：Fake GSC/GA4 + 本地站覆盖幂等、缺口、价值分列、Disconnect、SSRF  
- **手工：** `manual-google-checklist.md` 真实账号勾选（OAuth、同步、Dashboard）——CI 不跑，但里程碑 M4 完成定义包含「清单已执行或明确延期签字」

- [ ] Commit `test: P0 acceptance fixtures and manual Google checklist`

---

## 计划自检

| 规格要点 | 对应 Task | 验收测试 |
| --- | --- | --- |
| 五页工作台（+Login/Sites） | T16 | 页面烟测 / siteId 隔离 |
| GSC/GA4 同步 | T9–T11 | Mock 分页、能力门控、幂等 |
| 数据覆盖 / 假零 | T9、T13 | 缺口日、partial 主榜 |
| 价值计算 realized≠estimated | T13–T14 | A/B/C 排序业务断言 |
| URL Identity / 冲突 | T5–T6 | 冲突与 recompute |
| 爬虫安全 | T12 | SSRF + 重定向 |
| OAuth / 删除 / 审计 | T8、T15 | state 重放、audit 残留 |
| 快照不可变 | T13 | 新旧 ID、旧行不变 |
| 数据字典 | T2 | 约束测试 |
| P0 完整交付 | T17 | 夹具 + 手工清单 |
| P1 | 延期 | Inspection/Sitemap/导出/BQ 等 |

---

## 修订说明（相对初版计划）

- 补齐字段级数据字典与三套 GSC 分存禁加总  
- GA4 unique 能力门控 + 空 dedupe 不计入 known  
- GSC 分页/checkpoint/退避  
- `rankable_day_statuses` + partial 窗口策略冻结  
- 价值公式与 Row 可解释字段写入计划正文  
- 审计独立于 Site FK；删站先停任务  
- OAuth 一次性 state / 固定 redirect / 生产密钥  
- 明确五页 vs Login/Sites；站点切换缓存  
- DB 级锁、快照不可变测试、Compose 健康检查与 migrate 入口  
- 四里程碑强制分段验收  

---

**Plan updated and saved to `docs/superpowers/plans/2026-11-30-data-foundation.md`.**

确认修订版后，建议执行方式：

1. **按里程碑的 Subagent-Driven（推荐）** — 每次只做一个 Milestone（先 M1: T1–T8），里程碑集成验收后再开下一阶段  
2. **Inline Execution** — 本会话内按里程碑推进并设检查点  

是否确认计划并开始 **Milestone 1**？
