# M0 Freeze Checklist（三期 · v0.2）

对照设计 v0.2 §11–12 与总计划 M0。全部勾选后方可冻结并授权 M1/M2。

## 评审处置

- [x] 第三方 APPROVE_WITH_CHANGES 已纳入 v0.2  
- [x] OQ3 关闭（geo_findings + agent source_kind）  
- [x] 证据方案 B 写入规格  
- [x] GEO 指标重定义写入规格  
- [x] GSC 抽样 / 观测三元 / 候选机会写入规格  

## 仍须关闭的开放问题

- [ ] OQ1 GSC 导出列映射 + `docs/qa/fixtures/backlinks/`  
- [ ] OQ2 GEO platforms 终值（建议 MVP：`chatgpt`, `gemini`）  
- [ ] OQ4 竞品 CSV 最小列 + 样例  
- [ ] OQ5 R4 默认阈值写入规则规格  
- [ ] OQ6 Coverage official 门槛（默认 0.8）产品确认  

## 冻结包文件

- [ ] 设计规格升「已冻结」  
- [ ] `DATA_DICTIONARY_PHASE3.md`（含 agent 来源多态迁移步骤）  
- [ ] `OPENAPI_PHASE3.md`  
- [ ] `AI_DIAGNOSIS_RULES_PHASE3.md`（R4 全 15 字段 + 同组）  
- [ ] `BACKLINK_IMPORT_CONTRACT.md`  
- [ ] `GEO_COLLECTION_CONTRACT.md`  
- [ ] `AGENT_TASK_CONTRACT` 增量  
- [ ] `CHAT_CONTEXT_CONTRACT` 增量  
- [ ] `AUTHORITY_GEO_RELIABILITY_MATRIX.md`  
- [ ] `docs/ops/QUEUE_CONTRACTS_PHASE3.md`  
- [ ] `docs/ops/retention-and-site-delete-phase3.md`  
- [ ] 样例夹具 backlinks + geo  

## 兼容性

- [ ] 一期冻结语义未被破坏  
- [ ] 二期 HITL / claims 语义未被破坏  
- [ ] `causal_layer` 仍仅 1–6；GEO 不入层 7  
- [ ] 无自动外联/自动发布文案  

## 签字

| 角色 | 姓名 | 日期 | 结论 |
| --- | --- | --- | --- |
| 第三方 / 复审 | | | |
| 产品 / 技术 | | | FROZEN / NOT FROZEN |
