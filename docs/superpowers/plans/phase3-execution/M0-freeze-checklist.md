# M0 Freeze Checklist（Authority & GEO · v0.5）

## 隔离

- [ ] 与 Reddit 项目 A 分任务；不整树合 `main`

## OQ：方案已确定 vs 正式签字（分列）

| ID | 方案正文 | 产品/技术签字关闭 |
| --- | --- | --- |
| OQ1–OQ4 | 未 | ☐ |
| OQ5 整代 | **已写入规格** | ☐ 签字栏 |
| OQ6 τ | 建议 0.8 | ☐ |
| OQ7–OQ8 | 未 | ☐ |

勿将「方案已写明」误标为 Frozen。

## 五轮已写入（复核）

- [x] coverage 首次 INSERT+锁再发布  
- [x] 部分唯一/scope 锁分配 generation  
- [x] competitor_key / export_kind 禁 NULL  
- [x] 旧代 TTL vs 证据引用 / evidence_expired  

## 冻结包（缺则不可冻）

字典 / OpenAPI / 规则 / 导入 / GEO / 矩阵 / 队列 / 保留 / fixtures

## 签字

| 轮次 | 结论 |
| --- | --- |
| 五轮 | 8.6/10；继续评审，**勿开工** |
| 产品/技术 OQ5 | ☐ |
