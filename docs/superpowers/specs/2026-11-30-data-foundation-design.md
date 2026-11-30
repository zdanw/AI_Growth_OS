# AI Growth OS — 统一数据层（第一期）设计规格

**日期：** 2026-11-30  
**状态：** 待用户审阅（第二轮修订）  
**范围：** 子项目 A — 数据基础层 / Website Business Intelligence（非完整 Growth OS）  
**修订说明：**  
- 第一轮：Google API 能力边界、转化分型、URL Identity、完整性状态、健康检查、五页工作台。  
- 第二轮：指标归因命名、URL 关系不合并原始事实、计算版本可解释性、同步幂等/重跑/任务锁、爬虫安全边界、Money Page 业务分类。

## 1. 背景与目标

`计划.md` 将四篇 SEO 原文整理为 AI Growth OS。完整系统过大，拆为可独立交付的子项目。第一期只建设**统一数据层**，产品形态是 **Website Business Intelligence（网站商业情报工作台）**。

**第一期核心输出：** 一个可信的页面商业价值数据库。后续诊断、AI Agent 与 GEO 均从此读取，不另建平行事实源。

### 1.1 阶段边界（锁定，不在本期改变）

| 阶段 | 名称 | 目标 |
| --- | --- | --- |
| 1 | Website Intelligence | 数据收集、关联、算准、标明完整性 |
| 2 | SEO Diagnostic Engine | 发现问题、分析原因、按商业价值排序、生成可审查任务 |
| 3 | AI SEO Employee | 执行研究/分析/内容/监控；重要操作需权限与审核 |
| 4 | GEO / AI Visibility | AI 搜索提及、引用、竞品与内容缺口 |
| 5 | Automated Growth System | 数据→诊断→执行→监控闭环 |

第一期**不**加入 AI Chat、AI Agent 或 SEO 建议。先保证数据正确。

### 1.2 已确认且保留的决策

| 决策点 | 选择 |
| --- | --- |
| 数据进入方式 | Google API 自动同步（非完全依赖 CSV） |
| 数据源组合 | GSC Performance + GA4 + 站内爬虫 + 业务资料 |
| 站点模型 | 多站点，单管理员 |
| 读写边界 | 数据只读；系统不直接修改目标网站 |
| 技术路线 | FastAPI + PostgreSQL + React + Redis + Worker（ARQ） |
| 产品形态 | 五页工作台 + API（API 服务前端，路径预留给后续引擎） |
| 工作台页数 | 固定五页，不继续加页 |

### 1.3 主交付物：Website Intelligence 五页

1. **Dashboard** — 流量、Landing Page Value、数据健康  
2. **Pages** — 页面商业价值排名（口径见 §5）  
3. **Data Sources** — GSC、GA4、Crawler 连接与配置  
4. **Business Profile** — 业务资料、转化定义、Money Pages  
5. **Sync Jobs** — 同步/爬虫任务、完整性、失败原因  

另需登录与站点列表；不算作「工作台加页」。

### 1.4 成功标准（P0）

1. 多站点 + Google OAuth + 绑定 GSC / GA4。  
2. 可手动触发并查看 GSC Performance、GA4、爬虫任务；含 completeness 与错误原因。  
3. 可配置业务资料、ConversionDefinition、带分类的 Money Pages。  
4. Dashboard / Pages 展示 GSC 表现与 **Landing Page Value**（实际 vs 估算分列），文案不称为「页面直接创造的收入」。  
5. 数据健康卡片可用；URL 未匹配可见。  
6. 同步幂等、可重跑、同站点同类型任务锁生效；价值快照带版本字段可追溯。  
7. 爬虫具备超时、并发、体积、域名白名单与 SSRF 防护。  
8. Docker Compose 一键启动。

### 1.5 范围优先级

