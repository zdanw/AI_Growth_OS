# AI_DIAGNOSIS_RULES（M0 权威 · 二期）

**日期：** 2026-12-04  
**状态：** 草案 v0.1（M0 评审中，**未冻结**）  
**配套：** 主 Spec `specs/2026-12-04-ai-growth-engine-design.md`；字典增量 `DATA_DICTIONARY_PHASE2.md`  
**冻结判定：** 本文档与字典/OpenAPI/矩阵交叉一致、无待定缺口、人工评审通过后才可冻结。

## 1. 版本管理

### 1.1 双版本定义

| 版本 | 归属 | 演进方式 | 语义 |
| --- | --- | --- | --- |
| `ruleset_version` | 规则**代码**语义 | 随规则引擎代码发布演进（semver：规则公式/判定逻辑变更必须升位） | 历史 run 按 run 记录的 ruleset_version 语义呈现，代码升级不改写历史语义 |
| `diagnosis_rule_config_version` | **站点可配置**阈值 | **配置内容不可变**（修改=新增版本，站点内 version 递增）；`status` 仅允许 `draft → published → superseded`；**显式 publish** 后才对后续 run 生效（不静默覆盖） | 每次 run 记录所用 config_version_id |

**禁用规则处置：** 配置中 `enabled=false` 的规则不执行；其历史 open findings 保留原值并打标 `rule_disabled`（不入 superseded 流转），报告中置灰显示。

### 1.2 配置 schema（`config_json`）

```json
{
  "rules": {
    "R2-CTR-001": {
      "enabled": true,
      "thresholds": {"min_impressions": 100, "baseline_coefficient": 0.5, "baseline_window_days": 84},
      "page_types": ["money", "content"],
      "brand_terms": ["bebcare", "beb care"]
    }
  },
  "brand_terms_extra": ["自定义品牌变体"],
  "windows": {"primary_days": 28}
}
```

品牌词来源 = **`business_profiles.profile_json` 的 `brand_name` 键**（一期 `business_profiles` 无独立列，profile_json 为自由 JSONB，二期在此冻结该键契约）+ 配置 `brand_terms_extra` + 每规则 `brand_terms`（三者并集，小写匹配）。**降级：** `brand_name` 键缺失且未配置 `brand_terms_extra` → 品牌过滤标记 `insufficient_data`（R2 规则输出 `rule_status=blocked`，不得当作「无品牌词」放行）。

## 2. 规则通用规格（15 字段）

每条规则必须定义以下字段，缺一不可；实现 PR 偏离本字典 → 拒绝：

| 字段 | 含义 |
| --- | --- |
| rule_id | 全局唯一（`R{层}-组-序号`） |
| causal_layer | 因果链层 1–6 |
| required_sources | 必需数据源（LPV / GSC / GA4 / crawl / relations） |
| input_fields | 具体输入字段清单 |
| query_semantics | 查询与聚合口径（SQL 语义描述） |
| time_window | 统计窗口 |
| threshold | 默认阈值 |
| threshold_config | 可配置参数名（对应 §1.2） |
| minimum_sample | 最小样本量（不足 → `insufficient_data`） |
| data_quality_gate | 数据完整性门槛（不满足 → `blocked`） |
| severity | 严重度计算规则（low/medium/high） |
| evidence_schema | 证据结构（引用快照内定位符） |
| finding_identity | 去重身份（site+rule+page/query+scope） |
| suggestion_template | 建议模板（证据自动填充 + 用户经验留空） |
| limitations | 无法判断的情况（必须非空） |

**结论措辞（全局）：** 所有 finding 的 title/detail 必须使用「风险信号 / 可能存在的问题」措辞；禁止确定性因果表述。

**时区口径（全局，冻结）：** 所有 `time_window` / `baseline_window` 的日边界**按站点时区日**计算（`sites.timezone` IANA；写入时刻沿用一期 `timezone_at_write` 语义），不得按服务器时区或 UTC 切日；跨 DST 沿用一期时区映射。窗口右端为「诊断数据截止日」（run 记录 `data_through_date`），左端为闭区间起点。

