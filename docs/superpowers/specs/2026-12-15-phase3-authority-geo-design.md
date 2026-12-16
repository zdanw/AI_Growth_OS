# AI Growth OS — Authority & GEO Engine（第三期）设计规格

**日期：** 2026-12-15  
**状态：** **草案 v0.7 — 七轮：fingerprint 幂等按历史 published（不要求 current）；解析 staging≠不可变 snapshot；合法槽位 `geo_run_slots`；诊断/清理共用 coverage 锁；仍为 DRAFT，M0 未冻结，禁止业务代码**  
（v0.6：槽位 UNIQUE；指纹选 A 方向；证据 TTL。）  


**范围：** 子项目 C — Authority & GEO Engine（外链诊断因果链层 6 + GEO 可见度监测）  
**上游依据：**  
- 战略：`docs/superpowers/计划.md`（模块 G 外链 24–27；Citation Gap；Mention / Citation）  
- 一期：`specs/2026-11-30-data-foundation-design.md`（数据事实层；外链/GEO 为 P2）  
- 二期：`specs/2026-12-04-ai-growth-engine-design.md`（诊断/Chat/Agent；层 6 = `not_implemented`；GEO = 三期）  
**配套执行文档：** `plans/2026-12-15-phase3-authority-geo.md`  
**子计划目录：** `plans/phase3-execution/`（M1 外链 / M2 GEO 任务包）  
**仓库提示：** 与 `main` 上 Reddit Campaign「第三期」无关；**禁止**将本分支整树合并进 `main`。

**决策摘要（已与产品方锁定 + 二轮补丁，评审勿静默改写）：**

| # | 决策 | 选择 |
| --- | --- | --- |
| D1 | 分期结构 | 外链 + GEO **同一期**；**两个可独立验收里程碑**（先外链后 GEO） |
| D2 | 外链数据 | **GSC 来源外链 + CSV 导入**；每份导入须记 **导出类型 / 导出时间 / 覆盖说明**（不只 `gsc_export`） |
| D3 | 外链深度 | **本站诊断 + 竞品差集（表述为潜在机会）**；**不做** outreach |
| D4 | GEO 采集 | **人工粘贴**；采集 run 状态机；**部分关闭须暴露 coverage** |
| D5 | GEO 指标 P0 | **AI Mention Rate + AI Citation Rate + Competitor Mention Rate**（原「Competitor Share」更名，公式不变） |
| D6 | 文档结构 | 设计规格 + 总执行文档 + `phase3-execution/` |
| D7 | 红线继承 | HITL；AI 零站点写入；不自动外联 |
| D8 | 外链版本 | scope；首次 INSERT coverage；DB 单活跃；单调发布；整代；fingerprint **幂等选 A=历史任一 published 同指纹即返回原 job（不要求仍为 current）**；TTL↔证据；诊断/清理**同锁 coverage** |
| D9 | GEO 解析 | P0 仅确定性规则；禁止 raw→外部 LLM |
| D10 | GEO 基准门禁 | `ValidBenchmark = (completion_type=full) ∧ (coverage_rate≥阈值)`；`complete`≠数据完整 |
| D11 | GEO 可复现 | snapshot 钉住品牌/竞品/解析/归一化版本 |

---

## 1. 背景与目标

二期已交付：因果链诊断（层 1–5）、AI Chat（有据问答）、Agent 建议/审批编排。层 6 外链以 `R4-LINK-EXT` / `not_implemented` 占位；GEO 明确范围外。

第三期目标：在**不破坏一期/二期冻结语义**的前提下，补齐「权威与 AI 可见度」数据面与诊断面，使：

1. 诊断报告层 6 产出**可证据复算**的外链风险信号（替换占位）。  
2. 运营可导入竞品外链集，得到「竞品有、自己没有」的差集 findings。  
3. 运营可维护固定购买/品牌问题库，粘贴各 AI 平台回答，得到 Mention / Citation / **Competitor Mention Rate** 基准与 Citation Gap 行动清单（含覆盖率门禁）。  
4. 外链与 GEO findings 均可进入既有 Agent 审批流（只建议，不执行）。

### 1.1 阶段边界（锁定）

```
1 Website Intelligence          （一期，已完成）
2 AI Growth Engine              （二期，主路径有条件通过）
3 Authority & GEO Engine        （本期）
4 Content Depth / Crawl Metrics （候选：字数·H2·超链接入度 —— 不在本期）
5 Automated Growth              （远期：自动执行/自动发布 —— 本期禁止）
```

