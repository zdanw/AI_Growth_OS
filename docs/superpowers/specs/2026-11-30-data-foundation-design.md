# AI Growth OS — 统一数据层（第一期）设计规格

**日期：** 2026-11-30  
**状态：** 待用户审阅（第四轮修订）  
**范围：** 子项目 A — 数据基础层 / Website Business Intelligence（非完整 Growth OS）  
**修订说明：**  
- 第一～三轮：API 边界、归因、URL、同步幂等、去重字段、币种、冲突、断开删除、快照版本、主榜缺失值。  
- 第四轮：补全价值公式与 API 字段；unique 去重实现约束；按日 SourceDateCoverage；GA4 属性币种；Disconnect vs Revoke；恢复爬虫具体安全参数；P1 蓝图。

## 1. 背景与目标

第一期建设 **Website Intelligence** 工作台与可信的页面商业价值数据库。后续诊断 / Agent / GEO 只读本层。

### 1.1 阶段边界（锁定）

1 Website Intelligence → 2 SEO Diagnostic Engine → 3 AI SEO Employee → 4 GEO → 5 Automated Growth。  
第一期不加 AI Chat、Agent、SEO 建议。

### 1.2 决策与交付

多站点单管理员；GSC+GA4 API + 爬虫 + 业务资料；FastAPI + PostgreSQL + React + Redis + Worker；固定五页：Dashboard · Pages · Data Sources · Business Profile · Sync Jobs。

### 1.3 成功标准（P0）

含第三轮项，并明确：价值公式与 realized/estimated 分列；unique 去重仅在可取得去重维时宣称成功；按日覆盖表支撑 rankable；GA4 属性币种规则；Disconnect/Revoke 分流；爬虫默认数值与 DNS 二次校验。

### 1.4 优先级

**P0：** 本规格正文全部必须项。  
**P1：** §18 蓝图（Inspection、Sitemap、导出、OAuth 加固细节落地检查表、快照不可变策略 UI、关系修复审计、时区变更策略等）。  
**P2：** 外链、汇率汇总、GEO、诊断、AI。

## 2. 架构与原则

```
React 五页 → FastAPI → Postgres + Redis/Worker
```

原则：来源数据 only；realized/estimated 分列且主榜不混排；raw 不吞并；缺失≠零；币种不静默换算；凭证可断开并可尝试撤销；爬虫防 SSRF（含 DNS 后再检）。

## 3. 指标与归因

| 名称 | 含义 |
| --- | --- |
| GSC Performance | 搜索展示/点击/排名 |
| Landing Page Value | **会话入口**商业价值（禁止「页面直接收入」） |
| Page Engagement | 爬虫等结构信号 |
| Page Conversion | 预留 |

渠道：`all` / `organic` / `google_organic`。GSC 与 LPV 并排展示。

## 4. Google 数据源

P0：Search Analytics。P1：URL Inspection 抽样、Sitemap。不做完整 Indexing/Links。内链←爬虫。

## 5. 数据模型摘要

| 实体 | 要点 |
| --- | --- |
| `Site` | `timezone`、`currency`、`allowed_hosts`、`normalize_rules`、`identity_rules_version` |
| `SiteGoogleBinding` | gsc_property、ga4_property、**`ga4_property_currency`**（绑定/同步时读取并持久化） |
| `GoogleCredential` | 加密存储；见 §12 Disconnect/Revoke |
| `Gsc*Daily` / `Ga4LandingDaily` | 幂等；日期=站点时区日历日；GA4 可含去重维明细见 §7 |
| `SourceDateCoverage` | 见 §8 |
| `UrlIdentity` / `UrlRelation` | 冲突规则同第三轮；人工修复审计为 P1 |
| `ConversionDefinition` | 见 §6–§7 |
| `MoneyPage` | category 枚举 |
| `DataVersion` | 每源版本 ID |
| `PageValueSnapshot` / `PageValueRow` | 见 §6、§9、§11 |
| `SyncJob` / `CrawlJob` | 锁、checkpoint、保留策略 |

### 5.1 URL 关系冲突（保留第三轮）

