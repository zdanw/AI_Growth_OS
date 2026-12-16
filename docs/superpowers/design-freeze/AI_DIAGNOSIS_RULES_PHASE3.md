# AI_DIAGNOSIS_RULES_PHASE3（编制稿 · 15 字段完整版）

**状态：** **M0 FROZEN**；阈值对齐 **OQ-FINAL-1 SIGNED**  
**性质：** 二期 `AI_DIAGNOSIS_RULES.md` append-only  
**15 字段：** rule_id · causal_layer · required_sources · input_fields · query_semantics · time_window · threshold · threshold_config · minimum_sample · data_quality_gate · severity · evidence_schema · finding_identity · suggestion_template · limitations  

**全局：** 风险信号措辞；站点时区日；中文模板权威；GSC 禁止 `observed_zero`；仅 **published** 外链头；**R4 仅 `freshness_status='fresh'` 边可计数**（unknown/stale 不计且可 blocked）。

**ruleset_version（当前）：** `phase3-r6-geo-v1`

| 版本 | 语义 |
| --- | --- |
| `phase3-r5-geo-v1` | 历史：D29 fresh-only；**不含** D31 增量来源时间优先级、D32 partial≠official |
| `phase3-r6-geo-v1` | **现行**：D31/D36 freshness；D32 partial 仅 observational；parse 与 Run 分离不影响 finding 物化身份 |

**兼容：** 不重写历史 diagnosis；旧 run 保留其 `ruleset_version` 快照语义。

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

P25/median：**nearest-rank** — 升序 `a[0..n-1]`，秩 `i = max(0, ceil(p/100*n)-1)`。

### Freshness × R4（D29 门禁 · 赋值算法见 D31/D36）

| freshness_status | R4 处理 |
| --- | --- |
| `fresh` | 允许计入 referring domains / GAP 集合 |
| `stale` | **不计入**；页级可 `blocked(backlink_stale)` |
| `unknown` | **不计入**；页/规则级 `blocked(backlink_freshness_unknown)` 或 `insufficient_coverage` |

核心过滤：**`freshness_status = 'fresh'`**。  
增量赋值：行级合法 `last_seen_at_source` → job `source_snapshot_date` → 否则 unknown（**禁止** `last_observed_at`）。

---

## 1. R4 — 外部链接（causal_layer = 6）

### R4-LINK-NEED-001 high_value_page_low_observed_referring_domains

| 字段 | 定义 |
| --- | --- |
| rule_id | `R4-LINK-NEED-001` |
| causal_layer | `6` |
| required_sources | LPV（fresh head）；backlink **published** head 且含 **`export_kind=gsc_linking_sites`（或 manual 真域）** 的 **fresh** 边；money_pages |
| input_fields | `page_value_rows`；`money_pages.category`；`backlink_page_observations`；`backlink_edges`（R4 可计数=真域∧fresh）；`freshness_status`；`backlink_coverage` |
| query_semantics | 1) published 当前头 G（写入 finding 时 **同时**把 scope/generation/edge 摘要打进 evidence；事后不以新头改写旧 run）。2) money+rankable。3) `money_pages.url_identity_id IS NOT NULL`，否则该页 **`blocked(money_identity_missing)`**（不进组样本）。4) 仅 `has_linking_sites_sample=true` 且 status=`observed_with_links`。5) distinct `from_domain`：仅 **fresh** R4 可计数边。6) 组 n≥8。7) LPV≥median 且 domains&lt;P25 → open。仅 top_linked → blocked。无 fresh 边仅有 unknown/stale → blocked(freshness_*)，**不得**按 0 域开 finding。 |
| time_window | LPV：run 钉住的 page_value_snapshot；外链：头的 `source_snapshot_date` / 边的 `last_seen_at_source`（**禁止** imported_at / last_observed_at） |
| threshold | domains &lt; P25 **且** lpv ≥ median |
| threshold_config | `rules.R4-LINK-NEED-001.*` |
| minimum_sample | `8` |
| data_quality_gate | LPV fresh；published head；money identity 已绑定；页非 not_in_sample/unknown；组≥8；计数边均为 **fresh**；否则 blocked/insufficient |
| severity | LPV Top10 money → high；其余 → medium |
| evidence_schema | `{url_identity_id, category, lpv_value, lpv_rank, referring_domain_count, group_p25, group_median, group_n, generation, extraction_scope_hash, page_observation_status, freshness_summary}` |
| finding_identity | `site + R4-LINK-NEED-001 + url_identity_id + generation` |
| suggestion_template | 「页面 {url}（{category}）在**已观测且新鲜的 linking_sites 样本**内引用域为 {referring_domain_count}，低于同组 P25={group_p25}，且 LPV 不低于组中位。请人工评估；抽样≠全网无外链；未进入 GSC Top Linked Pages 的页 **不得**推断无外链。」 |
| limitations | GSC 抽样；仅 linking_sites；not_in_sample 不评估；**unknown/stale 不计**；非因果 |

