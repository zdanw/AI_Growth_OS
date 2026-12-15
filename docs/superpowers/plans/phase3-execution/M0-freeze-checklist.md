# M0 Freeze Checklist（Authority & GEO · v0.6）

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
- [x] 旧代 TTL vs 证据引用 / evidence_expired 方向  

## 六轮已写入（复核 — 仍须落入冻结包）

- [x] `geo_raw_answers` **UNIQUE(run_id, question_id, platform)**；唯一槽位计数  
- [x] 重复提交 409 / 幂等；解析重试不双计  
- [x] fingerprint 幂等 **选 A**（已发布同指纹 → 返回原 job）  
- [x] edges 同代唯一键；CSV 去重；发布失败同事务回滚  
- [x] 证据引用查询 / 清理锁竞争 / `evidence_expired` 持久化 / 保留元数据  

## 冻结包（缺则不可冻）

字典 / OpenAPI / 规则 / 导入 / GEO / 矩阵 / 队列 / 保留 / fixtures  

**六轮建议：** 下一轮只做冻结前契约审查——把上表约束落到数据字典、事务步骤、并发/幂等测试用例与 OQ 签字，**勿扩功能范围**。

## 签字

| 轮次 | 结论 |
| --- | --- |
| 五轮 | 8.6/10；继续评审，**勿开工** |
| 六轮 | Reddit 9.0 / GEO 8.7 / 总体 8.85；**APPROVE_WITH_CHANGES**；M0 **NOT FROZEN**；**IMPLEMENTATION NOT AUTHORIZED** |
| 产品/技术 OQ5 | ☐ |
