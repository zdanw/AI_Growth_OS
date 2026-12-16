# M0 Formal Design Freeze Review — 入口材料

**状态：** **READY_FOR_FORMAL_PENDING_OQ_SIGN_OFF**  
**技术预审基线：** `7ccdf7a`（v0.4.1+r7）  
**结论（本文件）：** 技术契约已收敛至可开 Formal；**阻塞项仅为 OQ 产品/技术签字**。  
**禁止：** 在 OQ 未签 + Formal 未通过前宣布 M0 FROZEN，或启动 M1/M2 业务代码。

---

## 1. 进入 Formal 的条件

| # | 条件 | 状态 |
| --- | --- | --- |
| 1 | Pre-review r1–r7 P0 已落盘且无已知阻塞矛盾 | **满足**（以 r7 补丁为准） |
| 2 | 冻结包主体文件齐套（见 §2） | **满足** |
| 3 | Reliability Matrix 实数一致（52）+ TC 绑定 | **满足（定义层）** |
| 4 | Golden fixtures（scope_hash / domain_norm）落盘 | **满足** |
| 5 | OQ-FINAL-1 产品+技术签字 → Checklist OQ1/2/4/5/6 关闭 | **未满足** |
| 6 | Formal Review 会议/书面通过 + Checklist 签字 + SHA | **未开始** |

---

## 2. 冻结包清单（Formal 审阅范围）

| 类别 | 路径 |
| --- | --- |
| 设计 | `specs/2026-12-15-phase3-authority-geo-design.md` |
| 计划 | `plans/2026-12-15-phase3-authority-geo.md` · `plans/phase3-execution/*` |
| OQ | `plans/phase3-execution/OQ_DECISIONS.md`（OQ-FINAL-1） |
| 字典/API/规则 | `design-freeze/DATA_DICTIONARY_PHASE3.md` · `OPENAPI_PHASE3.md` · `AI_DIAGNOSIS_RULES_PHASE3.md` |
| 契约 | `BACKLINK_IMPORT_CONTRACT.md` · `GEO_COLLECTION_CONTRACT.md` · `AGENT_TASK_CONTRACT_PHASE3.md` · `CHAT_CONTEXT_CONTRACT_PHASE3.md` |
| 矩阵 | `AUTHORITY_GEO_RELIABILITY_MATRIX.md`（52） |
| 运维 | `ops/QUEUE_CONTRACTS_PHASE3.md` · `ops/retention-and-site-delete-phase3.md` |
| 夹具 | `qa/fixtures/backlinks/*` · `qa/fixtures/geo/sample_run_answers.json` |
| ruleset | **现行** `phase3-r6-geo-v1` |

---

## 3. Formal 必须确认的决策锚点（抽样）

- D25 scopes 锁 + 发布事务切头  
- D29/D31/D36：R4 仅 fresh；增量来源时间优先级  
- D30：`geo_parse_jobs` 与 Run 分离；领取含 status + max_attempts  
- D32：partial close 保留 pending；official 需 complete  
- D33/D35：Idempotency-Key + fingerprint；UK 并发仲裁  
- D28：`include_private=true` + `psl_content_sha256`  
- D21：R4 主数据 linking_sites  

---

## 4. Formal 已知非阻塞说明（须记入纪要）

1. Matrix **52 条为场景定义**；`GEN:*` 可执行生成器与自动化测试属 **M1 验收**，Formal 不要求已跑绿。  
2. PSL 内容 digest 已钉扎；**vendored `.dat` 文件**在 M1 迁移/依赖锁中落地并校验 sha256。  
3. 无三期业务代码/Alembic — 符合 M0 门禁。

---

## 5. Formal 通过后动作（仍分步）

1. Checklist 勾选 Formal 通过；LEDGER → **M0 FROZEN** + commit SHA。  
2. **单独**授权 M1（backlinks）/ M2（GEO）开工；禁止 Formal 通过即默认写代码未经授权。  

---

## 6. 签字（Formal 场次）

| 角色 | 姓名 | 日期 | 结论（PASS / FAIL） | 签名 |
| --- | --- | --- | --- | --- |
| 产品 | | | | |
| 技术 | | | | |
| 文档基线 SHA | `7ccdf7a`（签字时若有新提交则更新） | | | |

**前置：** OQ_DECISIONS 签字栏已填 → 本表方可签 PASS。