**生成内容语言（全局，冻结）：** finding `title`/`detail` 与 `suggestion_template` **以中文为权威模板**；前端按 `users.locale` 展示时，若 locale≠zh 则在 UI 层显示「机器生成内容为中文」提示，**二期不做模板自动翻译**（避免引入翻译 LLM 用途与成本）。Chat 回答语言跟随用户提问语言（见 `CHAT_CONTEXT_CONTRACT.md`）。

## 3. 因果链层与数据门禁

### 3.1 层定义与排序（P0）

| 层 | 名称 | 二期状态 |
| --- | --- | --- |
| 1 | 技术可达与数据可用性 | 实现（R1） |
| 2 | 关键词内耗 | 实现（R2） |
| 3 | 搜索意图与 CTR | 实现（R2） |
| 4 | 内容竞争力 | 实现（R3） |
| 5 | 内部链接 | 实现（R3） |
| 6 | 外部链接 | **`not_implemented`**：报告该区块固定显示占位说明，不得显示「没有问题」 |

报告严格按层排序；层 N 存在 open finding 时，层 >N 的建议在 UI 折叠并提示「先解决上层问题」（不禁止生成，仅排序与提示）。

### 3.2 分级数据门禁

| 数据源 | 门禁条件 | 不满足时 |
| --- | --- | --- |
| LPV | `site_value_head.fresh && page_value_snapshot_id 可解析` | 依赖 LPV 的规则 → `blocked`（reason=lpv_stale）；仅用 LPV 的 Chat 断言 → 409 |
| GSC | `source_date_coverage`（gsc dataset）窗口内 complete 且缺日 ≤ 容忍值（默认 0） | GSC 规则 → `blocked`（reason=gsc_coverage） |
| crawl | 站点存在 ≥1 次成功 crawl job 且 crawl_urls 覆盖 money_pages ≥ 50% | crawl 规则 → `blocked`（reason=crawl_no_data） |
| 样本量 | 命中候选数 < minimum_sample | 该规则 → `insufficient_data`（非 blocked） |

`blocked`（数据源级不可用）与 `insufficient_data`（数据可用但样本不足）是两种 finding 状态，报告中分栏展示。

## 4. R1 — 技术可达（层 1）

### R1-TECH-001 money_page_crawl_failed

| 字段 | 定义 |
| --- | --- |
| required_sources | crawl |
| input_fields | `crawl_urls.status/fail_reason`、`money_pages.url_identity_id` |
| query_semantics | 取每个 money page 最近一次 crawl_url 记录（按 attempted_at desc），筛选终态 failed 及其 fail_reason |
| time_window | 最近 1 次 crawl job 周期 |
| threshold | ——（终态即触发，无阈值） |
| threshold_config | `enabled` |
| minimum_sample | 1 |
| data_quality_gate | crawl_no_data 门禁（§3.2） |
| severity | money page 高 LPV（Top10）→ high；其余 → medium |
| evidence_schema | `{crawl_url_id, final_status, fail_reason, attempted_at}` |
| finding_identity | site + R1-TECH-001 + page(url_identity_id) |
| suggestion_template | 「页面 {url} 最近抓取失败（{fail_reason}）：请人工确认页面可达性、robots 规则与服务器日志；记录排查结论到经验字段。」 |
| limitations | **爬取状态五分不得混淆，且必须映射到一期真实枚举（见下表），禁止另造状态语义**：`failed_fetch`（任务/网络失败）≠ `robots_blocked`（被 robots 禁止）≠ `ssrf_blocked`（安全拦截）≠ `unreachable`（页面确实不可达）≠ `not_crawled`（从未爬取）。一期 `crawl_urls.status ∈ {skipped, failed, fetched}`（error 字段细分原因），**无法区分「任务失败」与「页面不可达」**——两者统一映射为 `crawl_task_failed` 风险信号并在 limitations 声明；仅 robots/ssrf/skipped 可精确分类 |

**R1 五状态 → 一期枚举映射表（权威）：**

| 规则状态 | 一期 `crawl_urls` 判定 |
| --- | --- |
| `not_crawled` | 无行（由 R1-TECH-002 处理） |
| `crawl_task_failed`（含页面不可达，一期无法二分） | `status='failed'` AND `error != 'ssrf_blocked'` |
| `robots_blocked` | `status='skipped'` AND `error='robots'` |
| `ssrf_blocked` | `status='failed'` AND `error='ssrf_blocked'` |
| `skipped_other`（off_host / unsupported_scheme / infinite_param_trap） | `status='skipped'` AND `error IN (...)` |
| `fetched_ok` | `status='fetched'` | |