### R4-LINK-GAP-001 competitor_referring_domain_opportunity

| 字段 | 定义 |
| --- | --- |
| rule_id | `R4-LINK-GAP-001` |
| causal_layer | `6` |
| required_sources | 本站 published head 的 **fresh** linking_sites/manual 边；竞品 `competitor_csv` published head 的 **fresh** 边 |
| input_fields | 双方规范化 `from_domain`；`competitor_key`；双方 freshness、provider、export_kind、is_sampled |
| query_semantics | 1) 双方 published。2) 本站 S / 竞品 C = **仅 fresh** 真域集合（`domain_norm_v1`）。3) 本站无 linking_sites → `blocked(site_linking_sites_missing)`。4) 任一方关键边均为 unknown → `blocked(backlink_freshness_unknown)`（**禁止**仅因 published 就比集合）。5) C∖S → 候选机会。 |
| time_window | 各 head 的 snapshot/observed 日 |
| threshold | 竞品出现 ≥1 且本站样本 0（均在 fresh 集合内） |
| threshold_config | `rules.R4-LINK-GAP-001.minimum_sample` |
| minimum_sample | `1` |
| data_quality_gate | 双方 published；双方存在可计入的 **fresh** 边集合定义清晰；否则 blocked |
| severity | 默认 medium；高价值路径配置 → high |
| evidence_schema | `{competitor_key, from_domain, competitor_generation, site_generation, site_is_sampled, freshness_gate, example_competitor_to_url}` |
| finding_identity | `site + R4-LINK-GAP-001 + competitor_key + from_domain` |
| suggestion_template | 「竞品集 {competitor_key} 在新鲜样本中观测到来源域 {from_domain}，本站新鲜样本未观测到。此为**候选机会**；抽样与域名归并规则可能导致差异。」 |
| limitations | 采样不可比；域名已 eTLD+1 规范化；禁止「确定缺口」 |

### R4-LINK-EXT（下线）

新 ruleset **不注册**。

---

## 2. GEO 观测规则（causal_layer = `geo_observation`）

### GEO-MENTION-001 / GEO-CITE-VIS-001 / GEO-CITE-CONV-001 / GEO-COMP-MENTION-001

字段定义同 r4 正文（阈值 §0）；无变更。摘要：

| rule_id | 开 finding 条件（grade=official） |
| --- | --- |
| GEO-MENTION-001 | Mention Rate &lt; 0.3；min_n=10 |
| GEO-CITE-VIS-001 | C/Nc &lt; 0.2；min_cite=5 |
| GEO-CITE-CONV-001 | Cm/Mc &lt; 0.4；Mc≥5 |
| GEO-COMP-MENTION-001 | K/N &gt; 0.5；min_n=10 |

完整 15 字段以仓库上一版 GEO 四表为准；本轮仅强制 R4 freshness 门禁变更。若实现拷贝，须自 r4 GEO 段原样保留四条全表。

---

## 2b. GEO 四规则（完整 15 字段 · 保留）

### GEO-MENTION-001 low_ai_mention_rate

