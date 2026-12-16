# AI Growth OS — Authority & GEO Engine（第三期）设计规格

**日期：** 2026-12-16  
**状态：** **草案 v0.4.1+r5 — M0 冻结包预审收敛；NOT FROZEN；禁止业务代码**  
**配套：** `plans/2026-12-15-phase3-authority-geo.md` · `design-freeze/*_PHASE3*` · `plans/phase3-execution/`  
**评审：** r1–r4 · **r5** `reviews/2026-12-16-phase3-m0-r5-review.md`

**阶段命名：**

1. **M0 — Freeze Package Authoring & Pre-review**（当前）  
2. **M0 — Formal Design Freeze Review**（OQ 全关 + 预审通过后）  
3. 仅 Formal 通过后 → **M0 FROZEN** → 允许 M1/M2  

| ID | 修正 |
| --- | --- |
| D17–D24 | 同 r4（slots / Agent 序 / published 头 / confirmed_none / linking_sites / scope UK / force UK / citation 审计列） |
| D25 | **`backlink_import_scopes`** 行锁分配 generation；发布事务内切 `is_current`；禁 `MAX() FOR UPDATE` |
| D26 | **`geo_citation_verification_events`** append-only |
| D27 | scope_hash：canonical number + **集合数组**（`target_pages`）去重排序；golden fixtures |
| D28 | **`domain_norm_v1`** eTLD+1；GSC/竞品/manual 同规则 |
| D29 | R4 **仅 `freshness_status='fresh'`**；unknown → blocked；禁 imported_at 冒充 snapshot |

---

## 4.2 外链 generation / 幂等 / 发布（D19 + D23 + D25）

**锁：** 方案 A — `backlink_import_scopes` 唯一行 `FOR UPDATE`（见 Dictionary §0）。  
**头：** 同 scope 最新 published；切换与 job→published **同事务**。  
**幂等：** published ∧ ¬force_reimport 部分唯一索引（`CREATE UNIQUE INDEX … WHERE`）。  
**force_reimport：** 新 generation；旧保留；失败不毁旧头。

**scope_hash sha256_v1（D27）：** 对象键排序；集合字段去重排序；数字 canonical（`1`≡`1.0`）；字符串 NFC；golden：`scope_hash_golden.json`。

**domain_norm_v1（D28）：** 存库前 eTLD+1；golden：`domain_norm_golden.json`。

**Freshness（D29）：** 缺 `source_snapshot_date` → unknown；unknown/stale **不计入** R4。

**样本边界：** R4 只评估已采集 linking_sites 的页；不得推断未进 Top Linked Pages 的页无外链。

---

## 4.4 / 5.2 GEO（D17 + D26）

Slots / answers 分离同前。  
Citation 判定变更走 **verification events**；正文 write-once。  
Run：`open`→`POST …/close`→`closed`→`geo_parse`；创建 **强制 Idempotency-Key**。

---

## 5.4 Agent 迁移（D18）

A–G 步序不变；UK 前禁止 GEO 写入。

---

## 11–13. OQ / M0

OQ1/2/4/5/6：**终值已写**，**签字栏空** → 未关闭。  
**Formal Freeze：** 未批准。 **不设 v0.5。**