保留原始边；自引用无信息；链不盲目折叠；canonical≠redirect 目标或成环 → `relation_conflict`；冲突组不自动合并进主榜。

## 6. 商业价值计算公式与 API 语义（P0-1）

### 6.1 分类型如何进入页面价值

对每个 Landing Page（在选定 channel、选定 counting 口径下）：

| 转化类型 | 实际价值 `landing_page_realized_value` 贡献 | 估算价值 `landing_page_estimated_value` |
| --- | --- | --- |
| **purchase** | `value_source=ga4_actual`：计入 GA4 实际收入（遵守 §7 去重与币种）。`fixed`：次数×fixed（少见）。`none`：不计金额 | **不自动估算**（不因缺购买而用 CVR 脑补成交额） |
| **lead** | 若 GA4 对该事件提供实际 value 且 `value_source=ga4_actual`：用实际值；否则当 `value_source=fixed`：用 **去重后次数 × fixed_value** | 仅当显式启用估算且配置了 `assumed_cvr` 等规则时另行计算，**必须单独标记为估算**，不得写入 realized |
| **other** | 按定义：`ga4_actual` / `fixed` / `none` | 未配置估算参数时 **不估算** |

禁止：单一站点 AOV × 所有转化；全局默认 2% CVR；把 estimated 加进 realized。

页面级汇总：

```
landing_page_realized_value = Σ（各 ConversionDefinition 的 realized 贡献）
landing_page_estimated_value = Σ（显式估算贡献；默认可为 null/0 且 is_estimate 标记）
landing_page_conversion_count = Σ（各定义在 counting_mode 下的次数）
```

币种必须均为 `Site.currency` 后方可相加（见 §10）。

### 6.2 PageValueRow 必选字段

| 字段 | 语义 |
| --- | --- |
| `landing_page_realized_value` | 实际价值（主榜排序键） |
| `landing_page_estimated_value` | 估算价值（独立参考） |
| `landing_page_conversion_count` | 转化次数（已按 counting_mode） |
| `value_status` | `known` \| `unknown` \| `partial` |
| `is_rankable` | 是否进确定性主榜 |
| `data_completeness` | 行级完整性 |
| `attribution` | 固定 `ga4_landing_page_session` |
| `currency` | 行展示币种 |

API `GET .../page-values` 必须返回上述字段。  
**主榜默认**只按 `landing_page_realized_value`（且 `is_rankable=true`）。  
若未来按估算排序，须为显式 `sort=estimated` 模式，禁止混入默认主榜。

### 6.3 流量空转等

高 GSC 点击 + 关键转化次数为 0 且 value_status=known → 空转分组。品牌词规则仅影响站点均值。

## 7. unique_conversion_id 实现约束（P0-2）

### 7.1 字段

`counting_mode`: `event_count` | `unique_conversion_id`  
`deduplication_key`: 事件参数/维度名（如 `transaction_id`）  
`value_source` / `value_currency` 见上。

### 7.2 取数与降级

当 `counting_mode=unique_conversion_id`：

1. 同步路径**必须**能取得 `deduplication_key` 对应维度（事件级或等价可去重粒度）。  
2. 同一 landing×date×channel×event×dedupe_id → 价值与次数均只计 **一次**。  
3. 两次事件 dedupe_id 相同 → 计 1；不同 → 计 2；**事件缺少该参数** → 不得假装已唯一去重：该定义在该窗/该页标记 `partial`，`value_status` 不得为「已完成唯一去重的 known」。  
4. 若 GA4 仅返回**已聚合**指标、无法可靠还原去重键分布 → **整段指标 `partial`**，UI/API **不得宣称**已完成唯一转化去重；可回退展示聚合值但明文标注「聚合、未去重」。

### 7.3 次数与收入同口径

对同一 ConversionDefinition：**次数去重集合与金额去重集合必须一致**。  
禁止「次数按 unique 去重、收入仍按未去重 event 累加」或反向。  
`purchase`+`ga4_actual`：金额取去重后交易的收入之和；若 API 仅给聚合收入且无法对齐 dedupe 集合 → `partial` + 不宣称 unique。

## 8. 按日覆盖与时区（P0-3）