### R1-TECH-002 money_page_never_crawled

| 字段 | 定义 |
| --- | --- |
| required_sources | crawl, GSC |
| input_fields | `crawl_urls`（缺失）、`gsc_page_daily.impressions` |
| query_semantics | money page 在窗口内 GSC impressions ≥ min_impressions 但 crawl_urls 无任何记录 |
| time_window | 28 日 |
| threshold | min_impressions 默认 50 |
| threshold_config | `rules.R1-TECH-002.thresholds.min_impressions` |
| minimum_sample | 1 |
| data_quality_gate | GSC coverage + crawl_no_data（若 crawl 完全无数据则整规则 blocked，不逐页误报） |
| severity | medium |
| evidence_schema | `{url_identity_id, impressions_28d, gsc_rows_ref}` |
| finding_identity | site + R1-TECH-002 + page |
| suggestion_template | 「页面 {url} 在 GSC 有 {impressions} 次展示但从未被系统抓取：建议人工检查该页可访问性并确认爬虫配置覆盖。」 |
| limitations | 「未爬取」仅表示系统侧无数据，不代表页面不可达；不可与 R1-TECH-001 混淆 |

### R1-TECH-003 coverage_gap

| 字段 | 定义 |
| --- | --- |
| required_sources | coverage |
| input_fields | `source_date_coverage`（gsc / ga4 dataset，窗口内缺日清单） |
| query_semantics | 统计主窗口（28 日）内各 dataset 缺失日；缺日 > 容忍值（默认 0）时输出 |
| time_window | 28 日 |
| threshold | gap_tolerance_days 默认 0 |
| threshold_config | `rules.R1-TECH-003.thresholds.gap_tolerance_days` |
| minimum_sample | 1 |
| data_quality_gate | ——（本规则本身即 coverage 检查；coverage 表完全无行 → blocked） |
| severity | 缺日导致主榜不可排名 → high；仅局部缺日 → medium |
| evidence_schema | `{dataset, missing_dates[], coverage_generation}` |
| finding_identity | site + R1-TECH-003 + dataset |
| suggestion_template | 「{dataset} 在窗口内缺失 {n} 个日期（{dates}）：建议先补齐同步（Sync Jobs）再解读本期诊断；缺失≠零，相关指标不参与计算。」 |
| limitations | 仅报告数据可用性，不对业务原因下结论 |

## 5. R2 — 关键词内耗与 CTR（层 2–3）

### R2-CANNIB-001 query_multi_url

| 字段 | 定义 |
| --- | --- |
| required_sources | GSC |
| input_fields | `gsc_query_page_daily.query/url_identity_id/clicks/impressions/position` |
| query_semantics | 窗口内按 query 归并（小写、trim）；同一 query 下 ≥2 个 URL 各自 impressions ≥ min_url_impressions 且 clicks ≥ min_url_clicks → 竞争组 |
| time_window | 28 日 |
| threshold | min_url_impressions 30；min_url_clicks 3 |
| threshold_config | `rules.R2-CANNIB-001.thresholds.*` |
| minimum_sample | 2 个 URL（不足 → insufficient_data） |
| data_quality_gate | GSC coverage |
| severity | 竞争 URL 中含 Top10 money page → high；否则 medium |
| evidence_schema | `{query, urls:[{url_identity_id, clicks, impressions, avg_position}], window}` |
| finding_identity | site + R2-CANNIB-001 + query(归并后) |
| suggestion_template | 「搜索词 {query} 由 {n} 个页面竞争（{urls}）：可能存在关键词内耗。建议人工判断合并、重定向或重新定位方向，并记录决策。」 |
| limitations | 多 URL 同现不必然是内耗（如列表页+详情页合理共存）；仅输出风险信号，处置由人工决定 |

### R2-CTR-001 low_ctr_vs_own_baseline

