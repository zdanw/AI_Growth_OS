# AI_DIAGNOSIS_RULES_PHASE3（编制稿 · 15 字段完整版）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN；阈值对齐 **OQ-FINAL-1**（`OQ_DECISIONS.md`）  
**性质：** 二期 `AI_DIAGNOSIS_RULES.md` append-only；层 6 真规则 + GEO 观测规则（无 causal_layer）  
**15 字段（每条必备）：** rule_id · causal_layer · required_sources · input_fields · query_semantics · time_window · threshold · threshold_config · minimum_sample · data_quality_gate · severity · evidence_schema · finding_identity · suggestion_template · limitations  

**全局：** 风险信号措辞；站点时区日；中文模板权威；GSC 禁止 `observed_zero`；仅 **published** 外链头可诊断。

**ruleset_version（本文件）：** `phase3-r4-geo-v1`

---

## 0. 阈值注册表（OQ5 / OQ6）

| 键 | 终值 |
| --- | --- |
| `rules.R4-LINK-NEED-001.group_key` | money_pages.category |
| `rules.R4-LINK-NEED-001.minimum_sample` | 8 |
| `rules.R4-LINK-NEED-001.percentile` | 25 |
| `rules.R4-LINK-NEED-001.tau_snap_days` | 30 |
| `rules.R4-LINK-NEED-001.tau_edge_days` | 90 |
| `rules.R4-LINK-GAP-001.minimum_sample` | 1 |
| `geo.thresholds.tau_answer` | 0.8 |
| `geo.thresholds.tau_parse` | 0.8 |
| `geo.thresholds.tau_plat` | 0.6 |
| `geo.thresholds.tau_cite` | 0.8 |
| `geo.thresholds.min_n` | 10 |
| `geo.thresholds.min_cite` | 5 |

P25/median：**nearest-rank** — 升序数组 `a[0..n-1]`，秩 `i = max(0, ceil(p/100*n)-1)`。

---

## 1. R4 — 外部链接（causal_layer = 6）

### R4-LINK-NEED-001 high_value_page_low_observed_referring_domains

| 字段 | 定义 |
| --- | --- |
| rule_id | `R4-LINK-NEED-001` |
| causal_layer | `6` |
| required_sources | LPV（fresh head）；backlink **published** head 且含 **`export_kind=gsc_linking_sites`（或 manual 真域）** 边；money_pages |
| input_fields | `page_value_rows`；`money_pages.category`；`backlink_page_observations`（含 `has_linking_sites_sample`）；`backlink_edges`（仅 R4 可用边）；`freshness_status`；`backlink_coverage` |
| query_semantics | 1) published 当前头 G（scope 完整身份）。2) money+rankable。3) 仅 `has_linking_sites_sample=true` 且 status=`observed_with_links`。4) distinct `from_domain`（R4 可用边、非 stale、非哨兵）。5) 按 category 分组 n≥8。6) LPV≥median 且 domains&lt;P25 → open。**仅有 top_linked 无 linking_sites → 不评估（blocked/skip）**。 |
| time_window | LPV：当前 head 快照窗口；外链：generation G 的 source_snapshot_date / last_observed_at（按 mode） |
| threshold | domains &lt; P25 **且** lpv ≥ median |
| threshold_config | `rules.R4-LINK-NEED-001.*`（§0） |
| minimum_sample | `8`（组内页数） |
| data_quality_gate | LPV fresh；存在 published backlink head；页非 not_in_sample/unknown；组 sample≥8；否则整规则或该页 `blocked`/`insufficient_data` |
| severity | LPV Top10 money → high；其余 → medium |
| evidence_schema | `{url_identity_id, category, lpv_value, lpv_rank, referring_domain_count, group_p25, group_median, group_n, generation, extraction_scope_hash, page_observation_status, freshness_summary}` |
| finding_identity | `site + R4-LINK-NEED-001 + url_identity_id + generation` |
| suggestion_template | 「页面 {url}（{category}）在**已观测样本**内引用域数量为 {referring_domain_count}，低于同组 P25={group_p25}，且 LPV 不低于组中位。请人工评估是否值得建设外链；记录真实外链策略到经验字段。数据为抽样，禁止当作全网无外链。」 |
| limitations | GSC 抽样非全网；必须 linking_sites 真域；top_linked 的 external_link_count **不得**替代域计数；not_in_sample/无 linking sample 不评估；stale 不计；非因果 |

