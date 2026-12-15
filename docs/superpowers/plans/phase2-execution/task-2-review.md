# Task 2 Review: Evidence Builder

**Reviewer role:** Task-scoped gate (not merge review)  
**Base:** `781787501acb9523d65835f61ffc1011724437e8`  
**Head:** WORKING_TREE (uncommitted)  
**Artifacts reviewed:** `task-2-brief.md`, `task-2-report.md`, `task-2-diff.txt`, `apps/api/app/services/evidence_builder.py`, `apps/api/tests/test_evidence_builder.py`, `AI_DIAGNOSIS_RULES.md` §3.2/§9/§10, phase-1 `CrawlUrl` model  
**Date:** 2026-12-09

---

## 1. Spec compliance: **FAIL**

核心硬约束（一期表、不读 runtime `url_relations`、版本钉住清单、LPV stale 仅标不可用、缺日/unknown/缺行≠0 透传、§10 裁剪字段名、≤2MB 失败、无 LLM/无 finding 判定、无二期 migration）基本落地。  
**FAIL 原因：** brief 验收项「快照 JSON 可独立还原**全部**规则输入数值」未满足；若干规则必需输入缺失或恒为 null，历史复现无法仅靠冻结快照完成。

### Findings

#### Critical
（无）— 未发现读 `url_relations`、伪造截断、改一期冻结语义、或 LPV stale 整 run 失败。

#### Important

1. **验收「全部规则输入」缺口：R2-CTR 基线窗口未入快照**  
   - **Where:** `evidence_builder.py` `window_dates` / `_aggregate_gsc_*`（仅 `window_days`，默认 28）  
   - **Spec:** `AI_DIAGNOSIS_RULES.md` R2-CTR-001：`time_window` = 本期 28 日 + **基线 84 日回看**；`data_quality_gate` 要求本期与基线 coverage 均 complete；brief 验收要求快照可独立还原全部规则输入。  
   - **Why:** 冻结快照只有 28 日 GSC 聚合时，无法复算 `baseline_ctr`，历史报告复现会被迫回查当期表（违反证据不可变原则）。  
   - **Fix:** 装配并钉住基线窗口（默认 84）候选 query/url 聚合 + 对应 `source_date_coverage`；或在 T2 明确缩小验收口径并改 brief/计划（需产品确认）。当前实现与已勾选验收矛盾。

2. **验收缺口：R3-DROP 缺上一 LPV 快照**  
   - **Where:** `_load_lpv` / `snapshot_out["lpv"]` 仅当前 head 快照  
   - **Spec:** R3-DROP-001 `input_fields` = 上一 LPV 快照 vs 当前 head rankable 差集；`evidence_schema` 含 `prev_snapshot_id`。  
   - **Why:** 无 `prev` 钉住行集则掉榜规则无法只读冻结证据复算。  
   - **Fix:** 写入 `prev_page_value_snapshot_id` + 上期 rankable（或等价差集输入）并纳入 `input_manifest`/指纹。

3. **验收缺口：R3-CONTENT 所需 `word_count`/`h2_count` 恒为 null**  
   - **Where:** `_load_crawl` ~L546–548；一期 `CrawlUrl` 无 `word_count`/`h2_count`/`content_text`  
   - **Spec:** §10 要求这些键；R3-CONTENT-001 以字数+H2 为 input。Report 已自报 concern。  
   - **Why:** 键名合规但数值不可还原 → 内容规则要么永久 `insufficient_data`/blocked，要么违反「不回查源表」。属 T2 验收失败项，不完全是「以后再说」。  
   - **Fix:** 阻塞项需升级：一期补列/从可信来源派生，或正式修订 R3/§10；禁止假装快照已可复算内容规则。

4. **规则分组/品牌过滤输入未装配**  
   - **Where:** 快照无 `money_pages.category` / 页面类型组；无 `business_profiles.brand_name`（及品牌词配置）  
   - **Spec:** R3 同类型组比较；R2 品牌词过滤。  
   - **Why:** 引擎若只读快照无法做组内分位/品牌过滤。  
   - **Fix:** 按 §10「只存规则所需」最小集写入（money page 类型映射、品牌词钉住版本/列表）。

5. **GSC 可用性门禁仅看 `gsc_page`**  
   - **Where:** `_gsc_availability(gsc_page_cov)` ~L726；`gsc_query` / `gsc_query_page` coverage 未进入 `availability.gsc`  
   - **Spec:** §3.2 GSC 门禁对 gsc dataset；R2-CTR 明确本期+基线 complete。  
   - **Why:** query/query_page 缺日时仍可能 `availability.gsc.available=True`，规则级门禁误放行。  
   - **Fix:** 按规则所需 dataset 聚合 availability（或分 dataset 暴露，由引擎按 required_sources 判断），至少不要只看 page。