| 字段 | 定义 |
| --- | --- |
| required_sources | GSC |
| input_fields | 同上 + 基线窗口 `gsc_query_page_daily` |
| query_semantics | 归并 query 后过滤品牌词；query+主 URL 组合：本期窗口 impressions ≥ min_impressions 且 CTR < 基线 CTR × baseline_coefficient（基线 = 该 query 前 28–84 日（baseline_window_days）自身 CTR 中位数，**禁止使用行业均值**） |
| time_window | 本期 28 日；基线 84 日回看 |
| threshold | min_impressions 100；baseline_coefficient 0.5 |
| threshold_config | `rules.R2-CTR-001.thresholds.*`、`brand_terms_extra` |
| minimum_sample | 基线窗口内该 query 展示 ≥ 30（不足 → insufficient_data） |
| data_quality_gate | GSC coverage（本期与基线窗口均 complete） |
| severity | 排名 ≤10 且 impressions ≥1000 → high；否则 medium |
| evidence_schema | `{query, url_identity_id, impressions, ctr, baseline_ctr, baseline_window, is_brand:false}` |
| finding_identity | site + R2-CTR-001 + query+page |
| suggestion_template | 「{query} 本期 CTR {ctr} 低于自身历史基线 {baseline}：可能存在标题/摘要与搜索意图不匹配。建议人工核对 SERP 实际形态与价格意图满足度。」 |
| limitations | 基线不足/品牌词/意图型 SERP（如纯图片结果）不计入；无基线新 query 不触发 |

### R2-OPPORT-001 rank_11_20

| 字段 | 定义 |
| --- | --- |
| required_sources | GSC |
| input_fields | 同上 |
| query_semantics | 归并 query、过滤品牌词；加权平均排名 ∈ [11,20] 且 impressions ≥ min_impressions → 机会位清单 |
| time_window | 28 日 |
| threshold | min_impressions 200 |
| threshold_config | `rules.R2-OPPORT-001.thresholds.*` |
| minimum_sample | 1 |
| data_quality_gate | GSC coverage |
| severity | medium |
| evidence_schema | `{query, url_identity_id, avg_position, impressions}` |
| finding_identity | site + R2-OPPORT-001 + query+page |
| suggestion_template | 「{query} 当前排名 {pos}（11–20 机会位）：优先排查上层问题后，可评估内容增强与内链支持。」 |
| limitations | 机会位≠保证进首页；上层因果链未清时不建议直接投入 |

## 6. R3 — 内容与内链（层 4–5）

### R3-CONTENT-001 thin_content_risk

| 字段 | 定义 |
| --- | --- |
| required_sources | crawl, LPV |
| input_fields | `crawl_urls.content_text`（字数）、H2 标题数、`page_value_rows`（rankable、value）、页面类型 |
| query_semantics | 仅同页面类型组内比较：字数 < 组内 P25 且满足「rankable 且 LPV ≥ 组内中位数」→ 风险信号；字数与标题结构（H2 < 2）联合判定，**不单看字数** |
| time_window | 最新 crawl 快照 + 当前 LPV head |
| threshold | group_percentile 25；min_h2 2 |
| threshold_config | `rules.R3-CONTENT-001.thresholds.*` |
| minimum_sample | 组内页面 ≥ 8（不足 → insufficient_data） |
| data_quality_gate | LPV fresh + crawl_no_data |
| severity | Top10 money page → high；其余 → medium |
| evidence_schema | `{url_identity_id, word_count, h2_count, group_type, group_p25, lpv_value, lpv_rank}` |
| finding_identity | site + R3-CONTENT-001 + page |
| suggestion_template | 「{url} 内容字数 {wc}/标题结构 {h2} 低于同类型页面群体水平（P25={p25}），同时承担较高商业价值：可能存在内容单薄风险。建议人工评估内容完整性并补充真实产品信息/案例（不追求凑字数）。」 |
| limitations | 字数仅为代理指标；JS 渲染不完整导致抓取字数偏低时输出并标注 crawl 局限；LPV partial 页不参与 |

### R3-LINK-001 low_inbound_links

