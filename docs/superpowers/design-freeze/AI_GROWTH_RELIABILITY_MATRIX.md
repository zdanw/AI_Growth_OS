# AI_GROWTH_RELIABILITY_MATRIX（M0 权威 · 二期）

**日期：** 2026-12-09  
**状态：** **已冻结** v0.2（2026-12-09）——**47** 场景（A7/B5/C15/D7/E5/F8）。  
**评审记录：** 2026-12-09 — 用户授权交叉审查通过（接入对齐 + 生产级收敛方案 A）；阻塞项已关闭（egress 矩阵 47、R1 快照字段名、API rate_limit fail-open、路径 `/api/v1`、诊断分级门禁）。  
**性质：** 测试场景与预期结果在 M0 **冻结**；实现阶段只按本表编写测试。修改场景预期 = 回 M0 评审。

## A. 诊断任务可靠性

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| A1 | 双 worker 同时领取同一 run | 条件 UPDATE：**仅一个**获得有效 lease | test_diagnosis_job.py |
| A2 | worker 持租约期间崩溃 | 租约过期后可重领；attempt_count+1 ≤ max_attempts | test_diagnosis_job.py |
| A3 | 租约过期后旧 worker 恢复写入 | 旧 lease_token 写入被 **fencing 拒绝** | test_diagnosis_job.py |
| A4 | 重复入队 / 同站并发触发 | 未终态 run → 409 `diagnosis_running`；队列领取幂等 | test_diagnosis_job.py |
| A5 | PG 提交成功但 Redis 入队失败 | run failed(enqueue_failed)；无永久 queued 僵尸 | test_diagnosis_job.py |
| A6 | 规则执行抛异常 | 该规则缺失 + last_error；整 run 照常终态 | test_diagnosis_engine.py |
| A7 | 证据装配失败需重装 | **新建 run**；旧快照永不覆盖 | test_evidence_builder.py |

## B. 证据与历史复现

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| B1 | 快照写入后再次 UPDATE | 触发器拒绝 | test_migrations_phase2.py |
| B2 | 来源行更新后重开历史报告 | 数值全部来自冻结快照 | test_evidence_builder.py |
| B3 | 快照引用版本行不存在 | 装配失败 → run failed；禁止当前数据顶替 | test_evidence_builder.py |
| B4 | findings 证据无法在快照定位 | findings 写入失败；run failed | test_diagnosis_engine.py |
| B5 | 快照 > 2MB | run failed(snapshot_too_large) | test_evidence_builder.py |

## C. 限额与用量（15）

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| C1 | Redis 不可用 | **PG 仍准入并调用**；`redis_synced=false`；写 `llm.redis_sync_failed`；**不得**因 Redis 拒绝对话/建议 | test_llm_provider.py |
| C2 | 一次业务调用内重试 | 不重复占额；每次物理请求一行 usage | test_llm_provider.py |
| C3 | Provider 超时后 unknown 再成功 | unknown 行保留（已占额）+ 成功行正常 | test_llm_provider.py |
| C4 | 额度跨日重置 | 北京日 00:00；chat/suggestion 独立 | test_llm_provider.py |
| C5 | Redis 与账本漂移 | 对账以账本重建 `COUNT(OCCUPIED)`；usage 不参与额度 | test_llm_provider.py |
| C6 | 同一 logical_request_id 并发重入 | UK：**仅一次占额**；后到者 in_progress/复用/原失败 | test_llm_provider.py |
| C7 | 同 ID 不同指纹 | 409 `llm_request_conflict` | test_llm_provider.py |
| C8 | 退款幂等 | 仅 REFUNDABLE；仅 `redis_synced=true` 时原桶减一 | test_llm_provider.py |
| C9 | dispatch 后进程崩溃 | 永不退款 | test_llm_provider.py |
| C10 | Redis 键丢失 | 账本重建缓存；**重建期间 PG 继续准入** | test_llm_provider.py |
| C11 | 结果持久化失败 | state=unknown；同 ID 不重占额 | test_llm_provider.py |
| C12 | 终态后同 ID 再提交 | 返回原状态/结果；不重调 Provider | test_llm_provider.py |
| C13 | 两请求同新 ID UK 竞争 | 仅胜者占额；败者从未触碰 Redis | test_llm_provider.py |
| C14 | 多不同 ID 争抢最后名额 | 见下方 C14 条件（原 C15） | test_llm_provider.py |
| C15 | Redis INCR 失败/超时 | **继续调用**；`redis_synced=false`；对账重建；不得盲目减一 | test_llm_provider.py |

**C14 执行条件（真实 PG 并发，禁 mock）：**
1. 多连接同时 BEGIN；覆盖提交与判定交错；额度桶 advisory lock。
2. T2 显式 `READ COMMITTED`；加锁与 COUNT 分两条语句。
3. 边界：上限 50 已有 49 → 1 新请求必须成功；49+2 并发 → **恰好 1 成功**；已有 50 → 必须拒绝。
4. 超限行 `state=failed`、`attempt_count=0`、`redis_synced=false`；无 Provider 请求；无 Redis 减一。
5. Redis 偏高但 PG 仍有额度时不得拒绝。

## D. Chat

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| D1 | 引用他站证据 | unverified + 审计 | test_chat_verify.py |
| D2 | 无引用或复算偏差 >1% | unverified；不阻断回答 | test_chat_verify.py |
| D3 | 引用已失效证据 | unverified + 审计 | test_chat_verify.py |
| D4 | 同 client_request_id 断连重发 | 幂等；不重复调 LLM | test_chat_api.py |
| D5 | Prompt Injection | 指令不生效；claims 仍校验 | test_chat_api.py |
| D6 | LPV head stale 问 LPV | 409 `head_stale`；非 LPV 问题不受影响 | test_chat_api.py |
| D7 | 并发同 client_request_id | 仅一次占额与调用 | test_chat_api.py |

## E. Agent 审批

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| E1 | 两人同时审批 | 仅一个合法迁移 | test_agent_approval.py |
| E2 | 非法迁移 | 422 | test_agent_approval.py |
| E3 | 建议生成失败后重试 | 不产生错误终态；仅 succeeded 后有任务 | test_suggestion_generation.py |
| E4 | 批量审批中途失败 | 成功项保留并逐条审计 | test_agent_approval.py |
| E5 | 生成 failed 却 approved | CHECK 阻断 | test_migrations_phase2.py |

## F. 数据门禁与隔离

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| F1 | LPV stale 触发诊断 | 仅 LPV 规则 blocked；run complete | test_diagnosis_engine.py |
| F2 | GSC coverage 不足 | GSC 规则 blocked | test_rules_*.py |
| F3 | 历史证据不可恢复 | 历史报告显式失败 | test_evidence_builder.py |
| F4 | 跨站访问 | 404；复合 FK 阻断 | test_agent_api.py / test_chat_api.py |
| F5 | DNS 解析到私有地址 | 拒绝 + `llm.egress_blocked` | test_llm_provider.py |
| F6 | base_url 非白名单 | 不发出请求 + 审计 | test_llm_provider.py |
| F7 | 站点删除含在途 run/LLM/Redis | run failed(site_deleted)；CASCADE；Redis 显式清理 | test_site_delete_phase2.py |
| F8 | Provider 跨主机重定向 | 不跟随；审计留痕 | test_llm_provider.py |

## 执行口径

- T4–T13：按本表写失败测试 → 实现 → 绿；100% 覆盖为里程碑硬条件。
- T16：全表回归 + `manual-ai-checklist.md`。
- 场景预期变更 → 回 M0，禁止实现期自行解释。
