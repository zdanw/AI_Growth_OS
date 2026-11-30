# AI Growth OS — 统一数据层（第一期）设计规格

**日期：** 2026-11-30  
**状态：** 待用户审阅（第三轮修订）  
**范围：** 子项目 A — 数据基础层 / Website Business Intelligence（非完整 Growth OS）  
**修订说明：**  
- 第一轮：Google API 边界、转化分型、URL Identity、完整性、健康检查、五页工作台。  
- 第二轮：归因命名、URL 关系不合并 raw、计算版本、同步幂等/重跑/锁、爬虫安全、Money Page 分类。  
- 第三轮：转化计数去重、币种、时区与窗口覆盖、关系冲突、凭证/删除与日志、快照多版本 ID、主榜缺失值排名。

## 1. 背景与目标

`计划.md` 将四篇 SEO 原文整理为 AI Growth OS。完整系统过大，拆为可独立交付的子项目。第一期只建设**统一数据层**，产品形态是 **Website Business Intelligence（网站商业情报工作台）**。

**第一期核心输出：** 一个可信的页面商业价值数据库。后续诊断、AI Agent 与 GEO 均从此读取，不另建平行事实源。

### 1.1 阶段边界（锁定）

| 阶段 | 名称 | 目标 |
| --- | --- | --- |
| 1 | Website Intelligence | 数据收集、关联、算准、标明完整性 |
| 2 | SEO Diagnostic Engine | 发现问题、按商业价值排序、生成可审查任务 |
| 3 | AI SEO Employee | 执行研究/分析/内容/监控；重要操作需审核 |
| 4 | GEO / AI Visibility | AI 搜索提及、引用、竞品与缺口 |
| 5 | Automated Growth System | 数据→诊断→执行→监控闭环 |

第一期**不**加入 AI Chat、AI Agent 或 SEO 建议。

### 1.2 已确认决策

| 决策点 | 选择 |
| --- | --- |
| 数据进入 | Google API 自动同步 |
| 数据源 | GSC Performance + GA4 + 爬虫 + 业务资料 |
| 站点 | 多站点，单管理员 |
| 边界 | 对目标站只读 |
| 技术 | FastAPI + PostgreSQL + React + Redis + Worker |
| UI | 固定五页工作台 + API |

### 1.3 五页工作台

Dashboard · Pages · Data Sources · Business Profile · Sync Jobs（另加登录/站点列表）。

### 1.4 成功标准（P0）

1. 多站点、OAuth、GSC/GA4 绑定与同步；爬虫安全限制生效。  
2. ConversionDefinition 含 counting_mode / value_source / currency；站点有基础币种。  
3. 窗口按站点时区；GSC/GA4 各自覆盖状态；未到齐日期不作「零表现」。  
4. URL 关系冲突标记且不自动合并；原始指标可追溯。  
5. 断开 Google / 删除站点有明确数据退出规则；日志不含 token。  
6. PageValueSnapshot 关联各源版本 ID + 组合 hash；主榜区分 known 零值与 unknown/partial。  
7. Docker Compose 可启动。

### 1.5 优先级

P0：上表成功标准涉及的全部能力 + 五页工作台。  
P1：URL Inspection、Sitemap、CSV 导出、站点数据导出、快照 diff UI。  
P2：外链、汇率换算汇总、GEO、诊断引擎、AI。

### 1.6 不做（第一期）

Indexing/Links 完整报告验收、外链/GEO/诊断/内容生成/AI Chat、多租户、强制日更、跨币种自动换算相加、关系冲突自动择优。

## 2. 架构

```
[React 五页]
    → FastAPI /api/v1
         Auth · Sites · Google · Sync(幂等+锁) · Crawl(安全)
         URL Identity(+冲突) · Conversions(+去重/币种)
         Page Value(多版本ID+rankability) · Data Health · Delete/Disconnect
    → PostgreSQL · Redis+Worker
```

