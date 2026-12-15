# M0 Freeze Checklist（Authority & GEO · 三期）

对照设计 v0.2 与总计划 v0.2。全部勾选后方可「已冻结」并启动 M1。

## 仓库隔离

- [ ] 确认本清单仅针对 `SEO_Growth` Website Intelligence；**不**与 `main` Reddit Campaign 三期混验收
- [ ] 确认不会把整个 `SEO_Growth` 合并进 `main`

## 开放问题

- [ ] OQ1 GSC 导出列映射 + `docs/qa/fixtures/backlinks/`（含 export_kind）
- [ ] OQ2 GEO platforms 枚举写入 `GEO_COLLECTION_CONTRACT.md`
- [ ] OQ3 GEO findings 路径确认
- [ ] OQ4 竞品 CSV 最小列集 + 样例
- [ ] OQ5 edges 世代策略（整代 vs 增量）签字
- [ ] OQ6 coverage_rate 默认门槛签字

## 二轮已写入正文（复核即可）

- [x] Competitor Share → Competitor Mention Rate
- [x] GAP = potential_backlink_gap 措辞
- [x] edges 必含 import_job_id + generation
- [x] GEO 覆盖率 / completion_type
- [x] 测量环境字段
- [x] P0 解析无外部 LLM

## 冻结包文件

- [ ] 设计规格升「已冻结」
- [ ] `DATA_DICTIONARY_PHASE3.md`
- [ ] `OPENAPI_PHASE3.md`
- [ ] `AI_DIAGNOSIS_RULES_PHASE3.md`
- [ ] `BACKLINK_IMPORT_CONTRACT.md`
- [ ] `GEO_COLLECTION_CONTRACT.md`
- [ ] Agent / Chat 增量契约
- [ ] `AUTHORITY_GEO_RELIABILITY_MATRIX.md`
- [ ] `docs/ops/QUEUE_CONTRACTS_PHASE3.md`
- [ ] `docs/ops/retention-and-site-delete-phase3.md`
- [ ] 样例夹具入库

## 兼容性

- [ ] 一期冻结语义未改
- [ ] 二期 HITL / claims / 层序未破坏
- [ ] 无自动外联/自动发布文案

## 签字

| 角色 | 姓名 | 日期 | 结论 |
| --- | --- | --- | --- |
| 第三方评审 | | | 二轮 8/10；待 OQ 关闭后冻结 |
| 人工产品/技术 | | | |
