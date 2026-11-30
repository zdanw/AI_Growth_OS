# AI Growth OS — 统一数据层（第一期）设计规格

**日期：** 2026-11-30  
**状态：** 待用户审阅（已按评审意见修订）  
**范围：** 子项目 A — 数据基础层 / Website Business Intelligence（非完整 Growth OS）  
**修订说明：** 相对初稿，修正 Google API 能力边界、转化价值模型、URL Identity、数据完整性状态、数据健康检查，并将主交付物定义为网站商业情报面板。

## 1. 背景与目标

`计划.md` 将四篇 SEO 原文整理为 AI Growth OS。完整系统过大，拆为可独立交付的子项目。第一期只建设**统一数据层**，产品形态是 **Website Business Intelligence（网站商业情报面板）**：让运营者与后续 AI 准确知道站点有哪些页面、流量与转化如何、哪些页面最值得优化。

后续顺序（本规格不实现，仅锁定接口约定）：

1. 数据基础层（本期）
2. SEO 诊断引擎（第二期）
3. AI SEO 员工（第三期）
4. GEO / AI 搜索可见度（第四期）
5. 自动化增长系统

### 1.1 已确认且保留的决策

| 决策点 | 选择 |
| --- | --- |
| 数据进入方式 | Google API 自动同步（非完全依赖 CSV） |
| 数据源组合 | GSC Performance + GA4 + 站内爬虫 + 业务资料 |
| 站点模型 | 多站点，单管理员 |
| 读写边界 | 数据只读；AI / 系统不直接修改目标网站 |
| 技术路线 | FastAPI + PostgreSQL + React + Redis + Worker（ARQ） |
| 产品形态 | 管理界面 + API（第一期 API 主要服务前端，路径预留给后续引擎） |

### 1.2 第一期主交付物

不是「一张 SEO 数据表」，而是每天可打开的工作台：**Website Intelligence**。

核心能力：连接真实站点数据后，展示经营摘要、按商业价值排序的页面清单、数据源健康状态与任务日志。

### 1.3 成功标准（P0 全部满足即验收通过）

1. 管理员可管理多个站点，完成 Google OAuth，绑定 GSC 属性与 GA4 property。
2. 可手动触发 GSC Performance 同步、GA4 同步、站内爬虫，并查看任务状态、数据完整性状态与失败原因。
3. 可为每个站点配置业务资料、转化事件类型与价值、Money Pages。
4. Dashboard + Pages 可展示：自然搜索点击、**实际转化价值**（与估算分列）、有转化页面数、流量空转页面数，以及页面商业价值排名。
5. 数据健康卡片可见：GSC/GA4/爬虫状态、最近可用日期、URL 匹配问题、转化与 Money Pages 配置情况。
6. 本地通过 Docker Compose 一键启动全套服务。

### 1.4 范围优先级

| 优先级 | 功能 | 第一期 |
| --- | --- | --- |
| P0 | 多站点、Google OAuth、GSC Search Analytics 同步 | 必须 |
| P0 | GA4 同步、转化事件与价值类型配置 | 必须 |
| P0 | 站内爬虫、URL Identity / 规范化、内链统计 | 必须 |
| P0 | 业务资料、Money Pages | 必须 |
| P0 | 页面商业价值排序（真实价值与估算分列） | 必须 |
| P0 | 数据健康卡片、Sync/Crawl 任务状态与完整性 | 必须 |
| P0 | 五页工作台：Dashboard / Pages / Data Sources / Business Profile / Sync Jobs | 必须 |
| P1 | URL Inspection（对 Money Pages / 高价值页有限检查） | 建议 |
| P1 | Sitemap 列表同步 | 建议 |
| P1 | 页面价值表 CSV 导出 | 建议 |
| P2 | 完整外链分析、GEO、SEO 30 Moves、内容生成 | 不做 |

### 1.5 明确不做（第一期）

- 将完整 Indexing Coverage Report、GSC Links Report 作为验收依赖（Google 无对等完整报告 API）
- 外链竞争力分析、GEO 监控、SEO 诊断结论、内容生成与自动发布
- 多租户 / 多用户权限
- 强制每日定时同步（架构预留 cron；第一期以手动触发验收）
- 面向 Agent 的独立产品化鉴权体系（内部 REST 先给前端与后续引擎复用）