原则：只用来源数据；realized/estimated 分列；raw 不因 normalize 被吞；缺失不可冒充零；币种不可静默相加；凭证可安全撤销。

## 3. 指标与归因

| 名称 | 含义 |
| --- | --- |
| GSC Performance | 搜索展示/点击/排名 |
| Landing Page Value | **会话入口页**商业价值（禁止称「页面直接收入」） |
| Page Engagement | 爬虫结构信号等 |
| Page Conversion | 预留更细页面事件归因 |

渠道口径：`all` / `organic` / `google_organic`。GSC 与 Landing Page Value 并排，不混成单一「SEO 收入」。

## 4. Google 数据源边界

P0：Search Analytics。P1：URL Inspection（抽样）、Sitemap。不做：完整 Indexing Coverage、外链报告。内链来自爬虫。

## 5. 数据模型

### 5.1 实体摘要

| 实体 | 关键补充 |
| --- | --- |
| `Site` | `timezone`、`currency`（ISO 4217）、`allowed_hosts`、`normalize_rules`、`identity_rules_version` |
| `GoogleCredential` | 加密 refresh；断开时删除，见 §11 |
| `Gsc*Daily` / `Ga4LandingDaily` | 幂等键；日期为**站点时区日历日** |
| `UrlIdentity` / `UrlRelation` | 见 §5.2；`relation_conflict` 标记 |
| `ConversionDefinition` | 见 §6 |
| `MoneyPage` | `category` 枚举（product/service/lead_generation/category/pricing/other） |
| `DataVersion` | 每源独立版本行：`source ∈ {gsc,ga4,crawl}`，`id`、`max_date`、`fresh_through`、`completeness`、`fingerprint` |
| `SiteConfigVersion` | 业务配置版本 ID |
| `PageValueSnapshot` | 见 §8：多外键版本 ID + `currency` + `composite_input_hash` |
| `PageValueRow` | 见 §10：`value_status`、`is_rankable`、`data_completeness` |
| `SyncJob` / `CrawlJob` | checkpoint、锁、保留策略见 §11 |

### 5.2 URL 关系与冲突（第三轮）

关系类型：`same_normalized` | `canonical_of` | `redirects_to`。

解析规则（第一期）：

| 情况 | 行为 |
| --- | --- |
| canonical 自引用 | 保留边；视为无信息，不单独算冲突 |
| canonical 链 A→B→C | 记录每跳原始边；**不**自动折叠为 A→C 作为唯一归属，除非无冲突且链无环；展示层可只读解析「建议归属」，写入冲突则禁用自动归属 |
| redirect 链 | 同上，保留原始跳 |
| canonical 与 redirect 指向不同目标 | 标记 `relation_conflict`；**不**自动选边 |
| 环（含 redirect/canonical 环） | 标记 `relation_conflict`；打断自动归属 |
| 冲突页 | **不**进入主榜自动合并组；以 raw/未合并状态展示；提供人工查看/修复入口（Data Sources 或 URL 问题列表） |

原则：保留原始关系 > 自动猜最终页。

### 5.3 币种（第三轮）

| 字段 | 规则 |
| --- | --- |
| `Site.currency` | 站点报告基础币种；Dashboard/Pages 金额按此展示 |
| `ConversionDefinition.value_currency` | 固定估值所用币种；必须与 `Site.currency` 一致，否则保存时拒绝或要求显式确认后仍不得与其它币种行相加 |
| `PageValueSnapshot.currency` | 快照币种 = 计算时 `Site.currency` |
| GA4 收入 | 拉取时记录来源币种；若与站点币种不一致，第一期将该部分 `value_status=unknown` 或单独标记「币种不一致」，**禁止**静默换算后加总 |

第一期**不做**汇率表与跨币种汇总。多站点列表不得把不同 `currency` 的金额加总成一个数。

## 6. 转化定义与去重（第三轮）

`ConversionDefinition` 字段：