| 字段 | 定义 |
| --- | --- |
| required_sources | relations, LPV |
| input_fields | `url_relation_versions`（**钉版本**）计算入度；同类型组中位数 |
| query_semantics | 入度 < max(min_floor, 组内中位数 × median_coefficient) 且 rankable → 风险信号 |
| time_window | 钉住的 url_relation_version |
| threshold | median_coefficient 0.5；min_floor 2 |
| threshold_config | `rules.R3-LINK-001.thresholds.*` |
| minimum_sample | 组内 ≥ 8 |
| data_quality_gate | LPV fresh + url_relation_version 可解析（不可解析 → blocked） |
| severity | Top10 money page → high；否则 medium |
| evidence_schema | `{url_identity_id, inbound_count, group_median, url_relation_version}` |
| finding_identity | site + R3-LINK-001 + page |
| suggestion_template | 「{url} 内链入度 {n} 低于同类型中位数（{median}）：可能缺少内链支持。建议人工选择 2–3 个高相关页面添加内链，并在经验字段记录位置。」 |
| limitations | 关系图来自一期人工/规则维护，可能不全；仅作风险信号 |

### R3-DROP-001 rankable_drop

| 字段 | 定义 |
| --- | --- |
| required_sources | LPV, coverage |
| input_fields | 上一 LPV 快照 vs 当前 head 的 rankable 差集；`source_date_coverage` 缺口 |
| query_semantics | 上期 rankable、本期掉榜的页面；优先检查掉榜窗口内来源日缺失（coverage 缺口归因提示） |
| time_window | 相邻两次 LPV 快照 |
| threshold | —— |
| threshold_config | `enabled` |
| minimum_sample | 1 |
| data_quality_gate | 两侧快照均可解析（否则 blocked） |
| severity | high（掉榜即高关注） |
| evidence_schema | `{url_identity_id, prev_snapshot_id, prev_status, current_status, missing_dates[]}` |
| finding_identity | site + R3-DROP-001 + page |
| suggestion_template | 「{url} 从上期可排名集合掉榜：窗口内检测到 {n} 个来源日缺失（{dataset}）。建议先补齐同步再复查；若数据完整，人工检查币种/status 变更原因。」 |
| limitations | 掉榜可能由数据缺口、币种、定义变更或真实表现变化引起；本规则仅归因到可观测证据 |

## 7. 层 6 占位

`R4-LINK-EXT`（外链）：**二期不实现**。报告外链区块固定文案：「外链诊断将在后续阶段提供（not_implemented）。」不输出任何 findings。

## 8. findings 身份与 superseded

- `finding_identity` = `{site_id, rule_id, page_identity|query_norm, scope}`；落库为 `finding_identity_hash`（sha256），UK `(run_id, finding_identity_hash)`。
- 同一站点内重跑：新 run 的 findings 按 identity 匹配旧 run 的 open 项 → 旧项置 `superseded`（记录 `superseded_by_run_id`）；同 run 内 identity 重复 → 写入失败（UK 兜底）。
- `acknowledged/dismissed` 为用户行为状态，重跑不覆盖；已被 dismiss 的 identity 新 run 再次命中 → 新 findings 仍生成 open（用户可见，可再次 dismiss）。

## 9. 阈值默认值汇总

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| windows.primary_days | 28 | 主统计窗口 |
| R1-TECH-002.min_impressions | 50 | |
| R1-TECH-003.gap_tolerance_days | 0 | |
| R2-CANNIB-001.min_url_impressions / min_url_clicks | 30 / 3 | |
| R2-CTR-001.min_impressions / baseline_coefficient / baseline_window_days | 100 / 0.5 / 84 | 基线样本 ≥30 |
| R2-OPPORT-001.min_impressions | 200 | |
| R3-CONTENT-001.group_percentile / min_h2 | 25 / 2 | 组样本 ≥8 |
| R3-LINK-001.median_coefficient / min_floor | 0.5 / 2 | 组样本 ≥8 |

## 10. 证据快照裁剪规则

快照**只存规则所需聚合结果与关键行引用**，不复制来源表整行/整表：
- GSC：仅命中候选 query/url 的聚合行（窗口内），非全表；
- crawl：仅 money_pages 命中页的 `{status, fail_reason, word_count, h2_count, attempted_at}`；
- LPV：仅 rankable 行的 `{url_identity_id, value, rank, status}`；
- relations：仅入度计数 + 所钉 `url_relation_version` ID（不复制边表）；
- 上限：单 run 快照 ≤ 2MB，超出 → 装配失败（run failed，reason=snapshot_too_large），不得截断伪造。
