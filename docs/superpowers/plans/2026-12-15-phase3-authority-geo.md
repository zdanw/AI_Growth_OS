# Authority & GEO Engine（三期：外链诊断 + GEO 可见度）Implementation Plan

> **Version:** v0.2（2026-12-16）——采纳第三方 **APPROVE_WITH_CHANGES**；**未冻结，禁止业务代码。**  
> **文档结构：** 本文件 = 总执行文档；`plans/phase3-execution/` = 子计划；设计权威 = `specs/2026-12-15-phase3-authority-geo-design.md` **v0.2**。  
> **For agentic workers（仅 M0 冻结后）：** 禁止单 Agent 跑完 M0–M3；禁止改写一期 LPV / 二期 HITL 语义。  
> **流程硬门禁：** M0 冻结包通过后才允许实现；偏离 → 拒绝或回 M0。

**Goal:** 交付可信的 Authority & AI Visibility 观测：层 6 外链（抽样语义 + 候选机会）+ GEO（Coverage 门禁下的 Mention / Citation Visibility / Citation Conversion / Competitor Mention Rate）+ Agent 统一来源审批；AI 不自动外联/发布。

**Architecture:** 复用一期栈 + 二期诊断/Agent。新增 Backlink ingest（覆盖元数据）、GEO collection、独立 `geo_findings`、`agent_tasks` 来源多态、证据物化（方案 B）。

**Tech Stack:** 同一/二期。GEO v1 不调用外部 AI API。

**Spec:** `docs/superpowers/specs/2026-12-15-phase3-authority-geo-design.md`（v0.2）

---

## 已锁定决策（含评审补丁）

| ID | 决策 |
| --- | --- |
| D1 | 同期限；M1/M2 **可并行设计与夹具**，分别验收；M3 要两者 PASS |
| D2 | `gsc` 导出抽样 + 竞品 CSV；覆盖元数据强制 |
| D3 | 本站观测 + 候选差集；无 outreach |
| D4 | 人工粘贴；MVP 10–15 题 × 2 平台 |
| D5 | Mention · Citation Visibility · Citation Conversion · Competitor Mention Rate · Coverage |
| D6 | 总执行 + phase3-execution |
| D7 | HITL |
| D8 | 独立 geo_findings + agent 来源多态（OQ3 关闭） |
| D9 | 证据方案 B（物化聚合） |

---

## 范围定义

| 能力 | 内容 |
| --- | --- |
| 外链数据面 | jobs、edges、coverage 元数据、generation、观测三元支撑 |
| 层 6 | R4-NEED / R4-GAP（opportunity）；同组定义 |
| GEO | bank、run、环境元数据、snapshot、四指标+Coverage、geo_findings |
| Agent | source_kind 迁移；新 task_type |
| UI | Diagnosis 层 6；Visibility；导入标明抽样 |

**明确不做：** 自动外联/发布；付费库；全自动 GEO；真 SOV（P1）；AI Referral；一期半爬虫指标。

---

## 设计原则（M0 必须落实）

1. HITL；无自动外联。  
2. 诚实抽样：不得声称实时全量 GSC 外链。  
3. **未观测 ≠ 无外链**；GAP = 候选机会。  
4. GEO 非因果链层 7；独立 findings。  
5. 历史复算靠证据物化，不靠可变 edges 当前态。  
6. partial/observational 指标不得冒充 official。  
7. 粘贴内容不可信。  
8. M1/M2 验收解耦。  
9. 一/二期语义：仅增量扩展 Agent FK，不改审批状态机含义。  
10. YAGNI。

---

## 里程碑总览

| M | 内容 | 验收摘要 | 状态 |
| --- | --- | --- | --- |
| **M0** | 冻结包 + OQ1/2/4 + Agent 来源迁移设计 | 全部文档签字；样例入库 | **v0.2 草案；未冻结** |
| **M1** | 外链权威面 + R4 + 证据 B + Diagnosis UI | 观测三元夹具；历史复算；候选机会文案 | 未开始 |
| **M2** | GEO 采集 + 指标 + Visibility + geo_findings | Coverage/grade 夹具；Conversion 公式 | 未开始（**不强制等 M1 代码完成**；建议并行夹具） |
| **M3** | Agent 来源多态接线 + Chat + 矩阵 + 手工清单 | SEO+GEO 各一条审批链 | 未开始（门禁：M1∧M2 PASS） |

```
M0 冻结
 ├─► M1 Authority/Backlinks（独立交付）
 └─► M2 GEO Visibility（可并行设计/夹具）
        └─► M3 Agent Integration
```

---

## 文件结构（增量）

```
docs/superpowers/specs/2026-12-15-phase3-authority-geo-design.md
docs/superpowers/plans/2026-12-15-phase3-authority-geo.md
docs/superpowers/plans/phase3-execution/{LEDGER,M0-freeze-checklist,M1-backlinks-plan,M2-geo-plan}.md
docs/superpowers/design-freeze/
  DATA_DICTIONARY_PHASE3.md
  OPENAPI_PHASE3.md
  AI_DIAGNOSIS_RULES_PHASE3.md
  BACKLINK_IMPORT_CONTRACT.md
  GEO_COLLECTION_CONTRACT.md
  AUTHORITY_GEO_RELIABILITY_MATRIX.md
  AGENT_TASK_CONTRACT 增量 · CHAT_CONTEXT 增量
docs/ops/QUEUE_CONTRACTS_PHASE3.md
docs/ops/retention-and-site-delete-phase3.md
docs/qa/fixtures/{backlinks,geo}/
docs/qa/manual-authority-geo-checklist.md
docs/superpowers/reviews/2026-12-16-phase3-authority-geo-review.md

apps/api/... backlink* · geo* · rules_backlinks · agent source_kind 迁移
apps/web/... VisibilityPage · Diagnosis/DataSources 增量
```

