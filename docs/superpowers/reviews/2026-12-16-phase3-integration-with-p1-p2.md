# 三期设计 ↔ 一/二期对接复核

**日期：** 2026-12-16  
**基线：** M0 FROZEN `31b6a2a` · 一期 `DATA_DICTIONARY`/`openapi-frozen` · 二期 `*_PHASE2` + 现网模型  
**结论：** **可对接** — 主数据面成立；**G1–G8 已由 ERRATA-1 闭合**（`2026-12-16-phase3-m0-errata-1.md`）。  
**交叉验证：** [数据面 JOIN](e0cd0102-bf28-427e-ad6c-463b7b7034a6) · [Phase2 实现](74c8fb81-1ec7-4e41-8227-2b40c99202af)。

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
| 删站并发与错误码 | **ERRATA-1 已对齐一期 `409 site_busy`** |
| 字典 JOIN（edges/obs/coverage/geo_*） | **ERRATA-1 已补列** |
| Agent/Chat 页眉 | **已修** |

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

## GAP → ERRATA-1（已处理）

原 G1–G8 已落入字典 / retention / Rules / Agent 契约；详见 `2026-12-16-phase3-m0-errata-1.md`。

---

## RISK（可知可控 · 含二期实现对勘）

| 项 | 说明 |
| --- | --- |
| **RISK-EXT** | 二期文档「EXT 零 finding」vs 实现物化 1 条 blocked；M1 改测/文案。 |
| **RISK-M3** | `finding_id` INNER JOIN 硬编码；D18 须先改读再开 GEO。列名将演进为 `seo_finding_id`（契约），双写期须写清。 |
| **RISK-ID** | `to_url`→identity 须钉一期 `identity_rules_version`，否则与 money/LPV join 漂移。 |
| **RISK-SNAP** | R4「当前 published 头」vs 诊断 evidence 快照时点需实现统一（Matrix B9）。 |
| R4 替换 | 注销 EXT；`CURRENT_RULESET_VERSION` → `phase3-r6-geo-v1`。 |
| PSL / 证据物化 | 同前；勿回写旧 diagnosis run。 |

---

## DOC（卫生）

- Agent/Chat 三期增量页眉 **已**在 `6ed0285` 改为 M0 FROZEN。

---

## 结论与建议

**架构对接成立：** 三期是一/二期的 **append-only 扩展**（外链观测 + GEO 观测 + 层 6 真规则 + Agent 多态），没有要求改写一期核心事实表或二期 HITL 语义。

**ERRATA-1 已落地。** 仍须 LEDGER 显式授权后方可写 M1/M2 业务代码。