## 2. 架构

```
[React 管理前端 — Website Intelligence]
        │ HTTP/JSON + JWT
        ▼
[FastAPI /api/v1]
   ├── Auth（单管理员）
   ├── Sites（多站点）
   ├── Google Connectors（GSC / GA4 OAuth，只读）
   ├── Sync Jobs（GSC Performance / GA4 / 可选 Sitemap·URL Inspection）
   ├── Crawl Jobs（站内爬虫 → 内链与页面字段）
   ├── URL Identity（原始 / 规范化 / canonical / 重定向 / 未匹配）
   ├── Business Profile / Conversion Values / Money Pages
   ├── Page Value Ranking（真实价值 vs 估算分列）
   └── Data Health
        │
        ├── PostgreSQL
        └── Redis + Worker（ARQ）
```

### 2.1 组件职责

| 组件 | 职责 |
| --- | --- |
| `web` | Website Intelligence 五页工作台 |
| `api` | 鉴权、CRUD、触发任务、健康与排序查询 |
| `worker` | 拉 Google 数据、爬虫、写库、重算价值快照 |
| `postgres` | 持久化 |
| `redis` | 任务队列 |

### 2.2 核心原则

- 数字只来自已同步数据或爬虫结果；缺失时标明原因，禁止编造行业均值。
- **实际转化价值**与**估算价值**分列展示；估算不得混入「真实收入排行」。
- 价值排序优先于纯流量排序，但流量空转单独成组。
- 本系统对目标网站与 CMS **只读**。
- Google OAuth 仅只读 scope。
- 不完整数据必须可见（完整性状态 + 健康卡片），禁止「同步成功」掩盖缺口。

## 3. Google 数据源边界（修订重点）

| 数据 | 第一期来源 | 说明 |
| --- | --- | --- |
| Search Performance（page / query / query×page） | GSC Search Analytics API | P0 |
| URL 索引状态（有限） | URL Inspection API，仅对 Money Pages 与高价值页抽样 | P1 |
| Sitemap | GSC Sitemaps API | P1 |
| Indexing Coverage 完整「为何未收录」报告 | **不作为第一期验收** | 无完整报告 API；后续可用人工导出补充通道（非 P0） |
| 内链 | 站内爬虫统计 | P0 |
| 外链 | **不纳入第一期** | 无完整 Links Report API；P2 再接第三方或人工导出 |

因此删除验收对 `GscIndexingIssue`（完整报告）与 `GscLinkSummary`（外链）的依赖。内链字段落在爬虫结果上；可选保留 `GscSitemap` 与 `UrlInspectionResult`（P1）。

## 4. 数据模型

### 4.1 核心实体

| 实体 | 关键字段 | 说明 |
| --- | --- | --- |
| `User` | email, password_hash | 单管理员；环境变量种子 |
| `Site` | domain, name, timezone, status, url_normalize_rules | 多站点 |
| `GoogleCredential` | site_id, refresh_token_enc, scopes, expiry | 加密存储 |
| `SiteGoogleBinding` | site_id, gsc_property_uri, ga4_property_id | 资源绑定 |
| `GscPageDaily` | site_id, date, raw_url, url_id, clicks, impressions, position | 页面日维 |
| `GscQueryDaily` | site_id, date, query, clicks, impressions, position | 查询日维 |
| `GscQueryPageDaily` | site_id, date, query, raw_url, url_id, clicks, impressions, position | 查询×页 |
| `GscSitemap` | site_id, path, last_submitted, last_downloaded, is_pending, errors | P1 |
| `UrlInspectionResult` | site_id, url_id, inspected_at, verdict, coverage_state, robots, rich_results | P1 |
| `Ga4LandingDaily` | site_id, date, raw_path, url_id, channel_group, sessions, key_events, event_name, event_count, conversion_value | 见 §4.3 |
| `CrawlJob` / `CrawlPage` | 状态；status_code, title, h1, word_count, canonical_raw, redirect_to_raw, internal_link_count_in, internal_link_count_out, error | 内链由爬虫产生 |
| `UrlIdentity` | site_id, raw_url, normalized_url, canonical_url_id, redirect_to_url_id, first_seen_source, match_status | 见 §4.2 |
| `UrlMatchIssue` | site_id, source (gsc\|ga4\|crawl), raw_value, reason, created_at | 未匹配列表，不丢弃 |
| `BusinessProfile` | offer, audience, regions, brand_name, competitors, buyer_questions | 业务说明 |
| `ConversionDefinition` | site_id, event_name, kind (purchase\|lead\|other), value_mode (ga4\|fixed\|none), fixed_value, assumed_cvr nullable | 转化类型 |
| `MoneyPage` | site_id, url_id 或 raw_url, label | 5–20 个转化页 |
| `SyncJob` | site_id, kind, status, completeness, window_start, window_end, data_fresh_through, error, stats_json | 见 §6 |
| `PageValueSnapshot` / `PageValueRow` | 快照元数据 + 行：真实价值、估算价值、渠道口径、分组 | 见 §5 |
| `DataHealthSnapshot` | site_id, computed_at, payload_json | 健康卡片缓存 |

