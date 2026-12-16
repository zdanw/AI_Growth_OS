# 三期设计 ↔ 一/二期对接复核

**日期：** 2026-12-16  
**基线：** M0 FROZEN `31b6a2a` · 一期 `DATA_DICTIONARY`/`openapi-frozen` · 二期 `*_PHASE2` + 现网模型  
**结论：** **可对接，带条件** — 主数据面与诊断/Agent 扩展路径成立；发现 **3 个对接缺口**（实现前应补契约或对齐一期语义），另有文档卫生项。

---

## 总览

| 对接面 | 判定 |
| --- | --- |
| API 前缀 / JWT / `site_id` | **PASS** |
| `sites` CASCADE、`url_identities`、`money_pages.category`、LPV/`page_value_*` | **PASS** |
| 层 6：`R4-LINK-EXT` 占位 → 真 R4 规则 | **PASS**（契约清晰；见 RISK-EXT） |
| `ruleset_version` / finding 物化 | **PASS**（字段可承载；现网仍固定 `ruleset-1.0.0`） |
| Agent HITL 状态机 + D18 多态迁移 | **PASS**（契约）；实现 **未开始**（见 RISK-M3） |
| Queue lease / max_attempts 模式 | **PASS**（与二期 run 领取同构） |
| 删站并发与错误码 | **GAP** |
| `geo_findings` 等表在字典中的完整列定义 | **GAP** |
| Agent/Chat 三期增量页眉 DRAFT | **已修**（`6ed0285` 升格 FROZEN） |

---

## PASS（可对接）

### 1. 站点与身份主数据（一期）

- 三期表统一 `site_id → sites ON DELETE CASCADE`，与一期一致。  
- `backlink_page_observations.url_identity_id` / edges 的 to 身份对齐一期 `url_identities`。  
- R4 分组键 `money_pages.category` ∈ `product|lead|content|other`，与一期字典及 `MoneyPage.category` 实现一致。  
- LPV 输入依赖一期 `page_value_snapshots` / `page_value_rows` + fresh head 语义；规则侧声明「LPV fresh head」与二期诊断同源。

### 2. API / 鉴权

- 三期 OpenAPI 前缀 `/api/v1/sites/{site_id}` + JWT，与一期 `openapi-frozen`、二期 `OPENAPI_PHASE2` 一致。

### 3. 诊断引擎（二期 → 三期）

- 二期 `causal_layer=6` 由 `R4-LINK-EXT` 占位占用；三期 **下线注册**，换真 R4，ruleset `phase3-r6-geo-v1`；历史靠 `ruleset_version` 快照。  
- 现网创建 run 仍写死 `CURRENT_RULESET_VERSION = "ruleset-1.0.0"`（`routes_diagnosis.py`）— M1 切换时改常量并注册新规则即可，模型字段已兼容。

### 4. Agent（二期 → 三期 M3）

- 现网 `agent_tasks.finding_id NOT NULL` + 复合 FK → `diagnosis_findings`；部分 UK `(site_id, finding_id, task_type)`。  
- 三期 D18：先加可空多态列与双 UK，再放宽 `finding_id`、扩展 `task_type` CHECK、最后开 GEO 写入 — 与「先约束后写入」一致，可在不破坏二期 HITL 状态机的前提下演进。  
- GEO findings 独立表 + `source_kind`，避免把非因果 GEO 硬塞进层 1–6 SEO 链（产品决策已锁定）。

### 5. Queue

- 二期 diagnosis run 领取已用 `lease_token` / `attempt_count < max_attempts`；三期 backlink/geo_parse jobs 同构，并补齐 `max_attempts` 列（D34）。

---

## GAP（实现前应处理）

### G1 — 删站：`lifecycle` 与错误码不一致

| | 一期 | 三期 retention |
| --- | --- | --- |
| 忙冲突 | `409 site_busy`（openapi-frozen） | `422 jobs_in_flight` |
| 中间态 | 无 `sites.lifecycle` 列（模型仅有 name/domain/…） | 假定 `UPDATE sites SET lifecycle='deleting'` |

**建议（择一写入冻结勘误）：**  
A) 三期删站对齐一期：`409 site_busy`，用站点行锁 + 禁入队标志表/Redis，**不**新增 `sites.lifecycle`；或  
B) 一期兼容扩展：正式增加 `sites.lifecycle`，并统一错误码到一期词汇。

### G2 — `geo_findings` / metrics 快照在 `DATA_DICTIONARY_PHASE3` 过薄

字典 §10–12 仅写「同前；Agent UK 与 D18 不变」，但 Chat/Retention/Rules 大量引用 `geo_findings`、metric snapshots、question banks。  
OpenAPI 有 Bank/Run/Findings 路径，**缺与二期 `diagnosis_findings` 同级别的列级字典**（status、rule_id、evidence、UK、FK 到 run/site）。

**建议：** M2 开工前补一节完整 `geo_findings` / `geo_metric_snapshots` / question_bank 表定义（仍属契约勘误，非功能扩展）。

### G3 — `money_pages.url_identity_id` 可空

一期允许 money 页尚未绑定 identity。R4 要求 money + rankable + `url_identity_id` 维观测。  
若 identity 为空，页会静默不进 NEED 组 — 应在规则 `data_quality_gate` / 实现中显式 `blocked(money_identity_missing)`，避免「组样本不足」与「未绑定」混淆。

---

## RISK（可知可控 · 含二期实现对勘）

| 项 | 说明 |
| --- | --- |
| **RISK-EXT** | 二期冻结文案写「R4-LINK-EXT **不输出任何 findings**」（`AI_DIAGNOSIS_RULES.md` §7），但实现 `ExternalLinkPlaceholderRule` **物化 1 条** `blocked/not_implemented` finding，且被 `test_r4_link_ext_*` 锁定。三期下线相对**代码**清晰；M1 须同步改测试与报告文案，并可选勘误二期文档措辞。 |
| **RISK-M3** | `agent_orchestrator` / `routes_agent` **INNER JOIN** `finding_id`；D18 在 `finding_id` 可空后、API 改编排前开 GEO 会丢行。必须：A–D → 改多态读 → 再 F。 |
| R4 替换 | 注销 `ExternalLinkPlaceholderRule`；`CURRENT_RULESET_VERSION` → `phase3-r6-geo-v1`。 |
| PSL / 证据物化 | 同前；勿回写旧 diagnosis run。 |

补充核对来源：Phase2 实现对接 agent `74c8fb81-1ec7-4e41-8227-2b40c99202af`。

---

## DOC（卫生）

- Agent/Chat 三期增量页眉 **已**在 `6ed0285` 改为 M0 FROZEN。

---

## 结论与建议

**架构对接成立：** 三期是一/二期的 **append-only 扩展**（外链观测 + GEO 观测 + 层 6 真规则 + Agent 多态），没有要求改写一期核心事实表或二期 HITL 语义。

**FROZEN 后、M1 开工前建议最小勘误包：**

1. 统一删站错误码与是否引入 `sites.lifecycle`（G1）。  
2. 补全 `geo_findings`（及关联快照/题库）字典列（G2）— 可与 M2 授权捆绑，但不要拖到写代码时才发现。  
3. R4 gate 明确 money identity 缺失（G3）。  
4. ~~升格 Agent/Chat 增量文档状态~~（已完成）。

**不阻断「能对接」的判断；阻断的是「不经勘误直接按 retention 原文实现删站」。**  
**实现侧提醒：** 现网尚无三期表/路由属正常（M0 未授权代码）；M1 须处理 RISK-EXT 测试与 ruleset 常量切换。