| 字段 | 第一期 |
| --- | --- |
| `event_name` | GA4 事件名 |
| `kind` | `purchase` \| `lead` \| `other` |
| `value_source` | `ga4_actual` \| `fixed` \| `none` |
| `fixed_value` | `value_source=fixed` 时必填 |
| `value_currency` | ISO 4217 |
| `counting_mode` | `event_count` \| `unique_conversion_id` |
| `deduplication_key` | 可选；`unique_conversion_id` 时指定用于去重的事件参数名/维度（如 transaction_id）；不可用则降级并标记 partial |
| `assumed_cvr` | 可空；无全局默认 2% |

口径：

- `event_count`：每次事件计入（两次表单 = 两次 × 单价）。  
- `unique_conversion_id`：同一去重键只计一次价值。  
- `purchase` + `ga4_actual`：用 GA4 收入；计数模式仍影响「次数」展示，金额以 GA4 返回为准并遵守去重键（若 GA4 已按交易去重则以 API 值为准并在文档注明）。  
- UI 必须展示当前 ConversionDefinition 的 counting_mode，避免误解。

## 7. 时间窗口与覆盖（第三轮）

- 所有「日」按 `Site.timezone` 解释。  
- Dashboard 默认 28 天、Pages 默认 90 天，可切换；**对比期**必须同等长度。  
- GSC 与 GA4 各自维护 `fresh_through` 与 `completeness`；页面某日「无行」若该日 > 该源 `fresh_through` 或处于 `delayed`，计为 **数据未到**，不得显示为 0 点击/0 转化。  
- 用于排名的窗口取「两源均有完整覆盖的交集」为 `rankable_window`；若用户强选含未覆盖日的窗口，整窗或受影响行标 `partial`/`unknown`，见 §10。  
- 健康卡片分列展示 GSC / GA4 覆盖，不合并成一个「已同步」绿灯掩盖落差。

## 8. 快照版本关联（第三轮）

`PageValueSnapshot` 必须包含：

| 字段 | 用途 |
| --- | --- |
| `calculated_at` | 计算时间 |
| `window_start` / `window_end` | 用户请求窗口 |
| `rankable_window_start` / `rankable_window_end` | 实际用于确定性排名的交集窗口 |
| `currency` | 快照币种 |
| `gsc_data_version_id` | 外键 → DataVersion(gsc) |
| `ga4_data_version_id` | 外键 → DataVersion(ga4) |
| `crawl_data_version_id` | 外键 → DataVersion(crawl)；可空若未跑爬虫 |
| `config_version_id` | 外键 → SiteConfigVersion |
| `identity_rules_version` | URL 规则版本（与 Site 或独立表一致） |
| `calculation_version` | 如 `lpv-v1` |
| `composite_input_hash` | 上述输入的组合 hash（辅助校验，**不能替代**各 version id） |
| `channel` | 口径 |

优先可追溯 version ID；hash 仅作完整性校验。旧快照保留以便解释数值变化。

## 9. 同步与爬虫

同步：幂等 UPSERT、可按日期重跑、同站点同 kind 任务锁、checkpoint 续传、completeness 五态。

爬虫：域名白名单、SSRF/私网拒绝、超时、并发、体积上限、robots、skip_reason、参数爆炸防护。

## 10. Pages 主榜：缺失与可排名性（第三轮）

`PageValueRow` 增加：

| 字段 | 含义 |
| --- | --- |
| `value_status` | `known` \| `unknown` \| `partial` |
| `is_rankable` | 是否进入确定性主榜排序 |
| `data_completeness` | 行级：来自窗口内 GSC/GA4/关系冲突等综合 |

规则：

- `known` + 有完整覆盖：`landing_page_realized_value` 可为 0；**0 是真实零**。  
- `unknown` / `partial`：**不得**当作 0 参与主榜数值排序；`is_rankable=false`；单独分区或标记「数据不足」。  
- 存在 `relation_conflict` 的合并组：默认 `is_rankable=false`，直到冲突解除或用户确认归属。  
- 币种不一致导致的金额：`value_status=unknown`（或 partial），不进主榜金额序。  

