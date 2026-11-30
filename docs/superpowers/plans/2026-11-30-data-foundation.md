# Website Intelligence（统一数据层）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 交付 AI Growth OS 第一期 Website Intelligence：多站点接入 GSC/GA4、安全爬虫、业务配置，并产出带版本与完整性标记的 Landing Page Value 主榜与五页工作台。

**Architecture:** FastAPI API + ARQ Worker + PostgreSQL + Redis；React 管理前端。同步与爬虫异步入队；价值计算写入不可变 `PageValueSnapshot`；前端只读 REST。

**Tech Stack:** Python 3.12、FastAPI、SQLAlchemy 2 + Alembic、Pydantic v2、ARQ、httpx、PostgreSQL 16、Redis 7、React 18 + Vite + TypeScript、Docker Compose。

**Spec:** `docs/superpowers/specs/2026-11-30-data-foundation-design.md`（第四轮）

## Global Constraints

- 归因文案：Landing Page Value = 会话入口价值；禁止「页面直接收入」。
- 主榜只按 `landing_page_realized_value` 且 `is_rankable=true`；估算不得混入。
- 无全局默认 2% CVR；`assumed_cvr` 未配置则不估算。
- 日期为 `Site.timezone` 的 `YYYY-MM-DD`；未覆盖日 ≠ 业务零。
- 币种：`ConversionDefinition.value_currency` 必须等于 `Site.currency` 否则拒存；GA4 属性币种不一致的收入贡献不进 realized。
- raw URL 指标永不因 normalize 被删除；`relation_conflict` 不自动合并。
- 爬虫默认：超时 10s、并发 2、体 2MB、500–2000 URL；DNS 解析后二次校验 IP。
- Disconnect 删本地 token；Revoke 另调 Google；Revoke 失败也不得恢复 token。
- 日志禁止 token / Authorization / OAuth code。
- 第一期不做：AI Chat、SEO 建议、外链、汇率、完整 Indexing/Links 报告。
- TDD：每个行为先写失败测试再实现；小步提交。

---

## 文件结构（锁定）

```
apps/
  api/                          # FastAPI
    app/
      main.py
      config.py
      db.py
      security/
        passwords.py
        jwt.py
        token_crypto.py
      models/                   # SQLAlchemy models（按域拆分）
        user.py
        site.py
        google.py
        gsc.py
        ga4.py
        crawl.py
        url.py
        business.py
        sync.py
        value.py
        coverage.py
        audit.py
      schemas/                  # Pydantic
      api/
        deps.py
        routes_auth.py
        routes_sites.py
        routes_google.py
        routes_sync.py
        routes_crawl.py
        routes_business.py
        routes_urls.py
        routes_values.py
        routes_health.py
      services/
        url_identity.py
        url_relations.py
        conversions.py
        page_value.py
        coverage.py
        data_health.py
        google_oauth.py
        google_gsc.py
        google_ga4.py
        crawl_safe.py
        sync_lock.py
      workers/
        settings.py
        tasks_sync.py
        tasks_crawl.py
        tasks_value.py
    alembic/
    tests/
  web/                          # React + Vite
    src/
      api/client.ts
      pages/
        Login.tsx
        Sites.tsx
        Dashboard.tsx
        Pages.tsx
        DataSources.tsx
        BusinessProfile.tsx
        SyncJobs.tsx
      components/
docker-compose.yml
.env.example
README.md
```

---

### Task 1: 仓库脚手架与 Compose

**Files:**
- Create: `docker-compose.yml`, `.env.example`, `apps/api/pyproject.toml`, `apps/api/app/main.py`, `apps/api/app/config.py`, `apps/api/app/db.py`, `apps/web/package.json`, `apps/web/vite.config.ts`, `apps/web/src/main.tsx`, `README.md`
- Test: `apps/api/tests/test_health.py`

**Interfaces:**
- Produces: `Settings` from env；`get_engine()` / `get_session()`；`GET /health` → `{ "status": "ok" }`；compose 服务名 `api|worker|web|postgres|redis`

- [ ] **Step 1: 写失败的 health 测试**

```python
# apps/api/tests/test_health.py
from fastapi.testclient import TestClient
from app.main import app

def test_health_ok():
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
```