---

## M0 — 设计冻结（T0）

### 交付物

| # | 文档 | 标准 |
| --- | --- | --- |
| 1 | 设计规格 → 冻结态 | OQ1/2/4 关闭；D8/D9 写入字典可测步骤 |
| 2 | DATA_DICTIONARY_PHASE3 | 含覆盖元数据、geo_findings、agent 来源多态迁移 |
| 3 | OPENAPI_PHASE3 | opportunities 命名；metrics_grade |
| 4 | AI_DIAGNOSIS_RULES_PHASE3 | R4 全 15 字段 + 同组 + observation_status |
| 5 | BACKLINK_IMPORT_CONTRACT | 列映射、is_sampled 默认 |
| 6 | GEO_COLLECTION_CONTRACT | §7 公式、Coverage、环境元数据 |
| 7 | AGENT_TASK 增量 | source_kind CHECK；回填策略 |
| 8 | CHAT 增量 | official vs observational |
| 9 | RELIABILITY_MATRIX | ≥35 场景（含历史复算、抽样文案） |
| 10 | 队列/保留 | |
| 11 | fixtures | GSC 样例 + 竞品 CSV + GEO 回答 |
| 12 | M0-freeze-checklist 签字 | |

### 仍开放（必须关闭才冻结）

- [ ] **OQ1** GSC 导出列映射 + 样例  
- [ ] **OQ2** platforms 终值（建议 MVP：`chatgpt`,`gemini`）  
- [ ] **OQ4** 竞品 CSV 最小列  
- [x] **OQ3** → §5.4 已关闭  

### M0 不做

业务代码、迁移落地、UI。

---

## M1 — Authority / Backlinks

**门禁：** M0 冻结。

| Task | 名称 |
| --- | --- |
| T1 | ORM + 迁移外链表（含覆盖元数据、generation） |
| T2 | CSV 导入 job + 抽样字段强制 |
| T3 | Edges / coverage / opportunities API |
| T4 | Evidence Builder 物化块（方案 B） |
| T5 | R4-LINK-NEED-001（同组、min_sample、observation_status） |
| T6 | R4-LINK-GAP-001（候选机会措辞） |
| T7 | 下线 R4-LINK-EXT 占位 |
| T8 | Diagnosis + Data Sources UI |
| T9 | 验收：历史复算夹具 + 手工导入 |

**验收：**  
1. NEED/GAP 各 hit/miss/blocked（含 insufficient_coverage）。  
2. UPSERT 后旧报告数值不变。  
3. UI 无「确定缺口」「全网无外链」绝对语。  
4. 无 outreach 路径。

---

## M2 — GEO Visibility

**门禁：** M0 冻结（**可不候 M1 代码**；交付仍独立验收）。

| Task | 名称 |
| --- | --- |
| T10 | GEO ORM + write-once |
| T11 | 问题库（默认 10–15 题） |
| T12 | Run 状态机 + 环境元数据粘贴 |
| T13 | 解析 + snapshot |
| T14 | Metrics：四率 + Coverage + grade |
| T15 | geo_findings 生成管道 |
| T16 | VisibilityPage |
| T17 | M2 验收夹具 + 手工 |

**验收：**  
1. 公式夹具（含 Conversion \(M=0\)）。  
2. partial → 不得 official。  
3. Coverage 展示 per-platform。  
4. 无 run 不伪报「从未被提及」。

---

## M3 — Agent Integration

**门禁：** M1 ∧ M2 PASS。

| Task | 名称 |
| --- | --- |
| T18 | agent_tasks 来源多态迁移 + 回填 |
| T19 | 新 task_type + 建议模板（opportunity / geo_*） |
| T20 | Manager 编排（SEO 层序 + GEO 并行列表） |
| T21 | Chat 上下文增量 |
| T22 | 可靠性矩阵执行 |
| T23 | 手工清单全勾 + README |

**验收：** SEO finding 与 GEO finding 各走通审批链；双来源 CHECK 夹具；跨站隔离。

---

## 验收与发布门禁

| 门禁 | 条件 |
| --- | --- |
| 写业务代码 | M0 冻结 |
| 「层 6 可用」 | M1 PASS |
| 「GEO 可用」 | M2 PASS |
| 「三期完成」 | M3 PASS/CONDITIONAL |

---

## 风险登记

| 风险 | 缓解 |
| --- | --- |
| 抽样假阳性 | 观测三元 + 候选措辞 |
| Agent 迁移破坏二期 | 回填 + CHECK + 矩阵 |
| GEO 粘贴成本 | MVP 10–15×2 |
| 范围膨胀 SOV/outreach | P1/P2 明确 |

---

## 修订历史

| 版本 | 日期 | 说明 |
| --- | --- | --- |
| v0.1 | 2026-12-15 | 初稿 |
| v0.2 | 2026-12-16 | 采纳 APPROVE_WITH_CHANGES：抽样/指标/OQ3/证据 B/并行夹具 |

## 附录 — 评审对照

| 评审 P0 | 落点 |
| --- | --- |
| GSC 抽样与误判 | 设计 §4.1、§5.1、§6.1 |
| GEO 指标重定义 | 设计 §7 |
| GEO↔Agent | 设计 §5.4、本计划 M3 |
| 历史复算 | 设计 D9、§4.3、M1 T4/T9 |
| M0 冻结包 | 本计划 M0 |