**说明：** 一期爬虫未持久化 `word_count`/`h2_count`、超链接 `relation_type=link` 导致 R3-CONTENT/R3-LINK 常 `blocked`。该缺口属**数据基础回补**，与外链/GEO 无硬依赖，**刻意不纳入三期**，避免再次「诊断引擎 + 改一期契约」绑死。评审若认为必须捆绑，须单独立项「一期半」并改 D1。

### 1.2 成功标准（P0）

1. **层 6 真规则：** 在具备本站外链覆盖的站点上，诊断 run 层 6 **不再**仅输出 `not_implemented`；至少一条 R4 规则可在夹具下 hit/miss/blocked。  
2. **竞品差集：** CSV 导入竞品外链集后，可产生「竞品有己无」类 finding，证据可复算。  
3. **GEO 三指标 + 覆盖率：** complete run 展示 Mention / Citation / Competitor Mention Rate，并展示 `coverage_rate` / `completion_type`；低于门槛不得伪装完整基准。  
4. **HITL：** 外链/GEO 建议任务走既有 `agent_tasks` 状态机；无自动外联路径。  
5. **证据钉住：** 外链按 **generation** 还原；GEO 按 result snapshot；历史报告不重查「当前混代」edges。  
6. **M1 / M2 可独立验收。**

### 1.3 优先级

| 级 | 内容 |
| --- | --- |
| **P0** | 本文必须项 + M0 冻结包 + M1 外链 + M2 GEO 三指标 + M3 编排/UI/验收 |
| **P1** | GSC Links **API** 自动同步（若官方可用）；半自动 GEO 采集器适配；定时外链同步提醒；报告导出 |
| **P2** | 付费外链库（Ahrefs 等）；AI Referral / Qualified Leads；outreach 工作流；多 Agent 分工 |

---

## 2. 产品范围与边界

### 2.1 做什么

| 能力 | 交付 |
| --- | --- |
| 本站外链数据面 | 导入/同步外链边到权威表；coverage/指纹；供证据装配 |
| 外链诊断（层 6） | 替换 `R4-LINK-EXT` 占位；高 LPV 页外链不足等风险信号 |
| 竞品外链差集 | CSV 导入竞品/目标链接集；差集 finding + 建议 brief |
| GEO 问题库 | 每站固定问题集（购买/品牌/竞品对比类）；版本化 |
| GEO 采集 run | 状态机；人工粘贴回答；解析 mention/citation；冻结结果快照 |
| GEO 指标与 Gap | Mention / Citation / Competitor Mention Rate + 覆盖率；Gap → findings 或并列报告 |
| 产品面 | Diagnosis 层 6 真数据；新页 **Visibility**（GEO）；Agent 任务类型扩展；Chat 可解释已入库事实 |

### 2.2 不做什么（范围外）

- 自动执行站内修改、自动发布、自动发外链/外联邮件。  
- 付费 SEO SaaS 外链库对接（P2）。  
- 全自动调用 ChatGPT/Gemini/Perplexity 等生成 GEO 回答（v1 禁止；状态机预留 collector 插件）。  
- AI Referral / Qualified Leads（依赖 GA4 渠道标注，D5 未选）。  
- 爬虫正文指标 / 超链接入度图（一期半候选）。  
- 改写一期 LPV / head_stale / 快照不可变语义；改写二期 HITL / claims 校验红线。  
- CRM、多租户计费。

### 2.3 产品语义红线

1. 「Agent」= 建议与审批编排；`completed` = 用户确认已**人工**完成。  
2. 外链/GEO 结论均为**风险信号 / 观测指标**，禁止表述为确定因果（「缺外链 ⇒ 排名差」）。  
3. GEO 未采集的平台/问题 → `insufficient_data` / 空态说明，**禁止**渲染成「AI 未提及品牌」。  
4. 竞品差集仅反映**已导入数据集**的差，不得暗示「全网外链真相」。

---

## 3. 架构与模块职责

```
React（既有七页 + Visibility）
   │
FastAPI ──┬── Backlink API（import / list / coverage）
          ├── GEO API（questions / runs / paste / metrics）
          ├── Diagnosis（证据扩展 + R4 真规则）
          ├── Agent / Chat（只读消费新事实）
   │
ARQ Worker ── backlink_import_parse ·（P1）backlink_gsc_sync · geo_parse_run
   │
PostgreSQL（权威）+ Redis（队列）
   │
只读：一期 GSC/GA4/LPV/Crawl + 二期 diagnosis/agent/chat
```

