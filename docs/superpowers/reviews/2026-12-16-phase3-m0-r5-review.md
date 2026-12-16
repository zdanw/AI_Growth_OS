# 第五轮评审纪要（M0 冻结包 r4 @ ef59575）

**结论：** APPROVE_WITH_CHANGES — 继续预审；**不** Formal Freeze；**不**授权 M1/M2。

## P0（本轮）

1. Generation：`MAX() FOR UPDATE` 不可执行 → **D25** `backlink_import_scopes` 行锁 + 发布事务含 `is_current`  
2. Freshness：`!= stale` 放过 unknown → **D29** 仅 `fresh` 可计；unknown blocked  
3. GEO API：缺 close / bank / list → OPENAPI 补齐；`POST /geo/runs` **强制**幂等键  

## P1

- scope_hash 数字/集合语义统一 + golden  
- citation verification events  
- domain_norm_v1（eTLD+1）  
- Matrix 实数修正 + TC 绑定  
- Queue fencing + 删站同锁  

## 补丁落盘

见 v0.4.1+r5 文档；**仍 NOT FROZEN**；OQ 未签字。
