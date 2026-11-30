# AI Growth OS — 统一数据层（第一期）设计规格

**日期：** 2026-11-30  
**状态：** 待用户审阅  
**范围：** 子项目 A — 数据基础层（非完整 Growth OS）

## 1. 背景与目标

`计划.md` 将四篇 SEO 原文整理为 AI Growth OS。完整系统过大，拆为可独立交付的子项目。第一期只建设**统一数据层**：接入真实站点数据，产出按商业价值排序的页面清单，为后续 SEO 诊断引擎与 AI 员工工作流提供同一数据源。

### 1.1 已确认决策

| 决策点 | 选择 |
| --- | --- |
| 子项目 | 数据基础层 |
| 数据进入方式 | Google API 自动同步（非纯 CSV） |
| 产品形态 | 管理界面 + API（第一期 API 主要服务前端，Agent 路径预留） |
| 站点模型 | 多站点，单管理员 |
| 数据源 | GSC + GA4 + 业务资料表单 + 站内爬虫 |
| 技术路线 | FastAPI + Postgres + React 管理台 + Redis 任务队列 |
| 第一期验收 | 连上 GSC/GA4、跑完爬虫、填完业务资料，界面可见「按商业价值排序的页面清单」 |

### 1.2 成功标准

满足以下条件即视为第一期完成：

1. 管理员可创建多个站点并完成 Google OAuth，绑定 GSC 属性与 GA4 property。
2. 可手动触发 GSC / GA4 同步与站内爬虫，并能查看任务状态与失败原因。
3. 可为每个站点填写业务资料与 Money Pages（转化页 + 客单价）。
4. 在页面价值排序屏看到：Money Page 标记、估算月价值、点击/展示/转化、高流量零转化（流量空转）分组。
5. 本地通过 Docker Compose 一键启动全套服务。

### 1.3 明确不做（第一期）

- SEO 30 moves 诊断引擎、内容生成、自动发布
- GEO / AI 提及监控、外链自动化
- 多租户 / 多用户权限
- 强制每日定时同步（架构预留，第一期以手动触发验收）
- 面向 Agent 的完整产品化 API 文档与鉴权体系（内部 REST 先给前端用）

## 2. 架构

```
[React 管理前端]
        │ HTTP/JSON + JWT
        ▼
[FastAPI /api/v1]
   ├── Auth（单管理员）
   ├── Sites（多站点）
   ├── Google Connectors（GSC / GA4 OAuth，只读）
   ├── Sync Jobs（GSC / GA4）
   ├── Crawl Jobs（站内爬虫）
   ├── Business Profile / Money Pages
   └── Page Value Ranking
        │
        ├── PostgreSQL（主数据与快照）
        └── Redis + Worker（ARQ：同步与爬虫）
```

### 2.1 组件职责

| 组件 | 职责 |
| --- | --- |
| `web` | React 管理台：站点、授权、同步/爬虫、业务资料、价值排序 |
| `api` | FastAPI：鉴权、CRUD、触发任务、查询排序结果 |
| `worker` | 消费队列：拉取 Google 数据、执行爬虫、写入 Postgres |
| `postgres` | 持久化站点、凭证、指标、爬虫结果、价值快照 |
| `redis` | 任务队列与短暂任务状态缓存 |

### 2.2 核心原则

- 数字只来自已同步数据或爬虫结果；缺失时标明原因，禁止编造行业均值。
- 价值排序优先于流量排序。
- 本系统对目标网站与 CMS **只读**；无发布、改站、写 Search Console 的能力。
- Google OAuth 仅申请只读 scope。

## 3. 数据模型

### 3.1 实体

