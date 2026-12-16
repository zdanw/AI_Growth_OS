# M0 Freeze Checklist（三期 · v0.3）

## 评审处置

- [x] 二次评审六项 P0 已写入设计 v0.3  
- [x] page_observation_status / not_in_sample 默认  
- [x] Completion vs Answer/Parse Coverage；official 五条件  
- [x] Citation Conversion = C_M/M  
- [x] import_mode full_snapshot | incremental_merge  
- [x] Agent 双部分 UK + 五阶段迁移  
- [x] cited_urls MVP  

## 仍须关闭

- [ ] OQ1 GSC 列映射 + fixtures  
- [ ] OQ2 platforms  
- [ ] OQ4 竞品 CSV 列  
- [ ] OQ5 R4 阈值/P25  
- [ ] OQ6 τ_answer / τ_parse / τ_plat  
- [ ] OQ7 GSC 下 `observed_zero` 的应观测集合契约（或确认「永不 observed_zero」）  

## 冻结包文件（仍缺则不可冻）

- [ ] 设计升「已冻结」  
- [ ] DATA_DICTIONARY_PHASE3.md  
- [ ] OPENAPI_PHASE3.md  
- [ ] AI_DIAGNOSIS_RULES_PHASE3.md  
- [ ] BACKLINK_IMPORT_CONTRACT.md  
- [ ] GEO_COLLECTION_CONTRACT.md  
- [ ] AGENT_TASK / CHAT 增量  
- [ ] AUTHORITY_GEO_RELIABILITY_MATRIX.md  
- [ ] QUEUE / retention phase3  
- [ ] fixtures backlinks + geo  

## 兼容性

- [ ] causal_layer 仅 1–6  
- [ ] HITL 语义不变  
- [ ] 无自动外联文案  

## 签字

| 角色 | 日期 | 结论 |
| --- | --- | --- |
| 复审 | | |
| 产品/技术 | | FROZEN / NOT FROZEN |
