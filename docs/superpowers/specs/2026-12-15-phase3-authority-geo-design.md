# AI Growth OS — Authority & GEO Engine（第三期）设计规格

**日期：** 2026-12-16  
**状态：** **草案 v0.3 — 二次评审 APPROVE_WITH_CHANGES 已纳入；M0 未冻结，禁止业务代码**  
**范围：** 子项目 C — Authority & GEO Engine（外链层 6 + GEO 可见度）  
**上游：** `计划.md` · 一期数据层 · 二期 AI Growth Engine  
**配套：** `plans/2026-12-15-phase3-authority-geo.md` · `plans/phase3-execution/`  
**评审：** v0.1→v0.2 见 `reviews/2026-12-16-phase3-authority-geo-review.md`；二次见 `reviews/2026-12-16-phase3-authority-geo-review-r2.md`

**v0.3 相对 v0.2（二次评审六项 P0，本轮只修契约、不扩产品）：**

1. **单页观测状态** `page_observation_status`：缺行 ≠ 零外链（默认 `not_in_sample`）。  
2. **拆开** Collection Completion / Answer Coverage / Parse Success Coverage；official 需整体+分平台+最小样本。  
3. **Citation Conversion** = \(C_M / M\)（\(C_M\)=提及∩引用）；Visibility 仍用 \(C/N\)。  
4. **导入模式** `full_snapshot` | `incremental_merge` + 边生命周期 / generation 语义。  
5. **Agent 多态**：分源部分唯一索引 + 分阶段迁移（含 orchestrator/API）。  
6. **MVP 必填** `cited_urls[]` 可验证引用证据；无证据 → `unresolved`，不默认无引用。

**决策摘要（勿静默改写）：**

| # | 决策 | 选择 |
| --- | --- | --- |
| D1 | 分期 | 同期限；M1/M2 可并行夹具、分别验收；M3 两者 PASS |
| D2 | 外链数据 | GSC UI 导出（抽样）+ 竞品 CSV；覆盖元数据强制 |
| D3 | 外链深度 | 本站观测 + 候选机会；无 outreach |
| D4 | GEO 采集 | 人工粘贴；MVP 10–15×2 |
| D5 | GEO 指标 | Mention · Citation Visibility · Citation Conversion(\(C_M/M\)) · Competitor Mention Rate · Answer/Parse Coverage |
| D6 | 文档结构 | 设计 + 总执行 + phase3-execution |
| D7 | 红线 | HITL；零自动外联/发布 |
| D8 | GEO↔Agent | `geo_findings` + `source_kind` 多态 |
| D9 | 证据 | 方案 B 物化 |
| D10 | 导入模式 | **必选** `import_mode∈{full_snapshot,incremental_merge}`（§4.2） |
| D11 | Citation 证据 | **MVP** 槽位 `cited_urls[]`（§5.2） |

---

## 1. 背景与目标

交付**可验证、可追踪、可解释、可进入 Agent 行动建议**的 Authority & AI Visibility 观测——非全网外链真相、非全自动 GEO。

### 1.1 阶段边界

```
1 Website Intelligence → 2 AI Growth Engine → 3 Authority & GEO（本期）
4 Content Depth（不纳入） → 5 Automated Growth（禁止）
```

### 1.2 成功标准（P0）

1. 层 6 真规则；`not_in_sample` 页不得当 `observed_zero` 触发 NEED。  
2. 文案禁止「未在 CSV ⇒ 无外链」。  
3. GAP = **候选外链机会**。  
4. GEO official 仅当 Completion + Answer/Parse 覆盖门槛（含分平台）+ min_sample。  
5. Conversion 永不因 \(C\not\subseteq M\) 超过 100%（用 \(C_M\)）。  
6. generation/import_mode 语义可测；历史报告靠物化块复算。  
7. Agent：两套部分唯一索引；迁移五阶段写清；orchestrator 同步。  
8. 无 `cited_urls` 且文本无法确认 → citation=`unresolved`。  
9. M1/M2 分别验收；M3 收口。

### 1.3 优先级

| 级 | 内容 |
| --- | --- |
| **P0** | 本文 + M0 冻结包 + M1/M2/M3 |
| **P1** | model_version/search_mode 趋势分层；人工校正 UI；真 SOV；gsc_api；报告导出 |
| **P2** | 付费外链库；AI Referral；outreach；全自动 GEO |

---

## 2. 范围与红线

### 2.1 做什么 / 2.2 不做什么

同 v0.2（外链数据面、层 6、GEO、geo_findings、Agent 多态、Visibility）。  
不做：自动改站/外联、付费库、全自动 AI 采集、破坏一/二期 HITL。

### 2.3 红线