- [ ] **Step 2: 运行确认失败**

Run: `cd apps/api && pytest tests/test_health.py -v`  
Expected: FAIL（模块/路由不存在）

- [ ] **Step 3: 最小实现**

```python
# apps/api/app/config.py
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://seo:seo@localhost:5432/seo"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "dev-secret"
    credential_encrypt_key: str = "0" * 64  # 32-byte hex for Fernet derivation in later task
    google_client_id: str = ""
    google_client_secret: str = ""
    admin_email: str = "admin@example.com"
    admin_password: str = "changeme"
    web_origin: str = "http://localhost:5173"
    class Config:
        env_file = ".env"

# apps/api/app/main.py
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import Settings

settings = Settings()
app = FastAPI(title="Website Intelligence API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.web_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
def health():
    return {"status": "ok"}
```

`docker-compose.yml` 定义 `postgres`、`redis`、`api`、`worker`、`web`；`README.md` 写 `docker compose up --build` 与环境变量列表（与规格一致）。

- [ ] **Step 4: 测试通过**

Run: `pytest apps/api/tests/test_health.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add docker-compose.yml .env.example apps README.md
git commit -m "chore: scaffold API, web, and docker compose"
```

---

### Task 2: 核心 ORM 模型与 Alembic 迁移

**Files:**
- Create: `apps/api/app/models/*.py`, `apps/api/alembic/*`, `apps/api/tests/test_models_smoke.py`
- Modify: `apps/api/app/db.py`

**Interfaces:**
- Produces: 表 `users`, `sites`, `google_credentials`, `site_google_bindings`, `gsc_page_daily`, `gsc_query_daily`, `gsc_query_page_daily`, `ga4_landing_daily`, `ga4_landing_event_raw`（去重明细可选表）, `source_date_coverage`, `url_identities`, `url_relations`, `url_match_issues`, `business_profiles`, `conversion_definitions`, `money_pages`, `data_versions`, `site_config_versions`, `sync_jobs`, `crawl_jobs`, `crawl_pages`, `page_value_snapshots`, `page_value_rows`, `audit_events`
- `Site`: `timezone: str`, `currency: str`, `allowed_hosts: list[str]`, `identity_rules_version: str`
- `ConversionDefinition`: `counting_mode`, `deduplication_key`, `value_source`, `value_currency`, `fixed_value`, `assumed_cvr`, `kind`, `event_name`
- `PageValueRow`: `landing_page_realized_value`, `landing_page_estimated_value`, `landing_page_conversion_count`, `value_status`, `is_rankable`, `data_completeness`, `attribution`, `currency`

- [ ] **Step 1: 写失败的唯一约束测试**

```python
# apps/api/tests/test_models_smoke.py
import pytest
from sqlalchemy.exc import IntegrityError
from app.models.gsc import GscPageDaily

def test_gsc_page_daily_unique(session, site):
    row = GscPageDaily(site_id=site.id, date="2026-01-01", raw_url="https://ex.com/", clicks=1, impressions=10, position=5.0)
    session.add(row)
    session.commit()
    session.add(GscPageDaily(site_id=site.id, date="2026-01-01", raw_url="https://ex.com/", clicks=2, impressions=20, position=4.0))
    with pytest.raises(IntegrityError):
        session.commit()
```

（fixture `session`/`site` 在 `conftest.py` 中用测试库创建。）

- [ ] **Step 2: 运行确认失败**

Run: `pytest apps/api/tests/test_models_smoke.py -v`  
Expected: FAIL

- [ ] **Step 3: 实现模型与迁移**

为各域建 SQLAlchemy 模型；`GscPageDaily` UniqueConstraint `(site_id, date, raw_url)`；`Ga4LandingDaily` UniqueConstraint `(site_id, date, raw_path, channel_group, event_name)`；`SourceDateCoverage` UniqueConstraint `(site_id, source, date)`。跑 `alembic revision --autogenerate` 并 upgrade。

- [ ] **Step 4: 测试通过**

Run: `pytest apps/api/tests/test_models_smoke.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/models apps/api/alembic apps/api/tests
git commit -m "feat: add core ORM models and initial migration"
```

---

### Task 3: 管理员认证

