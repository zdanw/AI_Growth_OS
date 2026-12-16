# AGENT_TASK_CONTRACT 三期增量

**状态：** **M0 FROZEN**（Formal PASS · SHA `31b6a2a`）  
**性质：** 二期 AGENT_TASK_CONTRACT **append-only**；HITL 状态机语义零修改。

## 1. 来源多态

`source_kind` ∈ {seo_finding, geo_finding}  
恰好一个 ID 非空；复合 FK 含 site_id。

## 2. task_type CHECK（扩展）

保留：`suggestion_brief`, `content_update_plan`, `observation_checklist`  
新增：`backlink_need_brief`, `backlink_opportunity_brief`, `geo_mention_brief`, `geo_citation_brief`, `geo_competitor_brief`

旧应用在扩展 CHECK 迁移前不得写入新类型（部署顺序：先迁 DB CHECK，再发新 API）。

## 3. 部分唯一索引

```sql
UNIQUE (site_id, seo_finding_id, task_type)
WHERE source_kind='seo_finding' AND status IN ('proposed','approved','blocked');

UNIQUE (site_id, geo_finding_id, task_type)
WHERE source_kind='geo_finding' AND status IN ('proposed','approved','blocked');
```

## 4. 迁移顺序（D18）

A 可空列 → B 回填 → C finding_id 可空 → D **新 UK + task_type CHECK + 来源 CHECK** → E 双写部署排空旧实例 → F **开启 GEO 写入** → G 可选删旧列。

**GEO 写入门禁：** 仅 F 之后；C–E 之间 **禁止** GEO insert。

**双写期读路径（ERRATA-1）：**  
- SEO：`coalesce(seo_finding_id, finding_id)` → `diagnosis_findings`  
- GEO：仅 `geo_finding_id` → `geo_findings`（**禁止** INNER JOIN 假定必有 diagnosis finding）  
- 列表/详情 API 按 `source_kind` 分支；C 之后不得再写死 `JOIN diagnosis_findings`。

## 5. 代码触点

`agent_orchestrator.py`、`routes_agent.py`、suggestion workers、批量编排、审计、重试 — 全部列入 M3 验收清单。

## 6. Chat 增量（摘要）

仅解释 published 外链头与 official/observational 标明的 GEO 指标；禁止编造。详情并入 CHAT 增量节（可与本文合并评审）。