### 8.1 `SourceDateCoverage`

| 字段 | 含义 |
| --- | --- |
| `site_id` | 站点 |
| `source` | `gsc` \| `ga4` \| `crawl` |
| `date` | **站点时区**日历日 |
| `status` | `complete` \| `partial` \| `delayed` \| `failed` |
| `reason` | 可选原因 |

`rankable_window` **不能**仅靠起止日期表达中间缺口。确定性排名日集合 =

```
{ d | GSC(d)=complete ∧ GA4(d)=complete ∧ 无阻塞性关系冲突规则触发 }
```

快照除 `rankable_window_start/end`（便于展示连续段）外，应能派生或引用覆盖日集合（实现可存 bitset/日期数组或查询 Coverage 表）。中间缺一天则该日不进入 rankable 日集；跨缺口的「整段起止」不得假装内部全完整。

未覆盖/delayed 日：无行 ≠ 业务零。

### 8.2 时区与 API 日期

- 存储与计算：站点时区日历日。  
- API 返回日期：字符串 `YYYY-MM-DD`，语义为 `Site.timezone` 的日历日；另返回 `timezone` 字段。  
- 与 Google API：请求时按站点时区换算起止；文档注明 GSC/GA4 各自时区行为差异以 Coverage 为准。  
- **夏令时**：使用 IANA tz 库；「日历日」按该时区 local date，不在 DST 切换日把同一 UTC 瞬间算成两天业务日。  
- **修改站点时区（P1 策略，P0 须预留字段）**：禁止静默重写历史日表日期口径；变更后新同步按新时区；历史行保留写入时的 `date` + 可选 `timezone_at_write`；UI 提示「历史未按新时区重算」。

## 9. 快照版本（保留并强化）

`PageValueSnapshot`：`gsc_data_version_id`、`ga4_data_version_id`、`crawl_data_version_id?`、`config_version_id`、`identity_rules_version`、`calculation_version`、`composite_input_hash`、`currency`、窗口与 rankable 元数据、`channel`。  
快照**创建后不可覆盖**（P0 行为）；同一输入再算 → **新行**（是否去重展示最新为 UI 策略；P1 明确「同输入是否允许重复生成」的产品开关，默认允许新行并标 `supersedes`）。

## 10. 币种与 GA4 属性币种（P0-4）

| 问题 | 第一期规定 |
| --- | --- |
| GA4 Property Currency | 绑定或首次 GA4 同步时读取并写入 `SiteGoogleBinding.ga4_property_currency` |
| GA4 收入解释 | `ga4_actual` 金额按 **GA4 属性币种**解释 |
| 与 `Site.currency` 不一致 | **相关收入贡献**不计入 realized 汇总；受影响行/贡献 `value_status=unknown`（或 partial）并标 `currency_mismatch`；**不是**整站所有页面无条件全部 unknown——无收入依赖的点击等仍可展示；主榜金额仅含币种一致贡献 |
| 固定线索价值币种 | **所有**参与该站汇总的 `ConversionDefinition.value_currency` **必须等于** `Site.currency`；否则 **拒绝保存** |
| 跨站 | 禁止不同 `Site.currency` 金额相加 |
| 汇率 | 第一期不做 |

## 11. Pages 主榜可排名性

同第三轮：`known` 的 0 是真零；`unknown`/`partial` 不进数值主榜；冲突组合并禁用；示例 A/D/B 可排、C 数据不足。主榜键=realized。

## 12. Disconnect、Revoke 与数据生命周期（P0-5）

| 动作 | 行为 |
| --- | --- |
| **Disconnect** | 删除本地 access/refresh；停止后续同步；保留历史指标/快照；状态 `disconnected`；进行中 job → failed |
| **Revoke** | 在 Disconnect 基础上调用 Google token revoke；记录 `revoke_status`=`succeeded`\|`failed`\|`skipped` 与时间/错误；**即使 Revoke 失败也不得恢复本地 token**；UI 显示撤销失败与可重试 |
| **删除站点** | UI 二次确认；级联删除业务数据与凭证；P0 无导出则文案警告 |
| **备份/物理清除** | 应用级联删除后，若基础设施有卷备份：备份保留 **30 天** 后随常规备份轮转物理过期（写入运维说明）；应用层无「软删回收站」除非 P1 增加 |
| 日志 | 禁止 token/Authorization/OAuth code；任务元数据默认 90 天；**失败任务与安全审计**（Disconnect/Revoke/删站）保留 **180 天**（P0） |