**Files:**
- Create: `apps/api/app/security/passwords.py`, `jwt.py`, `apps/api/app/api/routes_auth.py`, `apps/api/app/api/deps.py`, `apps/api/tests/test_auth.py`
- Modify: `apps/api/app/main.py`（startup 种子管理员）

**Interfaces:**
- Produces: `POST /api/v1/auth/login` body `{email, password}` → `{access_token}`；`get_current_user` 依赖；未授权 → 401

- [ ] **Step 1: 写失败测试**

```python
def test_login_ok(client):
    r = client.post("/api/v1/auth/login", json={"email": "admin@example.com", "password": "changeme"})
    assert r.status_code == 200
    assert "access_token" in r.json()

def test_sites_unauthorized(client):
    assert client.get("/api/v1/sites").status_code == 401
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest apps/api/tests/test_auth.py -v`

- [ ] **Step 3: 实现 bcrypt 哈希、JWT、login 路由、启动时若无用户则创建 Settings 中的 admin**

- [ ] **Step 4: 测试通过**

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: add admin login and JWT auth"
```

---

### Task 4: Sites CRUD

**Files:**
- Create: `apps/api/app/api/routes_sites.py`, `apps/api/app/schemas/site.py`, `apps/api/tests/test_sites.py`

**Interfaces:**
- Consumes: `get_current_user`
- Produces: `GET/POST /api/v1/sites`；`GET/PATCH/DELETE /api/v1/sites/{id}`；创建体含 `domain`, `name`, `timezone`, `currency`, `allowed_hosts?`

- [ ] **Step 1: 写失败测试**

```python
def test_create_and_list_sites(auth_client):
    r = auth_client.post("/api/v1/sites", json={
        "domain": "example.com", "name": "Ex", "timezone": "Asia/Shanghai", "currency": "CNY"
    })
    assert r.status_code == 201
    assert r.json()["currency"] == "CNY"
    assert len(auth_client.get("/api/v1/sites").json()) >= 1
```

- [ ] **Step 2–4: 红→实现→绿**

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: add multi-site CRUD"
```

---

### Task 5: URL Identity 规范化

**Files:**
- Create: `apps/api/app/services/url_identity.py`, `apps/api/tests/test_url_identity.py`

**Interfaces:**
- Produces:
  - `normalize_url(raw: str, rules: NormalizeRules) -> str`
  - `upsert_identity(session, site_id, raw_url, source) -> UrlIdentity`（保留 raw，写 normalized；不删除历史）
  - `NormalizeRules`: `preferred_host`, `strip_tracking_params: list[str]`, `trailing_slash: Literal["keep","strip","add"]`

- [ ] **Step 1: 写失败测试**

```python
from app.services.url_identity import normalize_url, NormalizeRules

def test_strips_utm_and_lowercases_host():
    rules = NormalizeRules(preferred_host="www.example.com", strip_tracking_params=["utm_source","gclid"], trailing_slash="strip")
    assert normalize_url("https://Example.com/a/?utm_source=g", rules) == "https://www.example.com/a"
```

- [ ] **Step 2–4: 红→实现→绿**（含 http/https、默认端口、path 保留大小写）

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: add URL normalization and identity upsert"
```

---

### Task 6: URL 关系与冲突检测

**Files:**
- Create: `apps/api/app/services/url_relations.py`, `apps/api/tests/test_url_relations.py`

**Interfaces:**
- Produces:
  - `add_relation(session, from_id, to_id, type: Literal["same_normalized","canonical_of","redirects_to"]) -> UrlRelation`
  - `detect_conflicts(session, site_id) -> list[Conflict]`（环、canonical≠redirect 目标）
  - 冲突时设置相关 identity/组 `relation_conflict=True`；**不**自动选边合并

- [ ] **Step 1: 写失败测试**

```python
def test_canonical_redirect_mismatch_marks_conflict(session, site, id_a, id_b, id_c):
    add_relation(session, id_a, id_b, "canonical_of")
    add_relation(session, id_a, id_c, "redirects_to")
    conflicts = detect_conflicts(session, site.id)
    assert any(c.reason == "canonical_redirect_mismatch" for c in conflicts)
```

- [ ] **Step 2–4: 红→实现→绿**（含环检测）

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: detect URL relation conflicts without auto-merge"
```

---

