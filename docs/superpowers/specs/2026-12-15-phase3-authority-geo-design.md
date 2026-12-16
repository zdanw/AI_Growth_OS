# AI Growth OS — Authority & GEO Engine（第三期）设计规格

**日期：** 2026-12-16  
**状态：** **草案 v0.4 — 第三轮评审 APPROVE_WITH_CHANGES 已纳入；M0 未冻结，禁止业务代码**  
**范围：** 子项目 C — Authority & GEO Engine  
**配套：** `plans/2026-12-15-phase3-authority-geo.md` · `plans/phase3-execution/`  
**评审：** r1 `reviews/2026-12-16-phase3-authority-geo-review.md` · r2 `...-review-r2.md` · r3 `...-review-r3.md`

**v0.4 相对 v0.3（第三轮；只修契约，不扩产品）：**

1. Citation：**独立分母** \(N_c\)/\(M_c\) + `citation_status` + **CitationEvidenceCoverage** + **指标级** `metric_grade`。  
2. **GSC MVP 永不产出 `observed_zero`**（仅 `observed_with_links` / `not_in_sample` / `unknown`）。  
3. Coverage **隔离键**含 `extraction_scope_hash`；边 **freshness** 与 import_mode 联动。  
4. Agent 迁移：**先可空列→回填→再 NOT NULL**；兼容期 **`finding_id` 可空** 以允许 GEO 行。  
5. （P1 写入规格）GEO **槽位状态机** pending/captured/unavailable/skipped。  
6. **冻结条件统一**：OQ1–OQ7 **全部**关闭 + 冻结包落盘（OQ3/OQ7 本版可关）。

**决策摘要：**

| # | 决策 | 选择 |
| --- | --- | --- |
| D1–D11 | 同 v0.3 | 分期 / GSC CSV / HITL / import_mode / cited_urls MVP … |
| D12 | GSC `observed_zero` | **MVP 禁止**；仅完整覆盖证明的未来 provider 可开（P2） |
| D13 | Citation 分母 | 仅用 **已确认**引用状态的槽位；unresolved 进 EvidenceCoverage，不进 Visibility/Conversion 分母 |
| D14 | 指标级 grade | Mention / Citation* / Competitor 各自 `metric_grade`；run 级仅为汇总 |
| D15 | Coverage 主键维度 | `site_id + source_provider + extraction_scope_hash + competitor_key? + generation` |
| D16 | Agent 迁移顺序 | 可空新增 → 回填 → 放宽旧 finding_id → 双写 → NOT NULL/CHECK/新 UK → 删旧 |

---

## 1. 目标与成功标准（增量）

在 v0.3 成功标准上追加：

- Citation Visibility/Conversion **不得**把 unresolved 当「无引用」。  
- GSC 导入路径断言：零 `observed_zero` 行（夹具）。  
- `backlink_coverage` 按 scope_hash 隔离，后一批不同 scope 不覆盖前一批 coverage 头。  
- incremental 边带 freshness；过期 → R4 `blocked`/降级，不得报「当前外链良好」。  
- GEO 任务可在兼容期插入而**无需**伪造 SEO `finding_id`。  
- M0 冻结要求 **OQ1–OQ7 全关**。

---

## 2–3. 范围 / 架构

同 v0.3。红线追加：GSC 禁止无依据 `observed_zero`；Citation 分母排除 unresolved。

---

## 4. 核心数据流

### 4.1–4.2 外链导入（D10 + D15 + 新鲜度）

`import_mode`：`full_snapshot` | `incremental_merge`（语义同 v0.3）。

**必填元数据追加：** `extraction_scope`（结构化 JSON）→ 规范哈希 **`extraction_scope_hash`**（算法进字典；含导出视图/过滤器/目标集合描述）。

**Coverage / generation 隔离 UK（冻结）：**

```
(site_id, source_provider, extraction_scope_hash, coalesce(competitor_key,''), generation)
```

「当前头」按同一隔离键取 max(generation)，**禁止**仅按 `(site_id, source_provider)` 覆盖。

**边时间与新鲜度（P0）：**

| 字段 | 含义 |
| --- | --- |
| `first_observed_at` | 本系统**首次**将该边写入任一 generation 的时间（非 Google 真实发现日） |
| `last_observed_at` | 最近一次导入**再次观测到**该边的时间 |
| `last_seen_at_source` | **仅当**源文件提供「最后可见」类字段时填写；否则 NULL |
| `freshness_status` | `fresh` / `stale` / `unknown`（规则见下） |

**禁止**用 `imported_at`（job 时间）冒充外链出现时间。

**freshness 判定（与 mode 联动）：**

| mode | fresh 条件（默认阈值可配置） |
| --- | --- |
| `full_snapshot` | job.`source_snapshot_date`（或等价）距站点「今天」≤ τ_snap（默认 30d）且该边属于该 generation |
| `incremental_merge` | `last_observed_at` 距今天 ≤ τ_edge（默认 90d） |