| 优先级 | 功能 | 第一期 |
| --- | --- | --- |
| P0 | 多站点、OAuth、GSC Search Analytics | 必须 |
| P0 | GA4 同步、转化定义、渠道口径 | 必须 |
| P0 | 爬虫（含安全限制）、URL Identity 与关系、内链 | 必须 |
| P0 | 业务资料、Money Pages（含 category） | 必须 |
| P0 | Landing Page Value 排名 + 版本化快照 | 必须 |
| P0 | 同步幂等 / 重跑 / 任务锁 + 完整性状态 | 必须 |
| P0 | 数据健康 + 五页工作台 | 必须 |
| P1 | URL Inspection、Sitemap、CSV 导出 | 建议 |
| P2 | 外链、GEO、30 Moves、内容生成、AI Chat | 不做 |

### 1.6 明确不做（第一期）

- Indexing Coverage / Links 完整报告作为验收依赖  
- 外链分析、GEO、SEO 诊断结论、内容生成、自动发布、AI Chat/Agent  
- 多租户；强制每日定时同步（可预留 cron）  
- 将 Landing Page 归因价值表述为「该页直接促成的全部收入」

## 2. 架构

```
[React — Website Intelligence 五页]
        │ HTTP/JSON + JWT
        ▼
[FastAPI /api/v1]
   ├── Auth / Sites
   ├── Google Connectors（只读）
   ├── Sync（幂等日表 + 任务锁 + 可重跑）
   ├── Crawl（安全沙箱爬虫 → 内链）
   ├── URL Identity（raw 事实 / normalize 匹配 / canonical 归属）
   ├── Business Profile / Conversions / Money Pages
   ├── Page Value（版本化快照）
   └── Data Health
        ├── PostgreSQL
        └── Redis + Worker
```

### 2.1 核心原则

- 数字只来自已同步或爬取数据；禁止编造行业均值。  
- `realized_value` 与 `estimated_value` 分列；估算不进真实价值主榜。  
- 原始 URL 指标行永不因归一化而被覆盖删除。  
- 不完整数据必须可见。  
- 目标站与 CMS 只读；Google 只读 scope。

## 3. 指标粒度与归因边界（第二轮补充）

### 3.1 四类指标，禁止混名

| 名称 | 来源与粒度 | 含义（产品文案必须遵守） |
| --- | --- | --- |
| **GSC Performance** | GSC：Page / Query / Query×Page × Date | Google 搜索展示、点击、排名 |
| **Landing Page Value** | GA4：Landing Page × Date × Channel × Event | **以会话入口页为维度**的商业价值（非「页面直接创造的收入」） |
| **Page Engagement** | 爬虫 + 后续可扩展；第一期至少含爬取字段与内链 | 页面参与/结构侧信号（title、H1、字数、内链等） |
| **Page Conversion** | 预留 | 更细的「页面相关转化事件」；第一期不要求事件级 page_path 归因，接口与命名预留 |

### 3.2 归因示例（规格约束）

用户经 Google Organic 落地 A，后直接回访，在 B 完成购买：

- Landing Page 维度可能把该次会话转化记在 **A**，而不是 B。  
- 第一期 **Pages 主榜的 realized_value = Landing Page Value**，必须在 UI/API 字段说明中写明「会话入口归因」。  
- 不得据此断言「B 没有转化价值」或「A 独立促成了该笔购买」。  
- 第二期诊断引擎读取本层时，必须消费同一语义；不得把 Landing Page Value 误当作 last-click 页面收入。

### 3.3 渠道口径

| 口径 | 含义 |
| --- | --- |
| `all` | 全渠道 Landing Page Value |
| `organic` | Organic Search 会话入口 |
| `google_organic` | 维度可用时的 Google Organic；不可用则健康卡片标明 |

GSC 点击与 GA4 Landing Page Value **并排展示，不合并成单一「SEO 收入」数字**，除非 UI 明确标注为「对照指标」。

## 4. Google 数据源边界