### 4.2 URL Identity 层

关联 GSC（常为完整 URL）与 GA4 Landing Page（常为 path + 可能带参数）时，必须经过 Identity 层，禁止裸字符串直接 join。

规则：

1. **永久保留** `raw_url` / `raw_path`（来源原文）。
2. 生成 `normalized_url`：统一 scheme/host（按站点首选域）、小写 host、去默认端口、去 tracking 参数（`utm_*`、`gclid` 等可配置列表）、尾斜杠策略按站点配置、path 大小写策略按站点配置（默认保留 path 大小写）。
3. 爬虫写入 `canonical_raw`；解析后挂 `canonical_url_id`。
4. 3xx 记录 `redirect_to_raw` → `redirect_to_url_id`。
5. join 失败写入 `UrlMatchIssue`，进入「未匹配」列表，**不丢弃原始指标行**（`url_id` 可空，待人工或后续规则修复）。

### 4.3 GA4 渠道口径

落地页转化**不全是** Google 自然搜索。每日行至少区分：

| 口径 | 含义 | 用途 |
| --- | --- | --- |
| `all` | 全渠道 | 「页面整体商业价值」 |
| `organic` | Organic Search（Session default channel group） | 「自然搜索商业价值」 |
| `google_organic` | 在维度可用时进一步限定 Google | 可选增强；不可用则健康卡片标明 |

Pages / Dashboard 默认展示可切换：**全渠道价值** vs **自然搜索价值**。GSC 点击始终来自 Google 搜索表现，与 GA4 口径并排，不混为一谈。

## 5. 页面商业价值模型（修订重点）

窗口：界面可选 **28** 或 **90** 天（默认 28 用于 Dashboard 摘要，Pages 默认 90，均可切换）。

### 5.1 转化类型

| 类型 `kind` | 示例 | 价值 |
| --- | --- | --- |
| `purchase` | 完成购买 | 优先 GA4 `purchase` / 收入类 conversion value |
| `lead` | 表单、预约演示 | `event_count × fixed_value`（站点配置线索价值） |
| `other` | 注册、下载、试用 | `fixed_value` 或 `value_mode=none`（只计数、不计收入） |

每个站点配置若干 `ConversionDefinition`（事件名 + kind + value_mode）。**禁止**用单一站点 AOV 乘以所有转化次数。

### 5.2 价值字段（分列，禁止混排）

对每个 `UrlIdentity`（在选定渠道口径下）：

- `realized_value`：仅来自 GA4 实际收入或已配置的 lead fixed_value × 次数；`other` 且 `none` 不计入。
- `estimated_value`：仅在用户显式启用估算且配置了 `assumed_cvr`（可空=未知）时计算；例如 Money Page 有点击无转化时 `clicks × reference_value × assumed_cvr`。`assumed_cvr` **无全局默认 2%**；未配置则为「未知」，不生成估算。
- `key_event_count`、`purchase_count`、`lead_count` 分列。

**排行规则：**