| 字段 | 定义 |
| --- | --- |
| rule_id | `GEO-MENTION-001` |
| causal_layer | `geo_observation` |
| required_sources | 最近 complete 的 geo run + published bank；slots+answers |
| input_fields | Mention Rate；metric_grade；N；completion_status；Answer/Parse coverage |
| query_semantics | Mention metric_grade=official **且** Mention Rate &lt; 0.3 → open |
| time_window | 该 run |
| threshold | min_rate **0.3** |
| threshold_config | `geo.rules.GEO-MENTION-001.min_rate` |
| minimum_sample | min_n=**10** |
| data_quality_gate | grade≠official → `blocked(geo_metric_not_official)` |
| severity | rate&lt;0.15 → high；否则 medium |
| evidence_schema | `{geo_run_id, mention_rate, N, M, metric_grade, coverages}` |
| finding_identity | `site + GEO-MENTION-001 + geo_run_id` |
| suggestion_template | 「Run {geo_run_id} 品牌提及率 {mention_rate}（N={N}）。请对照问题库补充可被引用的官方说明。」 |
| limitations | 人工采集偏差；非 AI 排名 |

### GEO-CITE-VIS-001 low_citation_visibility

| 字段 | 定义 |
| --- | --- |
| rule_id | `GEO-CITE-VIS-001` |
| causal_layer | `geo_observation` |
| required_sources | Citation Visibility；Nc |
| input_fields | C, Nc, CitationEvidenceCoverage, metric_grade |
| query_semantics | Visibility official 且 C/Nc &lt; 0.2 → open |
| time_window | 该 run |
| threshold | **0.2** |
| threshold_config | `geo.rules.GEO-CITE-VIS-001.min_vis` |
| minimum_sample | min_cite=**5** |
| data_quality_gate | grade≠official 或 Nc&lt;min_cite → blocked |
| severity | medium |
| evidence_schema | `{geo_run_id, C, Nc, visibility, evidence_coverage}` |
| finding_identity | `site + GEO-CITE-VIS-001 + geo_run_id` |
| suggestion_template | 「本站可见引用率 {visibility}（C={C}, Nc={Nc}）。请增加可验证引用。」 |
| limitations | unresolved 不进分母 |

### GEO-CITE-CONV-001 low_citation_conversion

| 字段 | 定义 |
| --- | --- |
| rule_id | `GEO-CITE-CONV-001` |
| causal_layer | `geo_observation` |
| required_sources | Conversion = Cm/Mc |
| input_fields | Cm, Mc, M, metric_grade |
| query_semantics | Conversion official 且 Cm/Mc &lt; 0.4 → open |
| time_window | 该 run |
| threshold | **0.4** |
| threshold_config | `geo.rules.GEO-CITE-CONV-001.min_conv` |
| minimum_sample | Mc≥**5** |
| data_quality_gate | Mc=0 → insufficient；grade≠official → blocked |
| severity | medium |
| evidence_schema | `{geo_run_id, Cm, Mc, conversion, M}` |
| finding_identity | `site + GEO-CITE-CONV-001 + geo_run_id` |
| suggestion_template | 「提及且引用已确认时的本站引用转化率 {conversion}（Cm={Cm}, Mc={Mc}）。」 |
| limitations | 与 Visibility 不同 |

### GEO-COMP-MENTION-001 high_competitor_mention_rate

| 字段 | 定义 |
| --- | --- |
| rule_id | `GEO-COMP-MENTION-001` |
| causal_layer | `geo_observation` |
| required_sources | Competitor Mention Rate |
| input_fields | K, N, metric_grade |
| query_semantics | Competitor official 且 K/N &gt; 0.5 → open |
| time_window | 该 run |
| threshold | **0.5** |
| threshold_config | `geo.rules.GEO-COMP-MENTION-001.max_comp` |
| minimum_sample | min_n=**10** |
| data_quality_gate | grade≠official → blocked |
| severity | medium |
| evidence_schema | `{geo_run_id, K, N, competitor_mention_rate}` |
| finding_identity | `site + GEO-COMP-MENTION-001 + geo_run_id` |
| suggestion_template | 「竞品提及率 {competitor_mention_rate}（K={K}, N={N}）；非 SOV。」 |
| limitations | 非 SOV |

---

## 3. Official 门槛（OQ6）

Mention / Competitor：complete + Answer≥0.8 + Parse≥0.8 + 每平台≥0.6 + N≥10。  
Citation：上述 + EvidenceCoverage≥0.8 + Nc 或 Mc≥5。

---

## 4. 与二期关系

不修改 R1–R3；层 6 在 SEO 链末；GEO findings 独立分组。