| 实体 | 关键字段 | 说明 |
| --- | --- | --- |
| `User` | email, password_hash | 单管理员；种子账号由环境变量初始化 |
| `Site` | domain, name, timezone, status | 多站点 |
| `GoogleCredential` | site_id, refresh_token_enc, scopes, expiry | 按站点加密存储 |
| `SiteGoogleBinding` | site_id, gsc_property_uri, ga4_property_id | 绑定的 GSC / GA4 资源 |
| `GscPageDaily` | site_id, date, url, clicks, impressions, position | 页面日维度 |
| `GscQueryDaily` | site_id, date, query, clicks, impressions, position | 查询日维度 |
| `GscQueryPageDaily` | site_id, date, query, url, clicks, impressions, position | 查询×页面 |
| `GscIndexingIssue` | site_id, reason, url, synced_at | Indexing 导出摘要 |
| `GscLinkSummary` | site_id, url, external_links, internal_links | Links 摘要 |
| `Ga4LandingDaily` | site_id, date, url, sessions, conversions, conversion_value | 落地页转化 |
| `CrawlJob` | site_id, status, max_urls, started_at, finished_at, error | 爬虫任务 |
| `CrawlPage` | job_id, url, status_code, title, h1, word_count, canonical, indexable, internal_link_count, error | 页面抓取结果 |
| `BusinessProfile` | site_id, offer, audience, regions, brand_name, competitors(json), buyer_questions(json) | 业务说明 |
| `MoneyPage` | site_id, url, label, avg_order_value | 5–20 个转化页 |
| `SyncJob` | site_id, kind (gsc\|ga4), status, window_start, window_end, error | 同步任务 |
| `PageValueSnapshot` | site_id, computed_at, window_days | 一次计算的元数据 |
| `PageValueRow` | snapshot_id, url, group, clicks, impressions, conversions, estimated_value, is_money_page, is_estimate | 快照内每一行，供排序屏与后续引擎只读 |

URL 规范化：统一去除 tracking 参数、统一尾斜杠策略（按站点配置默认「保留 pathname 原样、小写 host」），GSC / GA4 / 爬虫 join 前先规范化。

### 3.2 页面商业价值公式

窗口：界面可选 **28** 或 **90** 天（默认 90）。

对每个规范化 URL：

1. `clicks`, `impressions`, `avg_position` ← GSC 窗口聚合（排除含品牌名的 query 后，再计算站点级均值类指标；页面行仍保留全部非品牌与品牌混合流量，但报告中的「站点平均」不含品牌词）。
2. `conversions`, `conversion_value` ← GA4 落地页窗口聚合。
3. 若 URL ∈ Money Pages：`avg_order_value` 取该 Money Page 配置；否则取站点 Money Pages 的中位数（若无任何 Money Page 则为空）。
4. 价值：
   - **有转化数据：** `estimated_value = conversions × avg_order_value`（若 GA4 已有 `conversion_value` 且 > 0，优先用 `conversion_value`）。
   - **无转化但有点击且为 Money Page：** `estimated_value = clicks × avg_order_value × assumed_cvr`，`assumed_cvr` 默认 `0.02`，UI 标记为「估算」。
   - **其他：** `estimated_value = null`，不参与「价值降序」主列表的虚高排序，进入「未估值」或「流量空转」分组。

排序与分组（主验收屏）：

1. **Money Pages**：置顶分组，组内按 `estimated_value` 降序。
2. **有真实转化的其他页**：按 `estimated_value` 降序。
3. **流量空转**：高点击（默认 clicks ≥ 站点页点击中位数）且 conversions = 0。
4. **未估值**：其余有展示/爬虫记录的页面。

每次计算写入 `PageValueSnapshot`，保证同一参数可复现。

## 4. 同步与爬虫

### 4.1 Google Search Console

手动触发 `SyncJob(kind=gsc)`：

- Performance：按日拉取 page、query、query+page（窗口与 UI 一致，首次默认同步最近 90 天）。
- Indexing：拉取「为何未被索引」原因列表与样例 URL（API 能力范围内；若某类不可用则任务日志记录缺口，不中止整次同步）。
- Links：Top linked pages（外部/内部）摘要。

### 4.2 Google Analytics 4

手动触发 `SyncJob(kind=ga4)`：

- 维度：landing page + date  
- 指标：sessions、关键转化事件次数、转化价值（若已配置）  
- 关键转化事件名在站点设置中配置（可多选）

### 4.3 站内爬虫

手动触发 `CrawlJob`：

- 从站点首页（或配置的 start_url）BFS  
- 默认 `max_urls=500`，可配至 2000  
- 仅解析 HTML：status、title、h1、word_count、canonical、indexable 启发式、站内出链数  
- 尊重 `robots.txt`；超时与非 HTML 记错误行，不中断任务  
- 执行在 worker 中，API 只负责任务创建与状态查询

### 4.4 OAuth 与安全

- 授权码流程；refresh token 使用应用级密钥加密后存库  
- Scope：GSC 与 GA4 只读  
- Token 过期：任务失败并提示重新授权，不静默降级为假数据  
- 管理 API 需登录；CORS 仅允许配置的前端源

## 5. API 设计

