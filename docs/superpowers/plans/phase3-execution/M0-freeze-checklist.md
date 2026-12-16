# M0 Freeze Checklist（Authority & GEO · v0.7）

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
**规格正文勾选 ≠ 冻结包文件已交付**（字典 / OpenAPI / 契约 / 矩阵仍缺）。

## 六轮已写入（复核）

- [x] coverage 首次 INSERT+锁  
- [x] 部分唯一/scope 锁  
- [x] competitor_key / export_kind 禁 NULL  
- [x] 槽位 UNIQUE 方向 + 唯一计数  

## 七轮已写入（复核 — 仍须落入冻结包）

- [x] 指纹幂等 = **历史任一 published** 同指纹返回原 job（不要求 current；不改 current）  
- [x] `force_reimport` 显式 + 审计  
- [x] `geo_parse_results` staging ≠ 不可变 `geo_run_result_snapshots`  
- [x] `geo_run_slots` 合法槽位；expected_slots 创建时冻结  
- [x] 诊断 / 清理 / 发布 **同锁 coverage**  
- [x] edges URL_norm NOT NULL；指纹算法输入字段  

## 冻结包（缺则不可冻）

字典 / OpenAPI / 规则 / 导入 / GEO / 矩阵 / 队列 / 保留 / fixtures — **均未交付**

下一轮建议：只把上述契约抄进冻结包与测试矩阵，**勿扩功能**。

## 签字

| 轮次 | 结论 |
| --- | --- |
| 六轮 | 总体 ~8.85；勿开工 |
| 七轮 | Reddit **9.0** / GEO **8.8**；**APPROVE_WITH_CHANGES**；M0 **NOT FROZEN**；**IMPLEMENTATION NOT AUTHORIZED** |
| 产品/技术 OQ5 | ☐ |
