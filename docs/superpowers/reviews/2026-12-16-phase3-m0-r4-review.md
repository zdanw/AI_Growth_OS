# 第四轮评审纪要（M0 冻结包 v0.4.1 @ 9332ca3）

**结论：** APPROVE_WITH_CHANGES — 继续预审；**不** Formal Freeze；**不**授权 M1/M2。  
**处置：** v0.4.1 **增量补丁**（GSC linking-sites 契约、scope UK、force_reimport、citation 审计、矩阵≥35、API/Queue/Retention 加厚）。

## P0

1. GSC 样例/契约与 R4 referring domains 不匹配 → 采用「按页 Top linking sites」主数据源  
2. edges/observations UK 缺 scope 身份  
3. force_reimport 与 published 幂等 UK 冲突  
4. citation 人工确认缺 note / 列表完整性  

签字与 Formal 仍未完成（正确）。

## 补丁落盘（本轮文档）

| P0 / 增厚 | 落盘位置 |
| --- | --- |
| D21 linking_sites | OQ1 · Import Contract · Rules · fixture |
| D22 scope UK | DATA_DICTIONARY · design §4.2 |
| D23 force UK | DATA_DICTIONARY · Import §5 |
| D24 citation 审计 | Dictionary · GEO Contract · design §5.2 |
| Matrix 36 | `AUTHORITY_GEO_RELIABILITY_MATRIX.md` |
| API/Queue/Retention | OPENAPI_PHASE3 · QUEUE · retention |

**仍未：** OQ 产品/技术签字 · Formal Freeze · M1/M2。