### 3.1 职责矩阵

| 模块 | 允许 | 禁止 |
| --- | --- | --- |
| **Backlink Ingest** | 写 `backlink_*`、import jobs、coverage | 写 LPV；调用 LLM；outreach |
| **GEO Collection** | 写问题库、run、raw answer、解析快照 | v1 自动调外部 AI；写站点业务配置 |
| **Diagnosis R4** | 读冻结证据；写层 6 findings | 调用 LLM；跳过上层因果链排序 |
| **GEO Metrics** | 按冻结 run 快照计算三指标；产出 Gap 行 | 用「未跑采集」推断无提及 |
| **Agent Manager** | 对外链/GEO finding 生成建议任务 | 否决诊断；自动执行 |
| **Chat** | 解释已入库外链/GEO 事实（claims 校验） | 编造未采集平台数据 |

**全局禁令（继承二期）：** 不存在 AI 输出直接写 `site_config_versions` / `business_profiles` / `money_pages` / `identity_rule_versions` / `url_relation_versions` / 外链表「人工完成态」的路径。外链表仅能由 ingest 管道与人工导入 API 写入。

### 3.2 与一/二期关系

- **只读消费**一期：`page_value_*`、`site_value_head`、`money_pages`、`business_profiles`、`source_date_coverage`、Google binding。  
- **扩展**二期：`evidence_builder` 钉住外链/GEO 版本；`rules_*` 替换层 6 占位；`agent_tasks.task_type` 增枚举；`DiagnosisPage` 层 6 UI；Chat 上下文白名单增源。  
- **一期/二期冻结文件零修改语义**；三期仅新增 `design-freeze/*_PHASE3*` 增量与运维增量。

---

## 4. 核心数据流

### 4.1 外链：GSC 现实约束（评审必读）

**事实：** 截至设计日，Google Search Console **公开 API 不以 Search Analytics 同等方式提供完整「外链明细」导出**（UI「链接」报告 ≠ 已文档化的稳定 Links API）。若强行承诺「OAuth 后全自动同步全部外链」，属于虚假范围。

**本期冻结口径（D2 落实）：**

| 来源 | `source` 值 | v1 状态 | 说明 |
| --- | --- | --- | --- |
| GSC UI 官方导出 CSV/表格 | `gsc_export` | **P0** | 主路径；**另存** `export_kind`（如 top_linking_sites / top_linked_pages）、`exported_at`、`coverage_notes`（抽样/截断说明） |
| 竞品/目标外链 CSV | `competitor_csv` / `target_csv` | **P0** | 差集专用；须声明 competitor_key |
| 未来官方 Links API | `gsc_api` | **P1 预留** | 同表；实现可空 |

产品文案写「GSC 外链（导入）」而非「已实时同步全部 Google 外链」。  
**GSC Links 有抽样与展示限制** → 诊断措辞只能是「导入集未观察到」，不能断言「站点不存在该外链」。

### 4.2 外链导入流

```
POST /backlinks/imports（multipart CSV + source + optional competitor_key）
→ import_job queued
→ Worker 解析/规范化 URL（复用一期 identity 规则只读映射到 url_identity_id，失败则 raw_url 保留 + unmatched）
→ UPSERT backlink_edges（幂等键见字典）
→ 更新 backlink_coverage / import fingerprint
→ audit_events
```

### 4.3 外链诊断流（层 6）

```
既有 POST /diagnosis/runs
→ Evidence Builder 增加 backlink 聚合块（钉 import_generation / coverage）
→ R4 规则评估（门禁：backlink coverage；可选 LPV fresh）
→ 层 6 findings（open / blocked / insufficient_data）
→ 不再发射 R4-LINK-EXT not_implemented（规则集版本升级后）
```

### 4.4 GEO 采集流

```
维护 geo_question_bank_versions（显式 publish）
→ POST /geo/runs（选择 bank_version + platforms[]）
→ run: open → collecting
→ 运营按 (question, platform) 粘贴回答：POST .../answers
→ 全部必填槽位满足 **或** 人工「关闭采集」（记 `completion_type=partial|full`）→ parsing
→ Worker **仅确定性规则**解析 mention / citation / competitor（**P0 禁止**将 raw answer 发往外部 LLM）
→ 写入不可变 geo_run_result_snapshot（含测量环境字段，见 §7.2）
→ run: complete
→ 指标 API 只读快照；若 `coverage_rate` &lt; 门槛 → 标记 `insufficient_coverage`（可算数但 UI/规则不得当完整基准）
```