过期：R4 对该边/页输出 `blocked(backlink_stale)` 或降 severity，**不得**给出「当前外链状况良好」。

GSC 默认：`full_snapshot` + `is_sampled=true`。

### 4.3 诊断

物化块含：page_observation_status、scope_hash、freshness 摘要、域计数（仅 fresh+allowed 状态）。

### 4.4 GEO 采集（含 P1 槽位机 · 写入规格）

槽位 `(question_id, platform)` 状态：

| 状态 | 含义 |
| --- | --- |
| `pending` | 未处理 |
| `captured` | 已采集回答（含 cited_urls 可空） |
| `unavailable` | 平台无法提供 |
| `skipped` | 经人工授权跳过 |

- 全部槽位 ∈ 终态 {captured, unavailable, skipped} → 允许 `completion_status=complete`。  
- 仍有 `pending` 时关闭 → **强制** `partial`。  
- complete **不**蕴含 Coverage 达标；Coverage 不达标 → 相关 metric 为 observational。

粘贴：`answer_text` + `cited_urls[]` + 解析产出 `citation_status` 等（§5.2）。

### 4.5 Agent

同 v0.3 目标态；迁移顺序见 §5.4（v0.4 修正）。

---

## 5. 数据模型

### 5.1 外链

表同 v0.3，另：

- `backlink_coverage` / edges：**必须**带 `extraction_scope_hash`。  
- edges：`first_observed_at`、`last_observed_at`、`last_seen_at_source`、`freshness_status`。

#### 5.1.1 `page_observation_status`（v0.4 收紧 · D12）

| 状态 | GSC UI CSV（MVP） | 未来「完整覆盖证明」provider |
| --- | --- | --- |
| `observed_with_links` | 允许 | 允许 |
| `not_in_sample` | 允许（缺行默认） | 按契约 |
| `unknown` | 允许 | 允许 |
| `observed_zero` | **禁止产出** | 仅当契约证明全集覆盖后允许 |

手工 target URL 清单、`manual_csv`、竞品 CSV：**不得单独**证明 `observed_zero`。  
**OQ7 关闭：** GSC MVP = 永不 `observed_zero`。

R4-NEED：仅 `observed_with_links`（及非 GSC 且契约允许的 `observed_zero`）；`not_in_sample`/`unknown` → 不 hit。

### 5.2 GEO

`geo_raw_answers` / 解析结果追加：

| 字段 | 说明 |
| --- | --- |
| `cited_urls` | JSONB，MVP |
| `citation_status` | `confirmed_site` / `confirmed_none` / `unresolved` |
| `citation_evidence_source` | e.g. `cited_urls` / `answer_text` / `manual` / `none` |
| `citation_verified_at` | 确认时间（解析或人工） |
| `slot_status` | pending/captured/unavailable/skipped |

**判定：**  
- confirmed_site：可验证本站 URL（优先 cited_urls，其次文本）。  
- confirmed_none：有足够证据判定无本站引用（契约定义；禁止「无 URL 列表」默认 none）。  
- 否则 **unresolved**（含空 cited_urls 且文本无法确认）。

### 5.4 Agent 迁移（v0.4 可执行顺序 · D16）

对照二期：`finding_id NOT NULL` + 部分 UK `(site_id, finding_id, task_type)`。

**阶段（M0 字典逐条可测；实现 M3）：**

| 步 | 动作 |
| --- | --- |
| A | 新增 **可空** `source_kind`、`seo_finding_id`、`geo_finding_id` + 可空 FK（尚不 NOT NULL） |
| B | 回填既有行：`source_kind=seo_finding`，`seo_finding_id=finding_id` |
| C | 校验回填完整；**将 `finding_id` 改为可空**（或并行部署开关后改） |
| D | 应用双读双写：`agent_orchestrator`、routes_agent、suggestion worker、批量编排、审计、重试；SEO 写新旧字段；**GEO 只写 geo 字段，finding_id=NULL** |
| E | 加来源 CHECK（恰好一源）；`source_kind` SET NOT NULL；建 **两套部分 UK**（同 v0.3 SQL） |
| F | 全实例切换完成后删除旧 `finding_id` 与旧 UK（可另迁） |

**兼容窗口硬约束：** 在步 C 完成前，**禁止**插入 GEO 任务到生产表。步 C–E 为唯一允许 GEO 写入窗口。

---

## 6. 规则

R4：叠加 freshness 门禁；GSC 路径无 observed_zero。  
GEO findings：按 **各指标** `metric_grade=official` 触发，不要求 run 内全部指标 official。

---

## 7. GEO 指标口径（v0.4）

### 7.1 集合