### Task 7: Business Profile、ConversionDefinition、Money Pages

**Files:**
- Create: `apps/api/app/services/conversions.py`, `apps/api/app/api/routes_business.py`, `apps/api/tests/test_conversions.py`

**Interfaces:**
- Produces:
  - `PUT /api/v1/sites/{id}/business-profile`
  - `PUT /api/v1/sites/{id}/conversion-definitions`（整表替换或批量）
  - `PUT /api/v1/sites/{id}/money-pages`（含 `category`）
  - `validate_conversion_definition(site, defn) -> None`：若 `value_currency != site.currency` → `HTTP 422`
  - 保存成功时递增 `SiteConfigVersion`

- [ ] **Step 1: 写失败测试**

```python
def test_reject_fixed_value_currency_mismatch(auth_client, site_cny):
    r = auth_client.put(f"/api/v1/sites/{site_cny.id}/conversion-definitions", json=[{
        "event_name": "generate_lead", "kind": "lead", "value_source": "fixed",
        "fixed_value": 500, "value_currency": "USD", "counting_mode": "event_count"
    }])
    assert r.status_code == 422
```

- [ ] **Step 2–4: 红→实现→绿**

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: business profile, conversions, money pages with currency checks"
```

---

### Task 8: 凭证加密与 Google OAuth（含 state）

**Files:**
- Create: `apps/api/app/security/token_crypto.py`, `apps/api/app/services/google_oauth.py`, `apps/api/app/api/routes_google.py`, `apps/api/tests/test_token_crypto.py`, `apps/api/tests/test_oauth_state.py`

**Interfaces:**
- Produces: `encrypt_token(str)->str` / `decrypt_token(str)->str`；`GET /api/v1/sites/{id}/google/oauth/start` → redirect URL（含随机 `state` 存 Redis TTL 10m）；`GET /api/v1/google/oauth/callback` 校验 state 后存加密 refresh；只读 scopes：GSC + GA4；`PUT /api/v1/sites/{id}/google/binding` 写 property 与 `ga4_property_currency`

- [ ] **Step 1: 写失败测试**

```python
def test_encrypt_roundtrip():
    from app.security.token_crypto import encrypt_token, decrypt_token
    assert decrypt_token(encrypt_token("refresh-xyz")) == "refresh-xyz"

def test_oauth_callback_rejects_bad_state(client):
    r = client.get("/api/v1/google/oauth/callback", params={"code": "x", "state": "nope"})
    assert r.status_code == 400
```

- [ ] **Step 2–4: 红→实现→绿**（日志断言不出现 token 明文可用 `caplog`）

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: encrypt Google tokens and OAuth with state validation"
```

---

### Task 9: Sync 任务锁、幂等 UPSERT、SourceDateCoverage

**Files:**
- Create: `apps/api/app/services/sync_lock.py`, `apps/api/app/services/coverage.py`, `apps/api/app/api/routes_sync.py`, `apps/api/tests/test_sync_lock.py`, `apps/api/tests/test_coverage.py`

**Interfaces:**
- Produces:
  - `acquire_sync_lock(site_id, kind) -> SyncJob | raises ConflictError`
  - `upsert_gsc_page_daily(session, **row)` 同键替换不累加
  - `set_coverage(session, site_id, source, date, status, reason=None)`
  - `rankable_dates(session, site_id, start, end) -> set[date]` = GSC complete ∩ GA4 complete
  - `POST /api/v1/sites/{id}/sync` body `{kind, window_start?, window_end?}` → 409 若锁占用

- [ ] **Step 1: 写失败测试**

```python
def test_upsert_does_not_double(session, site):
    upsert_gsc_page_daily(session, site_id=site.id, date=date(2026,1,1), raw_url="https://ex.com/", clicks=1, impressions=10, position=3.0)
    upsert_gsc_page_daily(session, site_id=site.id, date=date(2026,1,1), raw_url="https://ex.com/", clicks=5, impressions=50, position=2.0)
    session.commit()
    assert session.query(GscPageDaily).filter_by(site_id=site.id).one().clicks == 5

def test_rankable_skips_gap_day(session, site):
    for d in range(1, 29):
        set_coverage(session, site.id, "gsc", date(2026,1,d), "complete")
        status = "partial" if d == 21 else "complete"
        set_coverage(session, site.id, "ga4", date(2026,1,d), status)
    days = rankable_dates(session, site.id, date(2026,1,1), date(2026,1,28))
    assert date(2026,1,21) not in days
    assert len(days) == 27
```