**解析 P0 原则：** 品牌名取自 `business_profiles.profile_json.brand_name` + 别名；citation = 本站 domain / money URL；竞品名取自业务资料。不确定 → `unresolved`。  
**P1 才允许**可选本地/显式授权的 LLM 辅助标注，且须单独 egress 与用户确认。

### 4.5 建议流

复用二期：finding → suggestion（LLM purpose=`suggestion`）→ `agent_tasks` → 人工审批。  
新增 task_type（枚举冻结）：`backlink_gap_brief`、`backlink_need_brief`、`geo_citation_gap_brief`。

---

## 5. 数据模型概览（拟新增；字段级权威在 M0 `DATA_DICTIONARY_PHASE3.md`）

### 5.1 外链表（三轮：scope + 原子发布）

| 表 | 说明 |
| --- | --- |
| `backlink_import_jobs` | source、export_kind、exported_at、coverage_notes、fingerprint、状态、lease、generation；`competitor_key NOT NULL`（GSC=`''`） |
| `backlink_edges` | 同上 scope 键 + URLs；generation |
| `backlink_coverage` | 每 scope 一行；`current_generation` 可 NULL（未首次发布） |
| `backlink_competitor_sets` | competitor_key、label、generation、import_job_id |

**Coverage scope 键（一律 NOT NULL，用 `''` 占位）：**

| 维度 | 规则 |
| --- | --- |
| `site_id` | 必须 |
| `source` | 必须 |
| `export_kind` | GSC 必填枚举；竞品 CSV = `''` |
| `competitor_key` | GSC = `''`；竞品 CSV = 非空真实 key（禁止用 `''` 表示竞品） |
| UNIQUE | `(site_id, source, export_kind, competitor_key)` |

**Generation 发布协议（P0 — 七轮统一幂等 + 共享锁）：**

**A. 单活跃 + 代次（DB）：** jobs 上部分唯一索引限制同 scope `importing|pending_publish`；代次在锁住 **同一** `backlink_coverage` 行下单调 `+1`。

**B. 首次与后续发布：**

1. `INSERT coverage … ON CONFLICT DO NOTHING` 然后 `SELECT FOR UPDATE`（**禁止**对不存在行做 UPDATE 并把 rowcount=0 当成 superseded）。  
2. 写 edges（见下「Edges 唯一键」）。  
3. 同事务：`current_generation IS NULL OR < :g` → 发布；`>= :g` → job `superseded`。  
4. **Fingerprint 幂等（七轮 P0 — 统一 D8，消除与「须为 current」的矛盾）：**

```text
同 scope + 同 fingerprint + 历史上存在 status=published 的 job
  → 返回原 job（200 + 原 import_job_id / generation）
  → 不创建新 job
  → 不分配新 generation
  → 不修改 current_generation

仅当请求显式 force_reimport=true（管理员）
  → 允许新 job / 新 generation
  → 必须记录操作人 + 审计 reason
```

**禁止**把「`current_generation` 仍指向该代」当作幂等前提——否则旧 CSV 再传会新建代并**覆盖较新 current**。  
5. 整代替换（OQ5）；fingerprint **算法**见下。

**Fingerprint 输入（七轮 P1→字典）：** 规范化后哈希（建议 SHA-256 hex），至少包含：scope 四元组、`export_kind`/`exported_at`（若有）、**文件内容规范化字节**（行序稳定：按唯一键排序后再 hash）、`parser_version` / CSV 列映射版本。同一逻辑文件 → 同一指纹。

**Edges / CSV：**

| 规则 | 契约 |
| --- | --- |
| 同 generation edges 唯一键 | `UNIQUE (…, generation, from_url_norm, to_url_norm)`；**`from_url_norm`/`to_url_norm` NOT NULL**（空/无法规范化 → 该行拒绝入边，计 `rejected_row_count`，避免 PG UNIQUE 对 NULL 多行并存） |
| CSV 内重复 URL | 按唯一键 **去重保留首条**；`dedupe_dropped_count` |
| 导入失败 | **不**分配 generation；job → `failed` |
| 已 `superseded` | **禁止**重试发布 |
| 发布事务失败 | edges 与 coverage pointer **同事务回滚** |

**C. 旧代 TTL + 诊断/清理共享锁（七轮 P0）：**

