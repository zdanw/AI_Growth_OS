# 可靠性测试矩阵（实现期副本）

实现阶段只读副本。权威源：`docs/superpowers/design-freeze/reliability-test-matrix.md`。冲突以冻结包为准；本文件随 Task 17 同步。

| 场景 | 预期 | Task |
| --- | --- | --- |
| page complete, query partial | 日可排名 | T9/T10 |
| 无 key 多事件 | 不被唯一索引压成 1 行 | T2/T11 |
| unique unsupported / 抽样/(other) | 不进 known realized | T11/T13 |
| 同 unique 跨 LP | 不双计 | T11/T13 |
| 历史全套版本重算 | 钉住；缺版本则失败 | T13 |
| 归属歧义 | revision++；Outbox；stale；Value Recompute | T11/T13 |
| 缺口日早于 scope_start | unique partial/unknown | T11 |
| 来源 coverage 变更 | 旧 scope proof 失效 | T11 |
| GA4 Outbox done | 不 clear LPV head | T11/T13 |
| Value 早于 Outbox | 等待 blocker；禁用旧 conversion fresh | T13 |
| 旧 Worker + 新 stale | 不得 clear | T13 |
| Manifest 非事务拼接 | 禁止（测一致性快照） | T13 |
| 输入更新未入队 | 禁止（同事务） | T9–T13 |
| sync_batch 中断 | 数据与 coverage 无部分提交 | T9–T11 |
| 窗口 1 日 partial | 窗口 partial | T13 |
| 窗口 1 日必要 failed | 窗口 failed | T13 |
| 无启用定义 | LPV 非 known+0 冒充 | T13 |
| 跨 Property Daily | UK 含 binding_id 不覆盖 | T2/T11 |
| currency_mismatch | 页面 partial | T13 |
| DNS 变化 | Transport 阻止 | T12 |
| 删站与 running batch | 串行；audit 保留 | T15 |