### R4-LINK-GAP-001 competitor_referring_domain_opportunity

| 字段 | 定义 |
| --- | --- |
| rule_id | `R4-LINK-GAP-001` |
| causal_layer | `6` |
| required_sources | 本站 published head 的 **linking_sites/manual 真域** 边；竞品 `competitor_csv` published head |
| input_fields | 竞品/本站 `from_domain`（R4 可用边）；`competitor_key`；双方 provider、export_kind、is_sampled |
| query_semantics | 1) 双方 published。2) 本站 S= linking_sites 真域；若本站无 linking_sites 样本 → `blocked(site_linking_sites_missing)`（**禁止**用 top_linked 凑 S）。3) 竞品 C∖S → 候选机会。4) evidence 含采样不可比声明。 |
| time_window | 各 head 的 snapshot/observed 日 |
| threshold | domain 在竞品出现 ≥1 且本站样本 0 |
| threshold_config | `rules.R4-LINK-GAP-001.minimum_sample`（默认 1） |
| minimum_sample | `1` |
| data_quality_gate | 双方 published head；竞品 CSV 含真实 from_domain；否则 `blocked(competitor_set_missing)` |
| severity | 默认 medium；若竞品 to_url 映射到高价值路径配置 → high |
| evidence_schema | `{competitor_key, from_domain, competitor_generation, site_generation, competitor_provider, site_provider, site_is_sampled, example_competitor_to_url}` |
| finding_identity | `site + R4-LINK-GAP-001 + competitor_key + from_domain` |
| suggestion_template | 「竞品集 {competitor_key} 观测到来源域 {from_domain}，本站当前样本未观测到。此为**候选外链机会**（非确定缺口）。请人工判断相关性与获取可行性；抽样机制可能不同。」 |
| limitations | 采样不可比；不等于必须外联；禁止「确定缺口」文案 |

### R4-LINK-EXT（下线）

新 ruleset **不注册**；历史 run 按旧 ruleset_version 复现 `not_implemented`。

---

## 2. GEO 观测规则（无 causal_layer；写入 geo_findings）

以下字段表中 `causal_layer` 填 **`geo_observation`**（非 1–6；库表无该列，仅规格分类）。

### GEO-MENTION-001 low_ai_mention_rate

| 字段 | 定义 |
| --- | --- |
| rule_id | `GEO-MENTION-001` |
| causal_layer | `geo_observation` |
| required_sources | 最近 complete 的 geo run + published bank；slots+answers |
| input_fields | Mention Rate；metric_grade；N；completion_status；Answer/Parse coverage |
| query_semantics | 若 Mention 的 metric_grade=official **且** Mention Rate &lt; 站点配置阈值（默认 0.3，键 `geo.rules.GEO-MENTION-001.min_rate`）→ open |
| time_window | 该 run |
| threshold | min_rate 默认 **0.3** |
| threshold_config | `geo.rules.GEO-MENTION-001.min_rate`；official 门槛用 §0 τ_* |
| minimum_sample | min_n=**10**（N） |
| data_quality_gate | Mention grade≠official → `blocked(geo_metric_not_official)` |
| severity | rate&lt;0.15 → high；否则 medium |
| evidence_schema | `{geo_run_id, mention_rate, N, M, metric_grade, coverages}` |
| finding_identity | `site + GEO-MENTION-001 + geo_run_id` |
| suggestion_template | 「Run {geo_run_id} 品牌提及率 {mention_rate}（N={N}）。请对照问题库与竞品表述，补充可被 AI 引用的官方说明；记录人工观察。」 |
| limitations | 人工采集偏差；非 AI 排名；仅该 run |

### GEO-CITE-VIS-001 low_citation_visibility