导入发布、诊断钉证据、retention 清旧代 **必须竞争同一把锁：`backlink_coverage` 行 `FOR UPDATE`（或 SKIP LOCKED）**，不得只锁「候选 generation 元数据行」而与诊断各锁各的。

```text
Diagnosis:
  BEGIN
  → LOCK coverage/scope FOR UPDATE
  → read current_generation + edges
  → persist evidence reference（含 scope+generation）
  → COMMIT

Retention:
  BEGIN
  → LOCK 同一 coverage/scope FOR UPDATE SKIP LOCKED（未拿到则跳过）
  → 跳过 current_generation
  → check 未过期 evidence 引用
  → delete 合格旧代 edges；写 purged_at；必要时写 evidence_expired
  → COMMIT

Import publish: 同样先 LOCK 同一 coverage 行
```

| 项 | 契约 |
| --- | --- |
| 默认 TTL | 旧代 edges **365d**（自 `published_at`） |
| 引用查询 | 证据 `backlink_scopes[]` / 旁路表；清理前 `EXISTS` 未过期引用 |
| `evidence_expired` | **持久化**；强制 purge 时写入 |
| 强制删后 | 保留 generation 元数据 + fingerprint + `purged_at` |

### 5.2 GEO 表

| 表 | 说明 |
| --- | --- |
| `geo_question_bank_versions` | 不可变问题库版本 |
| `geo_collection_runs` | 创建时绑定 `bank_version_id`、**冻结** `platforms[]`、**冻结** `expected_slots`、状态机、lease、`result_snapshot_id`、`completion_type` |
| `geo_run_slots` | **合法槽位清单**（七轮 P0）：run 创建时物化；`UNIQUE(run_id, question_id, platform)`；仅这些槽位可答 |
| `geo_raw_answers` | FK→`geo_run_slots`（或等价强约束）；raw write-once；**禁止**答非本 run 槽位 |
| `geo_parse_results` | **可重试解析工作区**（七轮 P0）：按 `(raw_answer_id, parser_version)`；允许更新 parse_status；**不是**对外指标源 |
| `geo_run_result_snapshots` | **最终不可变**快照：单事务从 parse_results 固化；指标/coverage；§5.4 输入钉住 |

**合法槽位（七轮 P0）：**

- 创建 run：按当时 `bank_version` × 选定 `platforms` 插入 `geo_run_slots`；`expected_slots = COUNT(slots)` **冻结**，禁止事后按「当前题库」重算。  
- 提交 raw：`question_id`∈该 bank_version；`platform`∈该 run 冻结 platforms 且 NOT NULL + 枚举；否则 **422** `invalid_slot`。  
- `answered_slots` / `parsed_ok_slots`：只统计落在 `geo_run_slots` 上的唯一槽位。  
- 关闭 run：只认合法槽位。

**两层解析（七轮 P0 — 解决「不可变 snapshot vs 重试」矛盾）：**

1. **Staging：** Worker 写/更新 `geo_parse_results`；租约超时可重试同一行；失败不建第二「有效」结果。  
2. **Finalize：** 全部必填槽位解析结束（或 partial close 策略满足）→ **单事务** INSERT **唯一** `geo_run_result_snapshot`（run 上 partial unique / `result_snapshot_id` 一经非空不可改）+ 固化指标 + run→`complete`。重复 finalize → **409** 或幂等返回已有 snapshot。  
3. **历史报告 / 指标 API：** 只读最终 snapshot，不读 staging，不按当前 parser 重算。  
4. Raw answers：**write-once**；解析重试 **不**改 raw 行。

### 5.3 证据钉住增量（按 **完整 scope**，四轮 P0）

禁止只存「按 source 一个 generation」。冻结结构：

```json
"backlink_scopes": [
  {
    "site_id": "…",
    "source": "gsc_export",
    "export_kind": "top_linking_sites",
    "competitor_key": "",
    "generation": 11,
    "import_job_id": "…",
    "fingerprint": "…"
  },
  {
    "site_id": "…",
    "source": "competitor_csv",
    "export_kind": "",
    "competitor_key": "comp_a",
    "generation": 3,
    "import_job_id": "…",
    "fingerprint": "…"
  }
]
```

每条证据 **必须**含完整 scope 四元组 + site_id；禁止省略。

`R4-LINK-GAP-001` 必须同时钉住：**本站 scope 代** + **竞品 scope 代** + `competitor_set` 元数据版本。  
另：`geo_run_id` / `geo_result_snapshot_id`（若启用 GEO 规则）。