1. HITL。  
2. 观测 ≠ 因果。  
3. **页面不在导出中 ⇒ `not_in_sample`，禁止默认 `observed_zero`。**  
4. GAP = 候选机会。  
5. observational 不得冒充 official。  
6. 无验证 citation 证据 ⇒ 不记「无引用」。

---

## 3. 架构

```
Backlink Ingest（import_mode + page观测） · GEO Collection（cited_urls MVP）
Diagnosis R4（只读物化证据） · geo_findings · Agent（source_kind + 双部分 UK）
```

职责矩阵同 v0.2；Chat 仅解释已入库且 grade 允许的事实。

**二期硬约束：** `causal_layer∈[1,6]`；旧 `finding_id` NOT NULL + 部分 UK——三期用 §5.4 增量迁移，**不**把 GEO 塞进层 6/7。

---

## 4. 核心数据流

### 4.1 GSC 抽样

Links 报告为抽样；API 无完整明细。文案：**「GSC 外链导入（抽样）」**。  
`source_provider`：`gsc` | `competitor_csv` | `manual_csv` |（P1）`gsc_api`。

### 4.2 外链导入（D10 · generation 语义）

每次 import job **必须**声明：

| `import_mode` | 语义 | 边生命周期 |
| --- | --- | --- |
| **`full_snapshot`** | 本 generation = 该次导出/文件的**完整观测快照**（在 `extraction_scope` 内） | 仅以本文件出现的边构成 generation G；**未出现 ≠ 删除全网边**；仅表示「本快照未观测到」。上一 generation 的边不自动并入 G |
| **`incremental_merge`** | 在上一 published generation 上合并本文件 | UPSERT 命中边更新 `last_seen_at`；新边 `first_seen_at`；**文件未出现的旧边保留**，不得视为删除。GSC 抽样默认**禁止**用「缺失」推断失效 |

**公共字段：** `source_provider`、`source_snapshot_date`、`extraction_scope`、`is_sampled`、`import_mode`、`normalization_version`、fingerprint、`imported_at`。

**流：**

```
POST /backlinks/imports（含 import_mode）
→ 解析/规范化
→ 按模式写入 generation G 的边集 + first_seen/last_seen
→ 构建 page 观测索引（§5.1.1）
→ 更新 coverage
→ audit
```

GSC 导出默认：`import_mode=full_snapshot` 且 `is_sampled=true`（可配置，但不得静默改成「缺失即删除」的 merge）。

### 4.3 诊断（方案 B）

Evidence Builder 物化：按页 `page_observation_status`、distinct from_domain（仅 `observed_*`）、组统计、覆盖元数据、边引用 ID（裁剪，遵守二期快照体积上限）。  
R4 只读物化块；历史报告禁止回查当前 edges。

### 4.4 GEO 采集

```
run 创建 → expected_slots 冻结
→ 粘贴 answer_text + cited_urls[]（可空但影响 citation 判定）
→ close：completion_status = complete|partial（=采集是否结束，与覆盖率解耦）
→ parse → snapshot
→ 计算 Answer Coverage / Parse Success Coverage / 四指标
→ metrics_grade
→ geo_findings（可选）
```

### 4.5 Agent

`source_kind` 恰好一个来源 → suggestion → 审批 → 人工完成。

---

## 5. 数据模型概览

### 5.1 外链表

| 表 | 要点 |
| --- | --- |
| `backlink_import_jobs` | §4.2 全部元数据 + `import_mode` + 状态机 |
| `backlink_edges` | generation、import_job_id、first_seen_at、last_seen_at、from/to… |
| `backlink_page_observations` | **(site_id, generation, url_identity_id)** → `page_observation_status`（§5.1.1） |
| `backlink_coverage` | generation、row_count、is_sampled、import_mode、coverage_status… |
| `backlink_competitor_sets` | competitor_key、generation、provider |

#### 5.1.1 单页观测状态（二次评审 P0-1 · 冻结）

| `page_observation_status` | 含义 | 判定（权威） |
| --- | --- | --- |
| `observed_with_links` | 页在有效观测数据中且存在 ≥1 条指向该页的边 | to_url 映射到该 identity 且边∈本 generation |
| `observed_zero` | **有可靠依据**证明「本观测范围内为零」 | **仅当** extraction_scope/导入契约声明该页在「应观测集合」内（如目标 URL 列表显式包含该 money page）且边数为 0。GSC 仅抽样导出、页未出现 → **不得**用此状态 |
| `not_in_sample` | 页未进入本次抽样/文件 | **默认**：money/目标页未出现在本 generation 的任何 to_url → `not_in_sample` |
| `unknown` | 无法映射 identity / 规范化失败等 | 映射失败或数据损坏 |

**硬规则：** R4-LINK-NEED-001 **仅**对 `observed_with_links` 与（契约允许的）`observed_zero` 评估「过少」；对 `not_in_sample` / `unknown` → `blocked` 或跳过并记 `insufficient_coverage`，**禁止**当零外链 hit。