| 数据 | 第一期来源 | 优先级 |
| --- | --- | --- |
| Search Performance | Search Analytics API | P0 |
| URL 索引（有限） | URL Inspection，Money Pages + 高价值页抽样 | P1 |
| Sitemap | Sitemaps API | P1 |
| Indexing Coverage 完整报告 | 不验收 | — |
| 内链 | 爬虫 | P0 |
| 外链 | 不做 | P2 |

## 5. 数据模型

### 5.1 核心实体（摘要）

| 实体 | 关键字段 | 说明 |
| --- | --- | --- |
| `User` / `Site` | 管理员；domain、normalize_rules、allowed_hosts | 站点可配置额外授权抓取域名 |
| `GoogleCredential` / `SiteGoogleBinding` | OAuth；gsc_property、ga4_property | 加密 token |
| `GscPageDaily` 等 | date + raw 键 + 可选 url_id + 指标 | **按原始键幂等 upsert**，见 §8 |
| `Ga4LandingDaily` | date, raw_path, channel, event_name, sessions, counts, value | Landing Page 粒度 |
| `CrawlJob` / `CrawlPage` | 安全参数快照；字段 + skip_reason | 见 §9 |
| `UrlIdentity` | raw_url, normalized_url, … | 见 §5.2 |
| `UrlRelation` | from_url_id, to_url_id, relation_type | `same_normalized` / `canonical_of` / `redirects_to` |
| `UrlMatchIssue` | source, raw_value, reason | 未匹配，不丢弃 |
| `BusinessProfile` | 业务说明与品牌名等 | |
| `ConversionDefinition` | event_name, kind, value_mode, fixed_value, assumed_cvr? | |
| `MoneyPage` | url, label, **category** | 见 §5.4 |
| `SiteConfigVersion` | site_id, version, payload_hash, created_at | 业务配置版本 |
| `DataVersion` | site_id, source, version, max_date, row_fingerprint | 同步数据版本指针 |
| `SyncJob` | kind, status, completeness, cursor/checkpoint, lock | 见 §8 |
| `PageValueSnapshot` | 版本字段见 §7 | |
| `PageValueRow` | landing_page_value 字段命名；engagement 摘要可选 | |
| `DataHealthSnapshot` | payload | |

### 5.2 URL Identity：事实 / 匹配 / 归属

**原则（必须遵守）：**

1. **原始 URL 是数据事实** — GSC/GA4/爬虫写入的 raw 指标行永久可追溯，不以合并为由删除或覆盖累加键。  
2. **规范化 URL 是匹配工具** — 用于发现「可能是同一资源」，用于 join 建议与关系边，**不**自动把多行原始指标加总覆盖成一行事实。  
3. **Canonical URL 是页面归属关系** — 表达「内容归属哪一页」；一对多（多 raw → 一 canonical）与多对一历史（旧 GSC URL → 新 canonical）通过 `UrlRelation` 表达。

允许的关系：

- 多 URL → 同一 `normalized_url`（`same_normalized`）  
- 多 URL → 同一 canonical（`canonical_of`）  
- 重定向链（`redirects_to`）  
- GA4 path 与 GSC 绝对 URL 的匹配边  

**聚合展示规则：** Pages 主榜默认按 **canonical 归属**（若无 canonical 则按 normalized 匹配组）汇总 Landing Page Value 与 GSC 点击，但下钻必须能看到构成该汇总的 **原始 URL 行**。历史 GSC 旧 URL 在重定向后仍保留自己的日指标行。

### 5.3 GA4 与价值展示命名

API/UI 主价值字段使用 `landing_page_realized_value` / `landing_page_estimated_value`（或等价命名），禁止命名为 `page_direct_revenue` / 「页面直接收入」。

### 5.4 Money Page 分类

`MoneyPage.category` 枚举（必选其一）：