无覆盖：R4 → `blocked(backlink_coverage_missing)`，非 `not_implemented`。

### 5.4 GEO snapshot 输入配置钉住（三轮 P1→P0 建议升 P0）

除解析结果外，snapshot **必须**保存：

| 字段 | 用途 |
| --- | --- |
| `business_profile_version` / `fingerprint` | 业务资料版本 |
| `brand_alias_snapshot` | 品牌+别名列表 |
| `competitor_snapshot` | 竞品名列表 |
| `site_domain_snapshot` / money page URL 列表 | citation 匹配依据 |
| `parser_version` | 确定性解析代码语义版 |
| `normalization_version` | URL/文本归一化版 |
| （可选）`identity_rules_version` | 外链 to_url 映射若参与 GEO 则钉住 |

重放历史指标时 **只读快照内实体**，禁止用「当前」Business Profile 重算旧 run。

---

## 6. 诊断规则（层 6 + GEO）

权威 15 字段规格在 M0 `AI_DIAGNOSIS_RULES_PHASE3.md`。摘要：

### 6.1 外链（替换占位）

| rule_id | 意图 | 门禁 | 核心逻辑（草案，阈值可配置） |
| --- | --- | --- | --- |
| `R4-LINK-NEED-001` | 高价值页在**本代导入集**中外链过少 | LPV + 钉住 generation coverage | 组内相对过少 → **风险信号**（文案含 export_kind / exported_at） |
| `R4-LINK-GAP-001` | **潜在**外链机会（potential_backlink_gap） | 本站 generation + competitor generation | 竞品集有、本代本站导入集无同 from_domain → **机会**，不得写「本站没有该外链」 |
| `R4-LINK-EXT` | 旧占位 | — | **删除/禁用**；历史 run 按旧 ruleset 解释 |

**limitations：** GSC 抽样/非全量；导入集缺失 ≠ 真实缺失；差集 ≠ 必须建设外链；须展示数据来源与导入元数据。

### 6.2 GEO（可挂因果链外「观测层」或层 6 附属）

| rule_id | 意图 |
| --- | --- |
| `R5-GEO-MENTION-001` | 问题库中品牌 Mention Rate 低于阈值 |
| `R5-GEO-CITE-001` | 有提及但 Citation Rate 低于阈值（提及未带本站） |
| `R5-GEO-COMP-001` | Competitor Mention Rate 高于阈值；**仅当 ValidBenchmark** 才可 `open` |

GEO 规则依赖最近一次 **解析完成** 的 run 快照；无 run → `blocked(geo_run_missing)`；非 ValidBenchmark → `insufficient_data`（不是 open）。

**编号说明：** 二期因果链为层 1–6。GEO 不插入为「层 7 外链之后」的 SEO 因果步骤，而作为 **并行观测域**（报告独立分组「GEO」）。避免「先外链后 GEO」被误解为因果顺序。

---

## 7. GEO 指标与覆盖率（P0 冻结）

### 7.1 主指标（方案 A：易解释）

| 符号 | 定义 |
| --- | --- |
| `expected_slots` | 问题数 × 选定 platforms |
| `answered_slots` | 合法槽位中已提交 raw 的唯一个数（仅 `geo_run_slots`；**不是** raw 行数） |
| `parsed_ok_slots` | 最终 snapshot 内唯一 `parse_status=ok` 槽位数 = \(N\)（来自固化结果，非 staging 行数） |
| `coverage_rate` | `parsed_ok_slots / expected_slots`（应 ≤ 1；>1 视为实现缺陷） |
| `completion_type` | `full`（关闭时全部必填槽位已答）/ `partial`（人工提前关闭） |

| 指标 | 定义 |
| --- | --- |
| **AI Mention Rate** | 含本品牌提及的槽位 / \(N\) |
| **AI Citation Rate** | 含本站 URL/域名引用的槽位 / \(N\) |
| **Competitor Mention Rate** | 含**任一**登记竞品提及的槽位 / \(N\)（原 Competitor Share；**不是**份额比） |

**分母：** 仅 `parsed_ok`；`unresolved` 不计入 Mention 分子。

**状态 vs 质量（冻结）：**

- run `status=complete` = **解析任务已完成**（不等于数据完整）。  
- `data_quality` / `ValidBenchmark` 单独表达可信度。

**槽位与 `full`（四轮冻结）：**