- \(E, A, S, N=S\) 同 v0.3（采集/解析）。  
- \(M\) = 品牌提及槽位（parse ok）。  
- 对每槽位 `citation_status` ∈ {confirmed_site, confirmed_none, unresolved}。  
- \(N_c\) = citation_status ∈ {confirmed_site, confirmed_none} 的槽位数。  
- \(M_c\) = 品牌提及 **且** citation 已确认的槽位数。  
- \(C\) = confirmed_site 槽位数。  
- \(C_M\) = 品牌提及 ∧ confirmed_site。  
- \(K\) = 竞品提及（分母仍用 \(N\)，与 citation 无关）。  

### 7.2 Completion / Answer / Parse Coverage

同 v0.3；槽位终态规则见 §4.4。

### 7.3 比率

| 指标 | 公式 | 分母排除 |
| --- | --- | --- |
| AI Mention Rate | \(M / N\) | — |
| **CitationEvidenceCoverage** | \(N_c / N\) | — |
| AI Citation Visibility | \(C / N_c\)（\(N_c=0\) → null） | unresolved |
| Citation Conversion | \(C_M / M_c\)（\(M_c=0\) → null；≤1） | 提及但 citation unresolved |
| Competitor Mention Rate | \(K / N\) | — |

**禁止** Visibility = \(C/N\) 或 Conversion = \(C_M/M\)（会把 unresolved 当负面）。

### 7.4 指标级 `metric_grade`（D14）

每个比率指标独立：

- **Mention official：** Completion complete + Answer/Parse 门槛（同 v0.3 五条件中与采集相关的）+ \(N\)≥min。  
- **Citation Visibility / Conversion official：** 上述 + CitationEvidenceCoverage ≥ τ_cite（默认 **0.8**）+ \(N_c\) 或 \(M_c\)≥min_cite。  
- **Competitor official：** 同 Mention 门槛。  

Run 级可展示「最低 grade」摘要，**不得**用单一 run.official 覆盖 Citation 实为 observational 的情况。

---

## 8–9. API / UI

API：metrics 返回 per-metric grade + EvidenceCoverage；imports 返回 scope_hash。  
UI：分指标徽标；粘贴 cited_urls；槽位状态；coverage 按 scope 展示。

---

## 10. 可靠性矩阵增量

- unresolved 不进 \(N_c\)；Visibility 夹具用 §7 例（2/12 而非 2/20）  
- GSC fixture 断言无 observed_zero  
- 两 scope 交替导入不互相覆盖 coverage 头  
- stale incremental 边 → R4 blocked  
- 迁移步 C 前插入 GEO → 失败；步 C 后 finding_id NULL 的 GEO 成功  
- 指标级 grade 不一致可共存  

---

## 11. 开放问题

| ID | 状态 |
| --- | --- |
| OQ1 GSC 列映射+样例 | **开放**（冻结前必关） |
| OQ2 platforms | **开放** |
| OQ3 Agent 路径 | **关闭** |
| OQ4 竞品 CSV 列 | **开放** |
| OQ5 R4 阈值/P25 | **开放** |
| OQ6 τ_*（含 τ_cite） | **开放**（默认 0.8/0.8/0.6/0.8） |
| OQ7 GSC observed_zero | **关闭（D12）** |

**冻结条件（统一）：** OQ1、OQ2、OQ4、OQ5、OQ6 **关闭** + OQ3/OQ7 已关 + §12 文件全部落盘 + 签字。  
Checklist / 总计划 / 本文 **必须同文**，禁止子集冻结。

---

## 12. M0 冻结包

DATA_DICTIONARY_PHASE3 · OPENAPI_PHASE3 · AI_DIAGNOSIS_RULES_PHASE3 · BACKLINK_IMPORT_CONTRACT · GEO_COLLECTION_CONTRACT · AGENT/CHAT 增量 · AUTHORITY_GEO_RELIABILITY_MATRIX · QUEUE/retention phase3 · fixtures。

须写入：§5.1.1 D12、§5.4 D16、§7 全套、scope_hash UK、freshness、槽位机、per-metric grade。

**下一交付优先序：** 完成本文 v0.4 后 **立即拆冻结文件与夹具**，勿再开 v0.5 功能轮。

---

## 13. 评审记录

| 轮次 | 结论 | 处置 |
| --- | --- | --- |
| v0.1 / v0.2 / v0.3 | APPROVE_WITH_CHANGES | 逐轮纳入 |
| v0.3 第三轮 | APPROVE_WITH_CHANGES（~8.2）；四 P0+统一 OQ | → **v0.4** |
| v0.4 | 待复审；**M0 NOT FROZEN** | 禁止实现 |

---

## 14. 复审阅读顺序

§7（Citation 分母）· §5.1.1 D12 · §4.2/5.1 scope+freshness · §5.4 D16 · §11 冻结条件 → 总计划 v0.4。