规则输出层可继续用聚合 `observation_status`，但必须能追溯到 per-page `page_observation_status`。

### 5.2 GEO 表

| 表 | 要点 |
| --- | --- |
| `geo_question_bank_versions` | 不可变；MVP 10–15 题 |
| `geo_collection_runs` | expected_slots、completion_status、snapshot_id、覆盖率缓存 |
| `geo_raw_answers` | write-once；环境元数据；**`cited_urls JSONB NOT NULL DEFAULT '[]'`**；`citations_verified` bool；`parser_version` |
| `geo_run_result_snapshots` | 不可变 |
| `geo_findings` | 无 causal_layer 1–6 |

**环境元数据：**  
P0：platform、question_id/version、locale、language、captured_at、parser_version、**cited_urls**、citations_verified  
P1：model_version、search_mode、account_context、人工校正（保留原始解析）

**Citation 判定（MVP）：**  
- 有可验证引用：`cited_urls` 非空经 URL 校验，或文本中可确认本站 URL → 可计 C / \(C_M\)  
- 否则 citation 维度 = **`unresolved`**，**不得**记入「无引用」分子/分母的负面结论（Visibility/Conversion 的分母规则见 §7）

### 5.3 证据钉住

同 v0.2 方案 B；物化块含 per-page `page_observation_status` 摘要。裁剪规则写入矩阵（二期 ~2MB 上限）。

### 5.4 Agent 来源多态 + 并发约束（二次 P0-5）

**列：**

```
source_kind ∈ {seo_finding, geo_finding} NOT NULL
seo_finding_id NULLABLE  -- 复合 FK → diagnosis_findings
geo_finding_id NULLABLE  -- 复合 FK → geo_findings
CHECK: 恰好一个非空且与 kind 一致
```

**部分唯一索引（活动任务；替代单一 finding_id UK）：**

```sql
-- SEO
UNIQUE (site_id, seo_finding_id, task_type)
WHERE source_kind = 'seo_finding'
  AND status IN ('proposed','approved','blocked');

-- GEO
UNIQUE (site_id, geo_finding_id, task_type)
WHERE source_kind = 'geo_finding'
  AND status IN ('proposed','approved','blocked');
```

**禁止**依赖 `UNIQUE(site_id, seo_finding_id, geo_finding_id, task_type)`（PG 对 NULL 不防重）。

**五阶段迁移（字典冻结，实现于 M3，设计于 M0）：**

1. 加列 + FK + CHECK（旧 `finding_id` 仍在）。  
2. 回填：`source_kind='seo_finding'`, `seo_finding_id=finding_id`。  
3. 双读/双写：API、`agent_orchestrator`、suggestion worker、批量编排、审计、重试全部兼容新旧。  
4. 建新部分 UK；校验零违规行。  
5. 确认无代码读旧 `finding_id` 后，删旧列/旧 UK（单独迁移，可延后到 M3 末）。

**task_type 扩展：** `backlink_need_brief` · `backlink_opportunity_brief` · `geo_mention_brief` · `geo_citation_brief` · `geo_competitor_brief`（及既有三类保留）。

---

## 6. 规则摘要

### 6.1 R4

| rule_id | 要点 |
| --- | --- |
| `R4-LINK-NEED-001` | 仅 `observed_with_links` / 合法 `observed_zero`；同组=`money_pages.category`；P25+LPV；`not_in_sample`→不 hit |
| `R4-LINK-GAP-001` | 候选机会；provider 不可比写入 limitations |

P25：零值参与；并列分位数规则写入 `AI_DIAGNOSIS_RULES_PHASE3`（P1 细节可附默认：nearest-rank）。

### 6.2 GEO findings

依赖 `metrics_grade=official` 的 run；Mention / Cite-Vis / Cite-Conv / Comp-Mention。  
`unresolved` citation 槽位不计入「无引用」类 hit。

---

## 7. GEO 指标口径（v0.3 冻结）

### 7.1 集合

- \(E\) = expected_slots（创建时冻结）  
- \(A\) = 已粘贴原始回答的槽位数（有 `answer_text`）  
- \(S\) = `parse_status=ok` 的槽位数  
- \(N = S\)（比率分母；仅 ok）  
- \(M\) = 品牌提及槽位  
- \(C\) = 本站引用槽位（**仅 citation 判定为 confirmed**，不含 unresolved）  
- \(C_M\) = **同时**品牌提及 ∧ 本站引用 confirmed 的槽位  
- \(K\) = 任一竞品提及槽位  

### 7.2 三个正交概念（二次 P0-2）