- `expected_slots` = 创建 run 时冻结的 `geo_run_slots` 行数（v1：全部 `(question, platform)` 必答）。  
- `completion_type=full` **当且仅当** `answered_slots == expected_slots`（关闭采集时）。  
- `coverage_rate = parsed_ok_slots / expected_slots`。  
- **`parsed_ok_slots = 0`：** Mention/Citation/Competitor Mention Rate 返回 **`null`**（JSON null），`data_quality=no_parsed_slots`；**禁止**除零或伪报 `0%`。

**ValidBenchmark：**

\[
\mathrm{ValidBenchmark}=(completion\_type=\mathrm{full})\land(coverage\_rate\ge\tau)\land(parsed\_ok\_slots>0)
\]

默认 \(\tau=0.8\)（OQ6）。仅此时 finding 可 `open`、UI 可标「基准」。  
`status=complete` 仅表示解析跑完。

**禁止：** 跨 run 混合；展示绑 `geo_run_id`。

### 7.2 测量环境（每槽位 P0）

| 字段 | 说明 |
| --- | --- |
| `platform` | 枚举 |
| `model_label` | 模型/产品名 |
| `locale` / `region` | 语言与地区 |
| `question_text` + `bank_version` | 题面 |
| `collected_at` | 时间 |
| `web_search_enabled` | 联网；未知 null |
| `collector_mode` | `manual` |
| `session_notes` | 可选 |

### 7.3 环比可比性（四轮修正 — 去掉逻辑矛盾）

**允许自动趋势结论（上升/下降）** 当且仅当 **全部**满足：

- platform 一致  
- locale/region 一致  
- 题库可对齐  
- `web_search_enabled` 一致（`null` 只与 `null` 可比；null≠true/false）  
- **`model_label` 一致且非空**（不同或缺失 → **不可**出趋势，仅并列）  
- `parser_version` 一致  
- **`normalization_version` 一致**  
- 品牌/竞品实体指纹一致（或显式兼容表，v1 不做兼容表则必须一致）  

模型不同时：UI 可并列展示并标注「模型不可比」，**禁止**再进入「允许趋势」分支。

---

## 8. API 概览（权威在 M0 `OPENAPI_PHASE3.md`）

前缀一律：`/api/v1/sites/{site_id}`

| 组 | 端点 |
| --- | --- |
| Backlinks | `POST /backlinks/imports` · `GET /backlinks/imports` · `GET /backlinks/imports/{id}` · `GET /backlinks/edges` · `GET /backlinks/coverage` · `GET /backlinks/gaps`（差集预览，只读） |
| GEO Bank | `GET /geo/question-banks` · `POST /geo/question-banks` · `POST /geo/question-banks/{id}/publish` |
| GEO Runs | `POST /geo/runs` · `GET /geo/runs` · `GET /geo/runs/{id}` · `PUT /geo/runs/{id}/answers` · `POST /geo/runs/{id}/close` · `GET /geo/runs/{id}/metrics` |
| Diagnosis | 既有 runs；响应层 6 / GEO 分组变化（契约增量） |
| Agent | 既有；`task_type` 枚举扩展 |

错误语义对齐二期：门禁不足 → finding 级 blocked；导入格式错误 → 422；跨站 → 404/403；限额仅影响 suggestion/chat。

---

## 9. 前端范围

| 页面 | 变更 |
| --- | --- |
| `DiagnosisPage` | 层 6 展示真 findings；去掉「未实现」唯一占位文案；证据可跳转 Backlinks 覆盖 |
| **`VisibilityPage`（新）** | 问题库、采集 run、粘贴回答、三指标、Gap 列表、历史 run |
| `Data Sources` / `Sync Jobs` | 外链导入入口与 job 状态；不伪装成 Google OAuth「已自动外链同步」除非 P1 `gsc_api` 真接通 |
| `AssistantPage` | 可问答已导入外链/已完成 GEO run（上下文契约增量） |
| i18n | 中英；findings 模板中文权威（同二期） |

---

## 10. 可靠性与安全

M0 必须冻结 `AUTHORITY_GEO_RELIABILITY_MATRIX.md`（建议规模 30–40 场景），至少覆盖：