#### Minor

1. **时区：记录了 `sites.timezone`，但窗口未体现「按站点时区日」校验**  
   - `data_through_date` 由调用方传入后直接做日历平移；未校验/未对照 `timezone_at_write`。若调用方契约保证「已是站点日历日」可接受，但 brief 字面要求未在 builder 内落实或文档化。

2. **`unknown` 透传覆盖不完整（测试偏 LPV）**  
   - GA4 `row_result_status` 代码原样写入，但无 unknown 用例；GSC coverage `partial` 有测，GA4/query_page coverage 种子不完整。

---

## 2. Code quality: **FAIL**

结构清晰、TDD 轨迹（红→绿日志）可信、关键路径测试到位（版本钉、stale、缺日/缺行、指纹、runtime 异边、2MB、crawl 禁字段）。  
**FAIL 原因：** 快照自膨胀与 §10「只存所需」相悖，且有几处会误导后续引擎的语义/门禁实现。

### Findings

#### Important

1. **`input_manifest.content` 与顶层证据整块重复**  
   - **Where:** `build_evidence_snapshot` ~L778–796 把 lpv/gsc/ga4/crawl/inbound/coverage 再嵌进 `input_manifest`  
   - **Why:** 体积近乎翻倍，更容易误触 `snapshot_too_large`；也偏离 §10「只存规则所需聚合」。指纹应钉版本与内容指纹，不必复制整份证据。  
   - **Fix:** `input_manifest` 只保留版本/generation/hash/窗口等钉住项；内容区只保留一处。

2. **入度语义偏粗**  
   - **Where:** `inbound_counts_from_graph` 计所有非 `conflict` 边（含 `canonical`/`redirect`）  
   - **Why:** 一期图几乎只有 traversable 类型，「内链入度」规则语义可能被重定向/规范链边污染；测试也用这类边断言 `inbound_count==2`。  
   - **Fix:** 与 R3-LINK 冻结口径对齐（若仅计某种 `relation_type`，在此过滤并单测）；若一期确无 link 边，应在快照/limitations 显式标明代理口径，避免引擎当真实内链。

3. **爬取覆盖用 `MoneyPage.raw_url` 字符串精确匹配 `CrawlUrl.url`**  
   - **Where:** `_load_crawl` ~L506–538  
   - **Why:** host/slash/归一化不一致时 `coverage_ratio` 低估 → 误报 `crawl_no_data`。  
   - **Fix:** 优先按 `url_identity_id`（若 crawl 侧可解析）或与一期 crawler 同一规范化键对齐。

#### Minor

1. **LPV 过滤死分支**（`status == "unknown"` 已 `continue` 后再次判断）~L217–223。  
2. **测试未覆盖：** crawl ≥50% 门禁翻转、relation version 变更致指纹变化、非 UTC 站点窗口、GA4 unknown 行。  
3. **Report concern（测试库 5433）** 属环境说明，不阻 T2 代码本身，但 CI 需有可达 `TEST_DATABASE_URL`。

### Strengths

- 明确禁止 runtime `UrlRelation`；测试用 pin 后追加 runtime 边证明入度不跟随。  
- LPV stale → `availability.lpv.reason=lpv_stale`，其余来源仍装配。  
- GSC 缺 coverage 日 / 缺行不写 `impressions=0`；partial status 透传。  
- crawl 页字段使用 `error`/`fetched_at`，禁止 `fail_reason`/`attempted_at`。  
- 版本钉住清单键齐全；`snapshot_too_large` 不截断。  
- 无二期表/ORM/规则引擎/LLM。

---

## 3. Overall: **REQUEST_CHANGES**

**Reasoning:** 硬约束与主路径装配质量够用，但 brief 已勾选的验收「可独立还原全部规则输入」与实现不符（84 日基线、上期 LPV、内容字数/H2、品牌/页面类型、GSC 多 dataset 门禁）。另有 `input_manifest` 双份内容的体积问题。修完 Important 项（或正式下调并改写验收口径）后再过 T2 门禁。

**Suggested next steps (implementer):**
1. 补齐规则最小输入集（至少：GSC 基线窗、prev LPV、品牌词钉住、money page 类型；内容指标有真实来源或修订规格）。  
2. 收敛 `input_manifest`，去掉与顶层重复的 content 块。  
3. 修正/分层 GSC availability；明确入度 relation_type 口径。  
4. 增补对应该修复的聚焦测试后重跑 `tests/test_evidence_builder.py`。
