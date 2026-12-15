# M0 Freeze Checklist（Authority & GEO · v0.3）

## 仓库隔离

- [ ] 与 `main` Reddit 项目 A 分任务、分分支
- [ ] 不把整个 `SEO_Growth` 合并进 `main`

## 开放问题

- [ ] OQ1 GSC 列映射  
- [ ] OQ2 platforms 枚举  
- [ ] OQ3 GEO findings 路径  
- [ ] OQ4 竞品 CSV 列集  
- [ ] OQ5 世代策略  
- [ ] OQ6 τ=0.8  
- [ ] OQ7 export_kind + 五类夹具  
- [ ] OQ8 竞品数据来源文案  

## 三轮已写入正文（复核）

- [x] coverage scope（site+source+export_kind|competitor_key）
- [x] generation 暂存→校验→原子发布 + fingerprint 幂等
- [x] ValidBenchmark = full ∧ coverage≥τ
- [x] complete ≠ 数据完整
- [x] GEO snapshot 输入配置钉住
- [x] 环比可比性规则
- [x] Competitor Mention Rate / potential_gap / D9

## 冻结包文件（仍缺则不可冻）

- [ ] DATA_DICTIONARY_PHASE3.md  
- [ ] OPENAPI_PHASE3.md  
- [ ] AI_DIAGNOSIS_RULES_PHASE3.md  
- [ ] BACKLINK_IMPORT_CONTRACT.md  
- [ ] GEO_COLLECTION_CONTRACT.md  
- [ ] AUTHORITY_GEO_RELIABILITY_MATRIX.md  
- [ ] QUEUE_CONTRACTS_PHASE3.md  
- [ ] retention-and-site-delete-phase3.md  
- [ ] 样例夹具  

## 签字

| 角色 | 日期 | 结论 |
| --- | --- | --- |
| 三轮评审 | 2026-12-15 | 8.7/10；继续评审，勿开工 |
| 产品/技术 | | |