| 值 | 含义 | 第二期诊断侧重（本期只存分类） |
| --- | --- | --- |
| `product` | 产品页 | 购买转化 |
| `service` | 服务页 | 线索 |
| `lead_generation` | 获客页 | 线索 |
| `category` | 分类页 | 流量与内链 |
| `pricing` | 价格页 | 商业意图与转化 |
| `other` | 其他 | 通用 |

## 6. Landing Page Value 计算

窗口：Dashboard 默认 28 天，Pages 默认 90 天，可切换。

### 6.1 转化类型

| kind | 价值 |
| --- | --- |
| `purchase` | 优先 GA4 实际收入 / conversion value |
| `lead` | count × fixed_value |
| `other` | fixed 或 `none`（只计数） |

禁止单一 AOV × 全部转化。

### 6.2 分列与主榜

- 主榜只按 `landing_page_realized_value`。  
- 估算列独立；`assumed_cvr` 按站点/转化定义配置，**无全局默认 2%**；未配置 = 未知。  
- Money Page 可标记，不靠估算插队。  
- 流量空转：高 GSC 点击 + 选定口径下关键转化事件为 0。  
- 品牌词排除规则仅作用于站点级均值，不影响原始行保留。

## 7. 数据版本与计算版本（第二轮补充）

每次写入 `PageValueSnapshot` 必须包含：

| 字段 | 用途 |
| --- | --- |
| `calculated_at` | 计算时间 |
| `window_start` / `window_end` | 计算窗口 |
| `data_version` | 所用 GSC/GA4/爬虫数据版本（可组合哈希或外键到 `DataVersion`） |
| `config_version` | 所用业务配置版本（转化定义、Money Pages、品牌名、CVR 等 → `SiteConfigVersion`） |
| `calculation_version` | 公式/代码逻辑版本号（常量，随算法变更递增，如 `lpv-v1`） |
| `channel` | 口径 |

变更可解释性要求：配置变更或 Identity 规则变更触发重算时，保留旧快照；UI 可对比「为何从 5000 变为 8000」（数据更新 vs 配置 vs 计算逻辑 vs 匹配规则）。第一期至少在 Sync Jobs / Pages 元数据中展示上述版本字段；完整 diff UI 可为 P1。

业务配置每次保存递增 `SiteConfigVersion`。成功同步更新对应 `DataVersion`。

## 8. 同步策略（第二轮补充）

### 8.1 机制

1. **幂等写入：** 唯一键例如 `(site_id, date, raw_url)` / `(site_id, date, query)` / `(site_id, date, query, raw_url)` / GA4 `(site_id, date, raw_path, channel, event_name)`。同一键 **UPSERT 替换**，禁止累加导致重复翻倍。  
2. **可重跑：** API 支持指定 `window_start`/`window_end` 重新拉取；重跑覆盖同键行，并刷新 `DataVersion`。  
3. **任务锁：** 同一 `site_id + sync_kind` 同时仅一个 active job；重复触发返回已有 job 或 `409 conflict`。  
4. **断点续传：** `SyncJob` 保存 checkpoint（如 last_date / page_token）；失败/中断后可从 checkpoint 继续，不得从头重复累加（因有幂等，重跑安全但应优先续传以省配额）。  
5. **历史更新：** Google 回填或修正某日数据时，以重跑该日 UPSERT 为准；completeness 可从 `complete` 因截断改为 `partial` 等。

### 8.2 completeness

`complete` | `partial` | `delayed` | `failed` | `stale` — 定义同前；`partial` 必须写明截断原因。

## 9. 爬虫安全与资源限制（第二轮补充）