- [ ] **Step 2–4: 红→实现→绿**

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: sync locks, idempotent upserts, and per-day coverage"
```

---

### Task 10: GSC Performance Worker（可 mock）

**Files:**
- Create: `apps/api/app/services/google_gsc.py`, `apps/api/app/workers/tasks_sync.py`（gsc 部分）, `apps/api/tests/test_gsc_sync.py`

**Interfaces:**
- Consumes: lock、upsert、coverage、url_identity
- Produces: `run_gsc_performance_sync(job_id)` 拉 page/query/query×page；写 `DataVersion(source=gsc)`；截断 → coverage `partial` + `stats_json`；checkpoint 续传

- [ ] **Step 1: 用 mock 客户端写失败测试**

```python
def test_gsc_sync_marks_partial_on_truncation(session, site, monkeypatch):
    monkeypatch.setattr("app.services.google_gsc.fetch_pages", lambda *a, **k: (_ for _ in ()).throw(TruncatedError("row_limit")))
    # 或返回 truncated flag
    job = start_job(...)
    run_gsc_performance_sync(job.id)
    assert job_refreshed.completeness == "partial"
```

先实现可注入的 `GscClient` protocol；测试用 FakeGscClient。

- [ ] **Step 2–4: 红→实现→绿**

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: GSC performance sync worker with partial coverage"
```

---

### Task 11: GA4 Worker 与 unique 去重

**Files:**
- Create: `apps/api/app/services/google_ga4.py`, 扩展 `tasks_sync.py`, `apps/api/tests/test_ga4_dedupe.py`

**Interfaces:**
- Produces: `run_ga4_sync(job_id)`；读取 `ConversionDefinition`；`counting_mode=event_count` 用聚合；`unique_conversion_id` 必须拉带 `deduplication_key` 的明细；缺参或仅聚合 → 指标 `partial` 且 `unique_dedupe_claimed=false`；**次数与金额同一去重集合**；持久化 `ga4_property_currency`

- [ ] **Step 1: 写失败测试**

```python
def test_unique_same_id_counts_once():
    events = [
        {"raw_path": "/a", "event": "generate_lead", "dedupe": "T1", "value": 0},
        {"raw_path": "/a", "event": "generate_lead", "dedupe": "T1", "value": 0},
    ]
    count, value, status = aggregate_events(events, counting_mode="unique_conversion_id", value_source="fixed", fixed_value=500)
    assert count == 1 and value == 500 and status == "known"

def test_unique_missing_key_is_partial():
    events = [{"raw_path": "/a", "event": "generate_lead", "dedupe": None, "value": 0}]
    count, value, status = aggregate_events(events, counting_mode="unique_conversion_id", value_source="fixed", fixed_value=500)
    assert status == "partial"
```

- [ ] **Step 2–4: 红→实现→绿**

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: GA4 sync with unique conversion dedupe rules"
```

---

### Task 12: 安全爬虫 Worker

**Files:**
- Create: `apps/api/app/services/crawl_safe.py`, `apps/api/app/workers/tasks_crawl.py`, `apps/api/app/api/routes_crawl.py`, `apps/api/tests/test_crawl_ssrf.py`

**Interfaces:**
- Produces: `is_safe_url(url, allowed_hosts) -> bool`（解析 DNS 后检查**全部** IP）；`run_crawl(job_id)` BFS；默认 timeout=10、concurrency=2、max_body=2_000_000、max_urls=500（上限 2000）；写 `CrawlPage.skip_reason`；更新内链计数与 UrlRelation

- [ ] **Step 1: 写失败测试**

```python
def test_blocks_metadata_ip(monkeypatch):
    monkeypatch.setattr("app.services.crawl_safe.resolve_ips", lambda host: ["169.254.169.254"])
    assert is_safe_url("http://evil.example/", ["example.com"]) is False

def test_blocks_localhost():
    assert is_safe_url("http://127.0.0.1/", ["example.com"]) is False