前缀：`/api/v1`

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | `/auth/login` | 管理员登录 |
| GET/POST | `/sites` | 列表 / 创建 |
| GET/PATCH/DELETE | `/sites/{id}` | 站点详情与更新 |
| GET | `/sites/{id}/google/oauth/start` | 开始 OAuth |
| GET | `/google/oauth/callback` | OAuth 回调 |
| PUT | `/sites/{id}/google/binding` | 绑定 GSC property / GA4 property |
| POST | `/sites/{id}/sync` | body: `{ "kind": "gsc" \| "ga4" }` |
| GET | `/sites/{id}/sync/jobs/{job_id}` | 同步任务状态 |
| POST | `/sites/{id}/crawl` | body: `{ "max_urls"?: number, "start_url"?: string }` |
| GET | `/sites/{id}/crawl/jobs/{job_id}` | 爬虫任务状态 |
| GET/PUT | `/sites/{id}/business-profile` | 业务资料 |
| GET/PUT | `/sites/{id}/money-pages` | Money Pages 列表替换/更新 |
| GET | `/sites/{id}/page-values?window_days=28\|90` | 价值排序（可触发或读取最新快照） |
| GET | `/health` | api / db / redis 探活 |

错误响应统一：`{ "error": { "code": string, "message": string, "details"?: object } }`。

## 6. 前端页面（第一期）

1. 登录  
2. 站点列表 / 新建  
3. 站点设置：Google 连接与资源绑定、GA4 转化事件名、爬虫上限  
4. 业务资料 + Money Pages 编辑  
5. 数据任务：触发同步/爬虫、任务列表与错误信息  
6. **页面价值排序**（主验收）：窗口切换、分组表、导出 CSV（可选加分项）

UI 以可用为先，不追求营销落地页视觉；表格与表单清晰即可。

## 7. 错误处理

| 场景 | 行为 |
| --- | --- |
| Google token 无效/过期 | Job `failed`；UI 显示「重新授权」 |
| API 429 / 配额 | 指数退避；超限后 `failed` 并写明原因 |
| GA4 无转化事件 | 同步成功；价值列标记「无转化数据」 |
| 未配置 Money Pages | 允许查看流量；价值页提示先配置 |
| 爬虫单页失败 | 记录该 URL error；任务继续 |
| 爬虫整体失败（如 DNS） | Job `failed` |

## 8. 测试计划

| 类型 | 覆盖 |
| --- | --- |
| 单元 | URL 规范化、品牌词过滤、价值公式、分组排序 |
| API | 登录鉴权、站点 CRUD、未授权 401、夹具数据下 `page-values` 顺序 |
| Worker | mock Google 响应写入日表；爬虫对本地静态夹具站点 |
| 手工 | 真实 Google 账号连一个试验站点走完验收清单 |

CI 默认跑单元 + API（Postgres/Redis 用 compose 或测试容器）；真实 Google E2E 不进 CI。

## 9. 本地运行

```text
docker compose up --build
```

服务：`api`、`worker`、`web`、`postgres`、`redis`。  
环境变量（示例名）：`DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`CREDENTIAL_ENCRYPT_KEY`、`GOOGLE_CLIENT_ID`、`GOOGLE_CLIENT_SECRET`、`ADMIN_EMAIL`、`ADMIN_PASSWORD`、`WEB_ORIGIN`。

## 10. 与后续子项目的接口约定

后续 SEO 诊断引擎应只读本层已落库的 GSC/GA4/爬虫/业务资料，不另建平行导入。第一期保持 `/api/v1/sites/{id}/...` 只读查询稳定，避免第二期大规模改路径。

## 11. 风险与缓解

| 风险 | 缓解 |
| --- | --- |
| GSC query×page 数据量大 | 按日增量同步；保留窗口上限 90 天；必要时只存 top N query×page |
| 爬虫对大站过慢/被封 | 默认 500 URL、限速、遵守 robots |
| OAuth 配置门槛 | 文档写明 Google Cloud 控制台步骤；无凭证时 UI 给出明确阻塞提示 |
| 转化价值不准 | 区分「真实转化价值」与「估算」，禁止把估算写成精确收入 |

## 12. 验收清单

- [ ] Compose 启动后可登录  
- [ ] 可创建 ≥2 个站点（第二站点可仅占位）  
- [ ] 完成 Google 授权并绑定 GSC + GA4  
- [ ] GSC、GA4 同步任务成功并有行数据  
- [ ] 爬虫任务完成并有 `CrawlPage` 行  
- [ ] 已保存 Business Profile 与 ≥1 个 Money Page  
- [ ] 页面价值排序屏按分组展示，Money Page 与流量空转可辨  
- [ ] 缺少转化或 Money Page 时有明确提示而非空白报错  
```