| 概念 | 定义 |
| --- | --- |
| **Collection Completion** | `completion_status`：本轮采集是否结束（`complete`=运营关闭且槽位策略满足契约；**不**蕴含覆盖率=100%） |
| **Answer Coverage** | \(A / E\)（整体 + **每 platform**） |
| **Parse Success Coverage** | \(S / E\)（整体 + **每 platform**） |

> 修正 v0.2 错误：不再定义「complete ⇒ Coverage=1」；complete 与覆盖率解耦。

### 7.3 比率指标

| 指标 | 公式 |
| --- | --- |
| AI Mention Rate | \(M / N\)（\(N>0\)） |
| AI Citation Visibility | \(C / N\) |
| Citation Conversion Rate | \(C_M / M\)（\(M=0\) → null/insufficient；**上界 ≤1**） |
| Competitor Mention Rate | \(K / N\) |

### 7.4 `metrics_grade=official`（同时满足）

1. `completion_status=complete`（采集已正式关闭，非中途草稿）  
2. 整体 Answer Coverage ≥ τ_answer（默认 **0.8**）  
3. 整体 Parse Success Coverage ≥ τ_parse（默认 **0.8**）  
4. **每一个**选定 platform：Answer Coverage ≥ τ_plat（默认 **0.6**）且 Parse Success ≥ τ_plat  
5. \(N\) ≥ minimum_sample（默认按题×平台配置，如 ≥10）  

否则 `observational`。阈值进 `geo_question_bank` / rule_config 版本，禁止静默改。

---

## 8. API 概览

`/api/v1/sites/{site_id}`：backlinks imports（**必填 import_mode**）· edges · page-observations · coverage · opportunities；geo banks/runs/answers（**cited_urls**）/metrics/findings；diagnosis；agent（source_kind）。

CSV：大小/编码/列/URL 校验与拒绝码写入 `BACKLINK_IMPORT_CONTRACT`（P0 契约，实现细节 M0）。

---

## 9. 前端

Diagnosis：层 6 + `page_observation_status` 可读。  
Visibility：Completion vs 两种 Coverage；四指标；official 徽标；粘贴区 **引用 URL 列表**。  
Data Sources：抽样 + import_mode 明示。

---

## 10. 可靠性矩阵增量（相对 v0.2）

- 页不在 CSV → `not_in_sample`，NEED 不 hit  
- complete 且 Answer Coverage&lt;τ → 非 official  
- 单平台覆盖不足 → 非 official  
- \(C>M\) 时 Conversion 仍 ≤1（用 \(C_M\)）  
- full_snapshot 不删除旧 generation 边语义夹具  
- incremental_merge 保留未出现旧边  
- Agent 双 NULL/双非空/跨 kind 失败；两套部分 UK 防并发双任务  
- 无 cited_urls 且无文本 URL → unresolved，不记无引用  
- 证据物化体积裁剪  

---

## 11. 开放问题（冻结前）

| ID | 状态 |
| --- | --- |
| OQ1 GSC 列映射+样例 | 开放 |
| OQ2 platforms 终值 | 开放（建议 chatgpt, gemini） |
| OQ3 Agent 路径 | **关闭**（§5.4） |
| OQ4 竞品 CSV 列 | 开放 |
| OQ5 R4 阈值/P25 细节 | 开放（写入规则规格） |
| OQ6 τ_answer/τ_parse/τ_plat | 默认 0.8/0.8/0.6，产品确认 |
| OQ7 `observed_zero` 的「应观测集合」如何进入 GSC 导入 | **须在 BACKLINK_IMPORT_CONTRACT 定义**（推荐：可选 target_url 列表；无列表则 GSC 全站仅 `observed_with_links`\|`not_in_sample`，**永不** `observed_zero`） |

---

## 12. M0 冻结包

同 v0.2 清单，并额外强制写入：

- `page_observation_status` 判定表  
- import_mode 生命周期  
- GEO Completion/Coverage 拆分与 official 五条件  
- \(C_M\) 公式  
- Agent 两套部分 UK + 五阶段迁移（点名 `agent_orchestrator` / routes / workers）  
- `cited_urls` MVP  

**冻结条件：** OQ1/2/4/7 关闭；文件全部落盘；**仍禁止**在冻结前写业务代码。

---

## 13. 评审记录

| 轮次 | 结论 | 处置 |
| --- | --- | --- |
| v0.1 | APPROVE_WITH_CHANGES | → v0.2 |
| v0.2 二次 | APPROVE_WITH_CHANGES（7.8/10）；六项契约 P0 | → **v0.3**（本文） |
| v0.3 | 待复审 / M0 包 | 未授权实现 |

**坚持不推翻：** 同期限；GSC CSV；人工 GEO；GEO 独立域；HITL；M1/M2/M3 路线。

---

## 14. 复审阅读顺序

§5.1.1 · §4.2 · §5.4 · §7 · §5.2 cited_urls → 总计划 v0.3 → 对照二期 agent 部分 UK。