- 导入幂等：**历史任一 published 同指纹 → 返回原 job；不改 current**；旧文件再传不得覆盖新代；`force_reimport` 须审计  
- 发布失败：edges 与 coverage pointer **同事务回滚**  
- edges UNIQUE 且 URL_norm NOT NULL；CSV 去重  
- 诊断与 retention **同锁 coverage**；无「读代后被删」竞态  
- URL 规范化与 identity 未匹配  
- 竞品 key 缺失时 GAP 规则 blocked  
- 外链 coverage 缺失时 R4 blocked 非 not_implemented  
- GEO：`geo_run_slots` 合法槽位；非法 question/platform → 422  
- staging 可重试；最终 snapshot 不可变；重复 finalize 409/幂等  
- 唯一槽位计数；coverage 不可虚增  
- raw write-once；关闭后禁改  
- 部分采集门禁；不足不得当完整基准  
- 跨代不得混诊；`evidence_expired` 持久化  
- GAP 文案不得断言「无外链」  
- 跨站隔离；raw 防注入；P0 解析零外部 LLM  

出站：P0 无外部 AI 采集/解析；CSV 仅上传。P1 采集器/解析 LLM 须单独 egress。

---

## 11. 风险与开放问题

| 风险 / 问题 | 缓解 |
| --- | --- |
| GSC 抽样 | `potential_backlink_gap` + export 元数据 |
| 跨代混用 | D8 generation 钉住 |
| 部分 GEO 虚高 | coverage_rate / completion_type |
| 测量不可比 | §7.2 环境字段 |
| 解析误用 LLM | D9 |

**开放问题（冻结前必须关闭）：**

1. **OQ1** GSC 导出模板列映射 + `docs/qa/fixtures/backlinks/` 样例（含 export_kind）  
2. **OQ2** GEO platforms 枚举终值（建议 `chatgpt` / `gemini` / `perplexity` / `other`）  
3. **OQ3** GEO findings 路径：推荐独立 geo 快照 + 可选生成 findings（确认或改选）  
4. **OQ4** 竞品 CSV 最小列集 + 样例  
5. OQ5：**方案已写入=整代**（§5.1）；**正式产品/技术签字**见 M0 checklist「签字关闭」栏（与「方案已确定」分列）  
6. **OQ6** \(\tau\)  
7. **OQ7** export_kind + 夹具  
8. **OQ8** 竞品免责  

**已写入正文：** …；**七轮：** 指纹幂等按历史 published；parse staging≠snapshot；`geo_run_slots`；诊断/清理同锁 coverage。**注意：** checklist 勾「已写入规格」≠ 冻结包文件已交付。

---

## 12. M0 冻结包清单（执行前强制）

| 文档 | 内容 |
| --- | --- |
| 本文（升「已冻结」） | 范围/架构/红线/D8–D9 |
| `DATA_DICTIONARY_PHASE3.md` | 含 import_job_id/generation/export_* / GEO 覆盖与环境字段 |
| `OPENAPI_PHASE3.md` | 端点契约 |
| `AI_DIAGNOSIS_RULES_PHASE3.md` | R4 potential_gap；R5 + coverage gate |
| `BACKLINK_IMPORT_CONTRACT.md` | CSV + export_kind/exported_at |
| `GEO_COLLECTION_CONTRACT.md` | 覆盖率、环境、确定性解析 |
| Agent / Chat 增量 | task_type；禁止自动外联 |
| `AUTHORITY_GEO_RELIABILITY_MATRIX.md` | 含跨代/部分采集场景 |
| 队列 / 保留运维增量 | |
| 样例夹具 | backlinks + geo |

**冻结条件：** OQ1–OQ4、OQ6–OQ8 关闭；冻结包入库；**禁止此前写业务代码 / 禁止先实现 generation+diagnosis。**

---

## 13. 评审记录

| 轮次 | 结论 | 待办 |
| --- | --- | --- |
| v0.3 | 8.7/10 | |
| v0.4 | 8.4/10 | |
| v0.5 五轮 | 8.6/10，M0 未冻结 | 首次发布路径+DB 单活跃 |
| v0.6 六轮 | 8.8 方向 / 总体约 8.85；M0 未冻结 | 槽位 UNIQUE；指纹 A 方向 |
| v0.7 七轮 | **GEO 8.8/10，Reddit 9.0；APPROVE_WITH_CHANGES；M0 未冻结** | 统一幂等；staging/snapshot；合法槽位；同锁协议；**仍勿开工**；勿扩功能，先消跨章矛盾 |

---

## 14. 阅读顺序（复审）

1. §1 D8–D9 → §4.1 → §5.1 幂等/同锁 → §5.2 slots+staging → §6–7  
2. 总执行文档（同步 **v0.7**）  
3. 确认未与 Reddit `main` 三期混淆  
4. 输出：是否可升冻结 / 仍缺契约文件列表
