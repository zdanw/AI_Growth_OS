# M0 门禁评审（v0.4 之后）

**基线：** `e914949`  
**结论：** 可进入 **Freeze Package Authoring & Pre-review**；**不可** Formal FROZEN；**不可** M1/M2 代码。  
**处置：** 设计 **v0.4.1**（D17–D20）+ 启动 `design-freeze/*_PHASE3*` 编制。

## 四项编制前契约

1. `geo_collection_slots` 与 answers 分离  
2. Agent：先 UK 后 GEO 写入  
3. 当前头 = 最新 **published** generation + hash 算法  
4. `confirmed_none` 可执行规则  

## Formal 通过条件

OQ1–7 全关 · 冻结包落盘 · P0 夹具 · 无契约冲突 · Checklist 签字 + SHA。