1. 主榜「实际转化价值」只按 `realized_value` 降序；`estimated_value` 不得抬高主榜名次。
2. 估算值在独立列显示，并打「估算」标记。
3. Money Pages 可置顶标记，但仍按实际价值排序（无实际价值则为 0，不靠估算插队）。
4. **流量空转**：GSC 点击高（默认 ≥ 站点页点击中位数）且选定口径下关键转化为 0。
5. 品牌词：含 `brand_name` 的 query 不进入站点级 CTR/位置均值；页面流量行仍可保留，报告注明口径。

每次计算写入 `PageValueSnapshot` + `PageValueRow`。

## 6. 同步完整性与任务状态

`SyncJob.status` 与 `completeness` 分离：

| completeness / 展示状态 | 含义 |
| --- | --- |
| `complete` | 本窗口预期切片已拉完，无已知截断 |
| `partial` | 成功返回但可能缺行（配额、API 行数限制、query×page 截断等） |
| `delayed` | Google 数据尚未更新到预期日（freshness 落后） |
| `failed` | 任务失败 |
| `stale` | 上次成功同步超过站点配置的过期阈值（如 36h） |

UI 与 API 必须暴露：最后同步时间、数据覆盖起止日、`completeness`、GA4 是否已配置转化事件、未匹配 URL 数、本快照是否含估算列。

GSC query×page：按日增量；若触发行数/配额限制，标记 `partial` 并在 `stats_json` 记录截断原因，不得伪装 `complete`。

## 7. 数据健康检查（P0）

`GET /sites/{id}/data-health` 与 Dashboard 卡片展示至少：

- GSC 是否已连接；最近成功同步时间；`data_fresh_through`；completeness
- GA4 是否已连接；最近成功同步；是否已配置 ≥1 个 ConversionDefinition
- 爬虫最近任务状态与成功率（成功页 / 尝试页）
- `UrlMatchIssue` 未解决数量
- Money Pages 是否已配置
- （P1）URL Inspection 最近抽样结果摘要

健康检查不替代诊断引擎；只回答：「数据是否够第二期 AI 使用？」

## 8. 同步与爬虫行为

### 8.1 GSC（P0）

`SyncJob(kind=gsc_performance)`：Search Analytics 按日拉取 page、query、query×page（默认窗口 90 天，可配）。

P1：`gsc_sitemaps`；`url_inspection`（仅 Money Pages + 实际价值 Top N）。

### 8.2 GA4（P0）

`SyncJob(kind=ga4)`：landing page + date + channel 口径；sessions；按已配置事件拉取 key event 次数与 value。

### 8.3 爬虫（P0）

BFS；默认 `max_urls=500`（可至 2000）；遵守 robots；解析 HTML 字段与出链；聚合入链数；写 UrlIdentity / 重定向 / canonical；执行在 worker。

### 8.4 OAuth 与安全

授权码流程；refresh token 加密；只读 scope；过期则 job `failed` + 重新授权；管理 API 需登录；CORS 限制前端源。

## 9. API 设计

前缀：`/api/v1`

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | `/auth/login` | 登录 |
| CRUD | `/sites` | 多站点 |
| GET | `/sites/{id}/google/oauth/start` | OAuth |
| GET | `/google/oauth/callback` | 回调 |
| PUT | `/sites/{id}/google/binding` | 绑定 GSC/GA4 |
| POST | `/sites/{id}/sync` | `{ "kind": "gsc_performance" \| "ga4" \| "gsc_sitemaps" \| "url_inspection" }` |
| GET | `/sites/{id}/sync/jobs/{job_id}` | 任务状态与 completeness |
| POST/GET | `/sites/{id}/crawl` · `/crawl/jobs/{job_id}` | 爬虫 |
| GET/PUT | `/sites/{id}/business-profile` | 业务资料 |
| GET/PUT | `/sites/{id}/conversion-definitions` | 转化定义 |
| GET/PUT | `/sites/{id}/money-pages` | Money Pages |
| GET | `/sites/{id}/url-match-issues` | 未匹配列表 |
| GET | `/sites/{id}/page-values` | `window_days`、`channel=all\|organic\|google_organic` |
| GET | `/sites/{id}/dashboard` | 摘要 KPI |
| GET | `/sites/{id}/data-health` | 健康卡片 |
| GET | `/health` | 基础设施探活 |

