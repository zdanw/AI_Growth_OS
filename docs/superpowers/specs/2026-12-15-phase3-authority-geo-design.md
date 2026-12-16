# AI Growth OS — Authority & GEO Engine（第三期）设计规格

**日期：** 2026-12-16  
**状态：** **草案 v0.4.1+r4 — M0 冻结包预审补丁；NOT FROZEN；禁止业务代码**  
**配套：** `plans/2026-12-15-phase3-authority-geo.md` · `design-freeze/*_PHASE3*` · `plans/phase3-execution/`  
**评审：** r1–r3 · authoring-gate · **r4** `reviews/2026-12-16-phase3-m0-r4-review.md`

**阶段命名（冻结）：**

1. **M0 — Freeze Package Authoring & Pre-review**（当前）  
2. **M0 — Formal Design Freeze Review**（OQ 全关 + 文件落盘 + 夹具预审通过后）  
3. 仅 Formal 通过后 → **M0 FROZEN** → 允许 M1/M2 代码  

**v0.4.1 相对 v0.4（编制前四项契约，非功能扩展）：**

| ID | 修正 |
| --- | --- |
| D17 | **独立** `geo_collection_slots`；`geo_raw_answers` 仅存已采集回答（1:0..1） |
| D18 | Agent：先建双部分 UK，**再**允许 GEO 写入；扩 `task_type` CHECK 进增量契约 |
| D19 | 当前头 = 同 scope 下 **最新 `published` 成功** generation，非裸 `max(generation)`；hash=SHA-256 规范化 JSON |
| D20 | `confirmed_none` **可执行规则**（空 cited_urls ≠ none） |
| D21 | R4 主数据 = **`gsc_linking_sites`**；top_linked 仅辅助；禁 `_gsc_aggregate_` 域计数 |
| D22 | edges/observations UK **含完整 scope 身份**；generation **按 scope 递增** |
| D23 | 幂等 UK **排除** `force_reimport=true` |
| D24 | citation：`verification_note` + `list_completeness`；manual 三字段必填 |

D1–D16 同 v0.4（含 GSC 禁 observed_zero、Citation \(N_c\)/\(M_c\)、指标级 grade、scope_hash、freshness）。

---

## 4.2 外链 generation 头与幂等（D19 + D21–D23）

**`extraction_scope_hash`（sha256_v1）：**  
1. `extraction_scope` 为 JSON 对象；键按 Unicode 码点排序。  
2. 规范化：无多余空白；字符串 NFC；数组保序；**数字**用最小十进制无尾零（禁止 `1.0` vs `1` 歧义 → 一律 canonical JSON number）；**布尔**小写 `true`/`false`；**null** 保留；禁止 NaN/Infinity。  
3. UTF-8 → **SHA-256** 小写 hex；job 写 `scope_hash_algorithm=sha256_v1`。

**`backlink_import_jobs.status`：** `queued|running|failed|published|rolled_back`。  
仅 **`published`** 可成为当前头或参与诊断。

**Generation 范围：** 在隔离键  
`(site_id, source_provider, extraction_scope_hash, coalesce(competitor_key,''))`  
内独立递增；跨 scope 的 generation 数字可重复，故子表 UK **必须**含完整 scope 身份（D22）。

**当前头：** 同上隔离键取 `status=published` 中 **generation 最大** 者。失败/未完成/rolled_back **永不**为头。

**幂等（D23）：** 同 scope + 同 `file_fingerprint` + 已有 `published` 且 **`force_reimport IS NOT TRUE`** → 返回原 job。  
`force_reimport=true` **不进入** published 幂等 UK；允许新 generation + 强制审计。

---

## 4.4 / 5.2 GEO 槽位与回答分离（D17）

| 表 | 职责 |
| --- | --- |
| **`geo_collection_slots`** | UK `(run_id, question_id, platform)`；`slot_status`；状态变更审计；**无**要求存在 answer |
| **`geo_raw_answers`** | FK → slot；**仅** `captured` 可有行；write-once 正文/`cited_urls` |

- \(E\) = slots 行数（= expected_slots）。  
- \(A\) = status=`captured` 且存在 answer 行。  
- \(S\) = captured 且 parse_status=ok。  
- Completion：全部 slot 终态 {captured, unavailable, skipped} → 可 complete；有 pending → partial。

---

## 5.2 Citation `confirmed_none`（D20 · 可执行）

| `citation_status` | 必要条件（全部满足） |
| --- | --- |
| `confirmed_site` | ≥1 条 URL 经校验且 host 匹配本站注册域/money URL（来源 `cited_urls` 优先，否则 `answer_text` 抽取） |
| `confirmed_none` | (a) `cited_urls` **非空**且**全部**通过 URL 校验，且**无一**匹配本站，且 `citation_list_completeness=complete`；**或** (b) `citation_evidence_source=manual` 且 `citations_verified=true` 且 `verified_by` + `citation_verified_at` + **`citation_verification_note` 非空** |
| `unresolved` | 其余一切，**包括** `cited_urls=[]`、`list_completeness∈{partial,unknown}`、文本无明确本站 URL |

**硬禁令：** 空 `cited_urls` **不得**自动 `confirmed_none`；`partial`/`unknown` 列表 **不得**自动 `confirmed_none`。  
**write-once：** 人工确认 **不得**覆盖原始 `cited_urls` / `answer_text`。

审计字段（D24）：`citation_evidence_source` ∈ {cited_urls, answer_text, manual}；`citation_list_completeness` ∈ {complete, partial, unknown}；`verified_by` / `citation_verified_at` / `citation_verification_note`（manual 三者必填）；自动路径必写 `parser_version`。

τ_cite 默认 0.8、min_cite 默认 5（OQ6 产品确认前仅作草案默认）。

---

## 5.4 Agent 迁移（D18 · 替换 v0.4 步序）

| 步 | 动作 | GEO 写入？ |
| --- | --- | --- |
| A | 可空新列 + FK（可空） | 否 |
| B | 回填 SEO 行 | 否 |
| C | `finding_id` 改为可空 | 否 |
| D | 扩展 `task_type` CHECK（含 backlink_* / geo_*）；建 **两套部分 UK**；来源 CHECK；校验 | 否 |
| E | 部署双读双写（orchestrator/API/workers）；**旧实例排空** | 否 |
| F | **开启** GEO 任务写入开关 | **是** |
| G | （可选后置）删旧 `finding_id`/旧 UK | 是 |

**禁止**在 UK 建立前写入 GEO。兼容窗口内 SEO 双写新旧字段。

---

## 11–13. OQ / M0 / 评审

| ID | 状态 |
| --- | --- |
| OQ1/2/4/5/6 | **终值已写入** `plans/phase3-execution/OQ_DECISIONS.md`（**OQ-FINAL-1**）；**签字后关闭** |
| OQ3 / OQ7 | 已关闭 |

规则 15 字段：`design-freeze/AI_DIAGNOSIS_RULES_PHASE3.md`（R4×2 + GEO×4）。

**Formal Freeze：** OQ 签字关闭 + 冻结包升格 + 夹具预审 + Checklist + SHA。  
**不设 v0.5。** 冲突处以 D17–D20 与 OQ-FINAL-1 为准。
