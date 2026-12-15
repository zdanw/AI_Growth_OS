# M0 Freeze Checklist（Authority & GEO · v0.4）

## 隔离

- [ ] 与 Reddit 项目 A 分任务；不整树合 `main`

## OQ

- [ ] OQ1–OQ4  
- [x] OQ5 整代（规格已冻）  
- [ ] OQ6 τ  
- [ ] OQ7 export_kind + 夹具  
- [ ] OQ8 竞品免责  

## 四轮已写入（复核）

- [x] 单调 generation 发布（防旧盖新）+ 单活跃导入  
- [x] 证据 `backlink_scopes[]`  
- [x] competitor_key 空串非 NULL  
- [x] ValidBenchmark + parsed_ok=0 → null  
- [x] 环比：model 必须一致；normalization_version  

## 冻结包（仍缺=不可冻）

DATA_DICTIONARY / OPENAPI / AI_DIAGNOSIS_RULES / BACKLINK_IMPORT / GEO_COLLECTION / RELIABILITY_MATRIX / QUEUE / retention / fixtures

## 签字

| 轮次 | 结论 |
| --- | --- |
| 四轮 | 8.4/10；继续修订，**勿开工** |