示例：A=10000 complete、B=0 complete、C=未知 partial、D=5000 complete → 主榜序 A、D、B；C 标「数据不足」不与 B 混淆。

## 11. OAuth、删除与日志（第三轮）

| 动作 | 第一期规则 |
| --- | --- |
| 断开 Google 连接 | **立即删除**该站点 refresh/access token 密文与密文存储；保留历史指标与快照；绑定状态改为 disconnected；进行中的 sync 标记 failed |
| 删除站点 | **级联删除**该站点全部业务数据（日表、关系、任务、快照、凭证、配置）；删除前 UI 二次确认，文案写明不可恢复 |
| 导出站点数据 | **P1**：可选 JSON/CSV 导出；P0 不阻塞，但删除确认文案提示「第一期无导出则数据将丢失」 |
| 日志 | 禁止记录 access/refresh token、Authorization 头、完整 OAuth code；请求日志脱敏 |
| 任务日志保留 | 默认保留 90 天；可配置；超期清理 job 元数据与大字段，不影响已物化的日指标表 |

## 12. 数据健康

分列：GSC/GA4 连接、各源 `fresh_through` 与 completeness、转化定义（含 counting_mode 摘要）、爬虫成功率、未匹配 URL、关系冲突数、Money Pages、最近快照各 version id、币种。

## 13. API 摘要

既有 CRUD/sync/crawl/page-values/dashboard/data-health；增加：  
`DELETE /sites/{id}/google/connection`（断开并删 token）、  
`DELETE /sites/{id}`（级联删除）、  
url-relations / conflicts 只读列表。  

`page-values` 响应含归因、`currency`、行级 `value_status`/`is_rankable`、快照多版本 id。

## 14. 前端文案

- 「会话入口转化价值」；说明入口页 ≠ 成交页。  
- 展示 counting_mode 与 currency。  
- 未到齐/partial 显示「数据未到/不完整」，不显示假零。  
- 版本 id 可在 Pages 元数据中查看。

## 15. 测试计划

单元：去重模式、币种拒绝相加、时区窗口、未覆盖日非零、关系冲突不合并、快照多版本 id、rankable 过滤。  
API：断开删 token、删站点级联、锁与幂等、page-values 分区。  
Worker：delayed/partial、爬虫 SSRF。  
手工：真实账号 P0。

## 16. 风险与缓解

| 风险 | 缓解 |
| --- | --- |
| 多次 lead 虚高 | counting_mode + 文案 |
| 跨币种乱序/相加 | Site.currency + 禁止跨币种汇总 |
| 假零 | fresh_through + value_status |
| 错误自动合并 URL | relation_conflict |
| 凭证残留 | 断开即删 token |
| 无法复现快照 | 多版本 ID + hash |
| 缺失当零排名 | is_rankable |

## 17. 验收清单（P0）

- [ ] 五页工作台；无 AI Chat/SEO 建议  
- [ ] OAuth；断开后 token 不可用且库中已删  
- [ ] 删站点级联清理；确认文案明确  
- [ ] GSC/GA4 同步幂等+锁；各源覆盖状态分列  
- [ ] 时区正确；未到齐日不显示为业务零  
- [ ] ConversionDefinition：counting_mode、value_source、currency  
- [ ] 站点 currency；快照 currency；无跨币种相加  
- [ ] URL 冲突标记；冲突组不进确定性合并主榜  
- [ ] 快照含 gsc/ga4/crawl/config/identity 版本 ID + composite hash  
- [ ] Pages：known 零值与 unknown/partial 分离；主榜仅 rankable  
- [ ] 爬虫安全限制与 skip_reason；健康卡片可用  
- [ ] 日志无 token  

P1：Inspection、Sitemap、CSV、站点导出、快照 diff。