```

- [ ] **Step 2–4: 红→实现→绿**（可用 `httpx` + 本地 pytest-httpserver 夹具站测成功抓取）

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: safe site crawler with DNS revalidation"
```

---

### Task 13: Landing Page Value 计算引擎与不可变快照

**Files:**
- Create: `apps/api/app/services/page_value.py`, `apps/api/app/workers/tasks_value.py`, `apps/api/tests/test_page_value.py`

**Interfaces:**
- Produces: `compute_page_values(session, site_id, window_start, window_end, channel) -> PageValueSnapshot`
  - 仅在 `rankable_dates` 上汇总确定性 realized
  - 分类型公式按规格 §6
  - GA4 币种 ≠ site.currency → 该收入贡献跳过并标 `currency_mismatch` / 行 `unknown|partial`
  - `relation_conflict` 组 `is_rankable=False`
  - 写入新 snapshot 行（不 update 旧行）；填充各 `*_version_id` + `composite_input_hash` + `calculation_version="lpv-v1"`
  - Row 必含 realized/estimated/count/value_status/is_rankable/data_completeness/attribution/currency

- [ ] **Step 1: 写失败测试**

```python
def test_estimated_does_not_outrank_realized(session, site_with_fixture_data):
    snap = compute_page_values(session, site.id, date(2026,1,1), date(2026,1,28), "organic")
    rankable = [r for r in snap.rows if r.is_rankable]
    values = [r.landing_page_realized_value for r in sorted(rankable, key=lambda r: -r.landing_page_realized_value)]
    assert values == sorted(values, reverse=True)
    assert all(r.attribution == "ga4_landing_page_session" for r in snap.rows)

def test_partial_not_ranked_as_zero(session, site_partial_page):
    snap = compute_page_values(...)
    partial = next(r for r in snap.rows if r.value_status == "partial")
    assert partial.is_rankable is False
```

- [ ] **Step 2–4: 红→实现→绿**

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: landing page value engine with immutable snapshots"
```

---

### Task 14: Dashboard、page-values、data-health API

**Files:**
- Create: `apps/api/app/services/data_health.py`, `apps/api/app/api/routes_values.py`, `apps/api/tests/test_values_api.py`

**Interfaces:**
- Produces:
  - `GET /api/v1/sites/{id}/page-values?window_days=28|90&channel=all|organic|google_organic`
  - `GET /api/v1/sites/{id}/dashboard?window_days=28`
  - `GET /api/v1/sites/{id}/data-health`
  - 响应含版本 id、currency、文案用字段名 `landing_page_*`；KPI 标签语义为会话入口价值

- [ ] **Step 1: 写失败测试**

```python
def test_page_values_schema(auth_client, site_with_snapshot):
    r = auth_client.get(f"/api/v1/sites/{site_with_snapshot.id}/page-values", params={"window_days": 28, "channel": "organic"})
    assert r.status_code == 200
    row = r.json()["rows"][0]
    for k in ["landing_page_realized_value", "landing_page_estimated_value", "landing_page_conversion_count", "value_status", "is_rankable", "attribution", "currency"]:
        assert k in row
```

- [ ] **Step 2–4: 红→实现→绿**

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: dashboard, page-values, and data-health APIs"
```

---

### Task 15: Disconnect / Revoke / 删除站点与审计

**Files:**
- Create: `apps/api/app/models/audit.py`（若未建）, 扩展 `routes_google.py` / `routes_sites.py`, `apps/api/tests/test_disconnect_revoke.py`

**Interfaces:**
- Produces:
  - `DELETE /api/v1/sites/{id}/google/connection?revoke=false|true`
  - Disconnect：删本地 token；`revoke=true` 时调用 Google revoke 并写 `revoke_status`；失败也保留 token 已删
  - `DELETE /api/v1/sites/{id}` 级联删；写 `audit_events`（保留 180 天策略在清理 job 注释/配置中写明）
  - README 注明备份物理保留 30 天

- [ ] **Step 1: 写失败测试**

```python
def test_disconnect_deletes_token_even_if_revoke_fails(auth_client, site_with_token, monkeypatch):
    monkeypatch.setattr("app.services.google_oauth.revoke_token", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("google down")))
    r = auth_client.delete(f"/api/v1/sites/{site_with_token.id}/google/connection", params={"revoke": "true"})
    assert r.status_code == 200
    assert r.json()["revoke_status"] == "failed"
    assert session.get(GoogleCredential, ... ) is None
```