错误体：`{ "error": { "code", "message", "details?" } }`。

## 10. 前端：Website Intelligence 五页

1. **Dashboard** — 自然搜索点击、实际转化价值、有转化页数、流量空转页数；数据健康摘要；窗口切换。
2. **Pages** — 页面商业价值排名（实际价值主榜 + 估算列）；Money Page / 空转标记；渠道口径切换。
3. **Data Sources** — GSC/GA4 连接与绑定、转化事件配置入口、爬虫配置。
4. **Business Profile** — 业务资料、Money Pages、线索价值等。
5. **Sync Jobs** — 同步/爬虫任务、completeness、错误日志。

另需：登录页、站点列表/新建。第一期**不**展示 SEO 建议、AI 写作或自动修复。

## 11. 错误处理

| 场景 | 行为 |
| --- | --- |
| Token 过期 | `failed` + 重新授权 |
| 429 / 配额 | 退避；最终 `failed` 或成功但 `partial` |
| GA4 未配转化 | 同步可成功；健康卡片告警；价值主榜为空或仅流量 |
| 未配 Money Pages | 可看流量与已实现价值；健康卡片提示 |
| URL 无法 join | 进未匹配列表；原始行保留 |
| 爬虫单页失败 | 记 error，任务继续 |
| 启用估算但未设 assumed_cvr | 估算列为空（未知），不填默认 2% |

## 12. 测试计划

| 类型 | 覆盖 |
| --- | --- |
| 单元 | URL Identity 规范化、品牌词过滤、转化分类型价值、真实/估算分列、completeness 判定 |
| API | 鉴权、站点 CRUD、dashboard/page-values/data-health 夹具断言 |
| Worker | mock GSC/GA4；爬虫夹具站；截断时标记 partial |
| 手工 | 真实 Google 账号走完 P0 验收 |

## 13. 本地运行

```text
docker compose up --build
```

服务：`api`、`worker`、`web`、`postgres`、`redis`。  
环境变量：`DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`CREDENTIAL_ENCRYPT_KEY`、`GOOGLE_CLIENT_ID`、`GOOGLE_CLIENT_SECRET`、`ADMIN_EMAIL`、`ADMIN_PASSWORD`、`WEB_ORIGIN`。

## 14. 与第二期的接口约定

第二期 **SEO Diagnostic Engine** 只读本层数据，输出带数据依据的待审任务清单（下降页、有展示无点击、有流量无转化、关键词内耗、内链不足等），**不**直接改站。第一期保证 `page-values`、`data-health`、GSC/GA4 日表、UrlIdentity、爬虫内链字段路径稳定。

第三期再让 Agent 执行任务；第四期 GEO。

## 15. 风险与缓解

| 风险 | 缓解 |
| --- | --- |
| 误用 Indexing/Links API 预期 | 本规格明确移出 P0；P1 仅 URL Inspection + Sitemap |
| 估算污染收入决策 | 主榜只用 realized_value；估算分列且默认关闭直至配置 CVR |
| GSC/GA4 URL 对不齐 | UrlIdentity + 未匹配队列 |
| query×page 配额与截断 | partial 状态 + stats；可降级少拉维度 |
| 把全渠道转化当成 SEO 转化 | 渠道口径切换 + Dashboard 文案标明 |

## 16. 验收清单（P0）

- [ ] Compose 启动后可登录；可管理 ≥2 站点  
- [ ] Google 授权并绑定 GSC + GA4  
- [ ] GSC Performance、GA4 同步可完成，任务展示 completeness / 覆盖日期  
- [ ] 爬虫完成，页面有内链统计；存在未匹配时列表可见而非静默丢弃  
- [ ] 已配置 ConversionDefinition（至少一类）与 ≥1 Money Page、Business Profile  
- [ ] Dashboard 展示摘要 KPI + 数据健康卡片  
- [ ] Pages 主榜按实际转化价值排序；估算列不抬升主榜；流量空转可辨  
- [ ] 可切换全渠道 vs 自然搜索价值口径  
- [ ] 缺少转化配置或数据 partial/stale 时有明确提示  

P1（建议，不阻塞第一期关闭）：URL Inspection 抽样、Sitemap 同步、CSV 导出。
