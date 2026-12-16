# M0 Freeze Checklist（r5）

## 门禁

- [x] Authoring & Pre-review  
- [x] r4 / r5 契约补丁写入文档  
- [ ] Formal Design Freeze Review（**暂不进入**）  
- [ ] M0 FROZEN  

## r5 P0

- [x] D25 scopes 锁 + publish 事务含 is_current  
- [x] R4 仅 fresh；unknown blocked  
- [x] GEO close / bank / runs / findings API + 强制幂等  

## r5 P1

- [x] scope_hash + golden  
- [x] citation verification events  
- [x] domain_norm_v1 + golden  
- [x] Matrix 实数 + TC  
- [x] Queue fencing + 删站同锁  

## OQ 签字关闭

- [ ] OQ1  
- [ ] OQ2  
- [x] OQ3  
- [ ] OQ4  
- [ ] OQ5  
- [ ] OQ6  
- [x] OQ7  

## Formal 条件

- [ ] OQ1–7 签字关闭  
- [ ] 冻结包无冲突  
- [ ] P0 夹具/TC 对照  
- [ ] 签字 + commit SHA  

| 角色 | 结论 |
| --- | --- |
| 产品 OQ | |
| 技术 OQ | |
| Formal | NOT FROZEN |