- [ ] **Step 2–4: 红→实现→绿**

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: disconnect, revoke, site delete, and audit events"
```

---

### Task 16: React 五页工作台

**Files:**
- Create: `apps/web/src/**` 路由与五页组件、`apps/web/src/api/client.ts`
- Modify: `apps/web/package.json`

**Interfaces:**
- Consumes: 全部 `/api/v1` 只读/配置端点
- Produces: 登录；站点列表；Dashboard（会话入口价值文案 + 健康卡片）；Pages（realized 主榜、estimated 列、partial 分区）；Data Sources（连接/绑定/Disconnect/Revoke）；Business Profile；Sync Jobs（completeness、coverage 摘要）
- **禁止** AI Chat / SEO 建议 UI

- [ ] **Step 1: 用 Vitest 测文案/排序辅助函数（若有）或 Playwright 最小烟测；至少 `client.ts` 类型与 Pages 排序纯函数测试**

```typescript
// apps/web/src/lib/ranking.test.ts
import { sortRankable } from "./ranking";
test("partial excluded from numeric rank", () => {
  const rows = [
    { id: "a", landing_page_realized_value: 100, is_rankable: true },
    { id: "c", landing_page_realized_value: 0, is_rankable: false, value_status: "partial" },
    { id: "b", landing_page_realized_value: 0, is_rankable: true },
  ];
  expect(sortRankable(rows).map(r => r.id)).toEqual(["a", "b"]);
});
```

- [ ] **Step 2–4: 红→实现页面→绿**；手动 `npm run dev` 对 stub API 或真实 api

- [ ] **Step 5: Commit**

```bash
git commit -m "feat: Website Intelligence five-page React console"
```

---

### Task 17: P0 验收夹具与 README 走查

**Files:**
- Create: `apps/api/tests/test_acceptance_p0.py`, `docs/ops/backup-retention.md`
- Modify: `README.md`（完整验收清单勾选说明）

**Interfaces:**
- Produces: 不依赖真实 Google 的端到端夹具（Fake GSC/GA4 + 本地 HTML 站）覆盖：双站点、同步幂等、coverage 缺口、价值分列、Disconnect、爬虫 SSRF 拒绝

- [ ] **Step 1: 写验收测试骨架并先失败**

- [ ] **Step 2–4: 补齐直至 PASS**

- [ ] **Step 5: Commit**

```bash
git commit -m "test: P0 acceptance fixtures and ops retention notes"
```

---

## P1 跟进（本计划不实现，列入下一计划）

- URL Inspection、Sitemap、CSV/站点导出  
- 快照 diff UI、同输入重复生成开关  
- URL 关系人工修复审计字段 UI  
- 时区变更「不重写历史」产品流程  
- OAuth 密钥轮换与 refresh 状态机增强  

---

## 计划自检（对照规格）

| 规格要点 | 任务 |
| --- | --- |
| 五页工作台 / 无 AI | T16 |
| GSC/GA4 同步、幂等、锁、partial | T9–T11 |
| SourceDateCoverage / rankable 缺口 | T9、T13 |
| 价值公式与 realized/estimated | T13–T14 |
| unique 去重与 partial | T11 |
| 币种 / GA4 property currency | T7、T11、T13 |
| URL identity / 冲突 | T5–T6 |
| 爬虫参数与 DNS 二次校验 | T12 |
| Disconnect vs Revoke / 删站 / 审计 | T15 |
| 快照多版本 ID 不可覆盖 | T13 |
| OAuth state / 加密 | T8 |
| 健康卡片 API | T14 |
| P1 蓝图 | 文末延期节 |

占位符扫描：无 TBD；接口名在任务间一致（`rankable_dates`、`compute_page_values`、`landing_page_realized_value`）。

---

**Plan complete and saved to `docs/superpowers/plans/2026-11-30-data-foundation.md`.**

**两种执行方式：**

1. **Subagent-Driven（推荐）** — 每任务新开子代理，任务间评审，迭代快  
2. **Inline Execution** — 本会话按 executing-plans 批量执行并设检查点  

选哪一种？