| 限制 | 第一期要求 |
| --- | --- |
| 范围 | 仅绑定站点主域 + `Site.allowed_hosts`；禁止跟出外域 |
| SSRF | 禁止 localhost、私网/链路本地、云元数据地址（如 `169.254.169.254`）；解析 DNS 后再次校验 IP |
| 超时 | 单请求超时（默认 10s，可配） |
| 并发 | 单站点低并发（默认 2） |
| 体积 | 响应体上限（默认 2MB）；超限记 skip |
| 数量 | 默认 500，上限 2000 |
| robots | 遵守；拒绝记 `skip_reason=robots` |
| 其他 skip | timeout、non_html、too_large、duplicate_normalized、infinite_param_trap、pagination_cap 等必须记录 |
| 参数爆炸 | 剥离跟踪参数；限制唯一 path 队列；可疑无限参数模式跳过 |
| 协议 | 仅 http/https |

## 10. 数据健康（P0）

健康卡片至少包含：GSC/GA4 连接与 fresh_through、completeness、转化定义是否配置、爬虫成功率、未匹配 URL 数、Money Pages 是否配置、最近快照的 data/config/calculation_version。

## 11. API（摘要）

`/api/v1`：auth、sites、oauth、binding、  
`POST /sites/{id}/sync`（kind + 可选窗口；受任务锁约束）、  
crawl、business-profile、conversion-definitions、money-pages、  
url-match-issues、url-relations（只读）、  
page-values（含版本元数据）、dashboard、data-health、health。

页面价值响应必须带归因说明字段或文档约定：`attribution = "ga4_landing_page_session"`。

## 12. 前端文案约束

- Dashboard KPI 使用「Landing Page 转化价值」或「会话入口转化价值」，不用「页面直接收入」。  
- 提供简短说明：入口页归因可能与成交页不同。  
- 展示数据版本 / 配置版本 / 计算时间（可放 Pages 表头或抽屉）。

## 13. 错误处理

Token 过期、429、未配转化、未匹配 URL、爬虫 skip、估算未配置 CVR、同步锁冲突（409）——行为同前并补充锁冲突提示。

## 14. 测试计划

| 类型 | 覆盖 |
| --- | --- |
| 单元 | URL 关系不吞并 raw；规范化匹配；Landing Page Value 分型；版本字段写入；幂等 upsert；SSRF/允许域拒绝 |
| API | 任务锁 409；指定窗口重跑不翻倍；page-values 归因元数据；money page category |
| Worker | checkpoint 续传；partial 标记；爬虫 skip_reason |
| 手工 | 真实 Google 账号 P0 验收 |

## 15. 本地运行

`docker compose up --build`  
环境变量：`DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`CREDENTIAL_ENCRYPT_KEY`、`GOOGLE_CLIENT_ID`、`GOOGLE_CLIENT_SECRET`、`ADMIN_EMAIL`、`ADMIN_PASSWORD`、`WEB_ORIGIN`。

## 16. 风险与缓解

| 风险 | 缓解 |
| --- | --- |
| 误读 Landing Page 归因为页面直接收入 | 强制命名与 UI 说明 |
| 归一化合并丢失历史 | raw 行保留 + UrlRelation |
| 价值数字无故变化 | 版本化快照 |
| 同步翻倍 | 幂等键 + 任务锁 |
| 爬虫变 SSRF/内网扫描 | 域名白名单 + IP 校验 |
| 过早上 AI | 阶段边界禁止一期加 Chat/建议 |

## 17. 验收清单（P0）

- [ ] 五页工作台可用；无 AI Chat / SEO 建议  
- [ ] OAuth + GSC Performance + GA4 同步；completeness 可见  
- [ ] 同键重跑不翻倍；同站点同 kind 并发被锁  
- [ ] 爬虫遵守安全限制；skip_reason 可查；内链有数  
- [ ] URL 原始行可追溯；关系与未匹配列表可用  
- [ ] ConversionDefinition + MoneyPage（含 category）+ Business Profile  
- [ ] Pages 主榜为 Landing Page realized value；估算分列；口径可切换  
- [ ] 快照含 calculated_at、window、data_version、config_version、calculation_version  
- [ ] Dashboard 文案符合归因边界；健康卡片可用  

P1 不阻塞关闭：URL Inspection、Sitemap、CSV、快照 diff UI。