API：`DELETE .../google/connection`（Disconnect，query `revoke=true` 可选触发 Revoke）或分端点均可，但语义必须二分。

## 13. 同步策略

幂等 UPSERT、日期窗重跑、同站同 kind 锁、checkpoint 续传、写/更新 `SourceDateCoverage` 与 `DataVersion`。

## 14. 爬虫安全参数（P0-6，恢复具体值）

| 项 | 默认 / 要求 |
| --- | --- |
| 范围 | 主域 + `allowed_hosts`；禁止外域跟随 |
| 协议 | 仅 http/https |
| SSRF | 禁止 localhost、私网、链路本地、云 metadata（如 `169.254.169.254`） |
| **DNS 二次校验** | 解析后对 **全部** 返回 IP 再检；请求前仅检查 URL 字符串 **不够** |
| 超时 | 默认 **10s**/请求 |
| 并发 | 单站默认 **2** |
| 响应体 | 默认上限 **2MB**；超限 skip |
| 数量 | 默认 **500**，上限 **2000** |
| robots | 遵守；`skip_reason=robots` |
| 其它 skip | timeout、non_html、too_large、duplicate_normalized、infinite_param_trap、pagination_cap、ssrf_blocked 等必记 |
| 参数爆炸 | 去 tracking 参数；限制唯一 path；可疑模式跳过 |

## 15. 数据健康与 API/文案

健康卡片：分列覆盖（可摘要 Coverage）、转化 counting_mode、币种与 GA4 属性币种、冲突数、版本 id、Disconnect/Revoke 状态。  

API 返回 realized/estimated/count/status/rankable、currency、attribution、多版本 id。  

文案：会话入口价值；假零禁止；展示 counting_mode。

## 16. 测试（P0 增补）

价值分列与主榜不混估；unique 缺参→partial；聚合无法去重→不宣称 unique；次数与收入同集合；Coverage 中间缺口；GA4 币种不一致；fixed 异币种拒绝保存；Disconnect 删 token；Revoke 失败不恢复 token；爬虫 DNS 二次校验与默认参数。

## 17. 验收清单（P0）

- [ ] 五页工作台；无 AI  
- [ ] 公式与 PageValueRow 分列字段完整；主榜仅 realized  
- [ ] unique 去重实现约束与 partial 降级  
- [ ] SourceDateCoverage；缺口日不进 rankable；假零禁止  
- [ ] 时区日历日 API；DST 行为符合 IANA  
- [ ] Site/GA4/Conversion/Snapshot 币种规则；异币种 fixed 拒存  
- [ ] Disconnect vs Revoke；删站与备份 30 天说明；审计 180 天  
- [ ] 爬虫默认 10s/2 并发/2MB/500–2000 + DNS 再检  
- [ ] 快照多版本 ID + 不可覆盖（新行）  
- [ ] 关系冲突不自动合并；日志无 token  

## 18. P1 开发蓝图（不阻塞开工，必须进计划）

| 项 | 建议 |
| --- | --- |
| OAuth 安全 | `state` 校验、最小只读 scope 清单、`CREDENTIAL_ENCRYPT_KEY` 轮换、refresh 失败状态机 |
| 快照可复现 | 创建后不可变；同输入版本是否允许重复生成的产品开关；diff UI |
| URL 关系修复 | 人工确认归属记录操作者、时间、修复前后边 |
| 任务日志 | 失败/审计 180 天外，导出与更长合规保留可配 |
| 站点时区修改 | 不静默改写历史 `date`；提示 + 可选「仅新数据」 |
| 其它 | URL Inspection、Sitemap、CSV、站点导出 |

## 19. 风险摘要

假零、假去重、假完整窗口、币种静默换算、估混实、SSRF、token 残留、Revoke 与 Disconnect 混淆——均由上文约束覆盖。