| 字段 | 定义 |
| --- | --- |
| rule_id | `GEO-CITE-VIS-001` |
| causal_layer | `geo_observation` |
| required_sources | 同上；Citation Visibility；Nc |
| input_fields | C, Nc, CitationEvidenceCoverage, metric_grade |
| query_semantics | Visibility grade=official 且 C/Nc &lt; min_vis（默认 0.2）→ open |
| time_window | 该 run |
| threshold | min_vis 默认 **0.2** |
| threshold_config | `geo.rules.GEO-CITE-VIS-001.min_vis`；τ_cite；min_cite |
| minimum_sample | min_cite=**5**（Nc） |
| data_quality_gate | grade≠official 或 Nc&lt;min_cite → blocked/insufficient |
| severity | medium |
| evidence_schema | `{geo_run_id, C, Nc, visibility, evidence_coverage, unresolved_count}` |
| finding_identity | `site + GEO-CITE-VIS-001 + geo_run_id` |
| suggestion_template | 「在引用状态已确认的回答中，本站可见引用率 {visibility}（C={C}, Nc={Nc}）。请增加可验证引用（cited_urls）与官方 URL 暴露；unresolved 未计入分母。」 |
| limitations | unresolved 排除在分母外；非全平台 |

### GEO-CITE-CONV-001 low_citation_conversion

| 字段 | 定义 |
| --- | --- |
| rule_id | `GEO-CITE-CONV-001` |
| causal_layer | `geo_observation` |
| required_sources | Conversion = Cm/Mc |
| input_fields | Cm, Mc, M, metric_grade |
| query_semantics | Conversion grade=official 且 Cm/Mc &lt; min_conv（默认 0.4）→ open |
| time_window | 该 run |
| threshold | min_conv 默认 **0.4** |
| threshold_config | `geo.rules.GEO-CITE-CONV-001.min_conv` |
| minimum_sample | min_cite 应用于 **Mc≥5** |
| data_quality_gate | Mc=0 → insufficient；grade≠official → blocked |
| severity | medium |
| evidence_schema | `{geo_run_id, Cm, Mc, conversion, M}` |
| finding_identity | `site + GEO-CITE-CONV-001 + geo_run_id` |
| suggestion_template | 「品牌被提及且引用已确认的回答中，本站引用转化率 {conversion}（Cm={Cm}, Mc={Mc}）。请强化提及场景下的可点击/可列出官方来源。」 |
| limitations | 与 Visibility 不同；Mc 不含 citation unresolved 的提及 |

### GEO-COMP-MENTION-001 high_competitor_mention_rate

| 字段 | 定义 |
| --- | --- |
| rule_id | `GEO-COMP-MENTION-001` |
| causal_layer | `geo_observation` |
| required_sources | Competitor Mention Rate；业务资料竞品名 |
| input_fields | K, N, metric_grade |
| query_semantics | Competitor grade=official 且 K/N &gt; max_comp（默认 0.5）→ open |
| time_window | 该 run |
| threshold | max_comp 默认 **0.5** |
| threshold_config | `geo.rules.GEO-COMP-MENTION-001.max_comp` |
| minimum_sample | min_n=**10** |
| data_quality_gate | grade≠official → blocked |
| severity | medium |
| evidence_schema | `{geo_run_id, K, N, competitor_mention_rate, competitor_terms}` |
| finding_identity | `site + GEO-COMP-MENTION-001 + geo_run_id` |
| suggestion_template | 「竞品提及率 {competitor_mention_rate}（K={K}, N={N}），为 Competitor Mention Rate（非 Share of Voice）。请人工对比问题库中的竞品叙事。」 |
| limitations | 非 SOV；任一竞品命中即计 K |

---

## 3. Official 门槛（引用 OQ6）

Mention / Competitor official：complete + Answer≥0.8 + Parse≥0.8 + 每平台≥0.6 + N≥10。  
Citation Visibility/Conversion official：上述 + EvidenceCoverage≥0.8 + Nc 或 Mc≥5。

---

## 4. 与二期关系

- 不修改 R1–R3 正文。  
- 层 6 报告排序仍在 SEO 因果链末；GEO findings 独立 UI 分组。  
