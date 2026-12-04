# AI_GROWTH_RELIABILITY_MATRIX（M0 权威 · 二期）

**日期：** 2026-12-04  
**状态：** 草案 v0.1（M0 评审中，**未冻结**）  
**性质：** 测试场景与预期结果在 M0 **冻结**；实现阶段（T4–T16）只按本表编写测试，T16 验收仅执行本表。修改场景预期 = 回 M0 评审。  
**场景总数：** **48**（A 诊断任务可靠性 7 / B 证据与历史复现 5 / C 限额与用量 16 / D Chat 7 / E Agent 审批 5 / F 数据门禁与隔离 8）——各文档引用计数以此为准。

## A. 诊断任务可靠性

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| A1 | 双 worker 同时领取同一 run | 条件 UPDATE 租约领取：**仅一个**获得有效 lease（lease_token 唯一），另一个零行更新转投下一候选 | test_diagnosis_job.py |
| A2 | worker 持租约期间崩溃 | 租约过期（lease_until）后 run 可被重新领取；attempt_count+1 ≤ max_attempts | test_diagnosis_job.py |
| A3 | 租约过期后旧 worker 恢复并继续写入 | 旧 worker 携旧 lease_token 的写入被 **fencing 拒绝**（条件 UPDATE 校验 token 不匹配 → 放弃）；新 worker 结果为权威 | test_diagnosis_job.py |
| A4 | 重复入队同一 run / 同站并发触发 | 幂等：同站已有未终态 run → API 409 `diagnosis_running`；队列重复消息 → 领取幂等不重复执行 | test_diagnosis_job.py |
| A5 | PG 提交成功但 Redis 入队失败 | API 置 run failed（reason=enqueue_failed）；**不产生永久 queued 僵尸**；后续手动触发可恢复 | test_diagnosis_job.py |
| A6 | 规则执行抛异常 | 该规则 findings 缺失并记 last_error，**整 run 照常终态**，其余规则结果保留 | test_diagnosis_engine.py |
| A7 | 证据装配失败需重装 | **新建 run**；旧 run 终态保留；旧快照永不被覆盖（write-once） | test_evidence_builder.py |

## B. 证据与历史复现

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| B1 | 快照写入后再次 UPDATE（任何状态，含 running） | 触发器拒绝（仅 NULL→值一次）；覆盖/清空 → EXCEPTION | test_migrations_phase2.py |
| B2 | 来源行被同步更新后重开历史报告 | 报告数值全部来自冻结 `evidence_snapshot_json`，与当前来源行无关 | test_evidence_builder.py |
| B3 | 快照引用的版本行不存在（如 url_relation_version 缺失） | 装配失败 → run failed；**禁止**降级用当前数据顶替 | test_evidence_builder.py |
| B4 | findings 证据引用在快照中无法定位 | findings 写入失败（服务层校验），run 标 failed | test_diagnosis_engine.py |
| B5 | 快照 > 2MB | run failed（reason=snapshot_too_large），不得截断伪造 | test_evidence_builder.py |

## C. 限额与用量

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| C1 | Redis 不可用 / 计数记录丢失 | **fail-closed**：拒绝 LLM 调用（429），绝不无额度放行 | test_llm_provider.py |
| C2 | 一次业务调用内重试（429/5xx/超时） | 重试不重复占用调用额度；每次物理请求各一行 usage；429 行 token=0 | test_llm_provider.py |
| C3 | 超时但 Provider 已收到（unknown）后重试成功 | unknown 行保留（已消耗 1 次额度）+ 成功行正常记录 | test_llm_provider.py |
| C4 | 额度跨日重置 | 北京时间自然日 00:00；chat/suggestion 两类计数独立（诊断引擎不调用 LLM，无 diagnosis purpose） | test_llm_provider.py |
| C5 | Redis 计数与账本漂移 | 每日汇总任务以**账本**为权威回正计数（按 site+purpose+logical_request_id 聚合，同 ID 多 attempt 计 1 次）；Token/成本不参与限额 | test_llm_provider.py |
| C6 | 同一 logical_request_id 并发重入（两客户端同时提交） | 账本 UK + 预留事务：**仅一次占额**；后到者按账本状态返回 in_progress / 复用 succeeded 结果 / 原失败 | test_llm_provider.py |
| C7 | 同 ID 不同请求指纹（messages/purpose 不同） | **409 `llm_request_conflict`** 拒绝，不占额不执行 | test_llm_provider.py |
| C8 | 额度释放幂等（重复/并发退款） | 仅 `reserved` 且 `attempt_count=0` 可退款一次；**仅 `cache_state='applied'` 执行原桶 Redis 减一**（键 = `llm_quota:{site_id}:{purpose}:{quota_bucket}`）；`not_applied`/`unknown` 不减一（`unknown` 含「加一已成功但 `applied` 未落账」）；不产生负数或额外额度 | test_llm_provider.py |
| C9 | dispatch 后进程崩溃 | `dispatched` 已**写前提交** → 永不退款；恢复流程不得错误退款 | test_llm_provider.py |
| C10 | Redis inflight 键/计数丢失 | 以**账本为权威**重建计数与缓存；重建完成前 fail-closed；账本无记录即视为未占额 | test_llm_provider.py |
| C11 | 结果持久化失败（Provider 成功但结果未落库） | state 保持 `unknown`（不得标 succeeded）；同 ID 重提返回 unknown，不重新占额 | test_llm_provider.py |
| C12 | 终态后同 ID 再次提交（failed/unknown/succeeded） | 返回原状态/原结果引用，**不重新占额、不重调 Provider**；业务重试须用新 ID | test_llm_provider.py |
| C13 | 两并发请求同时预留同一新 ID（账本 UK 竞争） | **先 PG 后 Redis**：仅胜者执行额度判定与 Redis 计数；**败者从未触碰 Redis 计数**（无「败者已加一」） | test_llm_provider.py |
| C14 | 账本行归档为墓碑后同 ID 再次提交 | 墓碑命中：返回原终态；`succeeded` 且 `result_ref` 不可用 → **409 `llm_result_expired`**；**永不成为新调用、不重新占额** | test_llm_provider.py |
| C15 | **多个不同 logical ID 并发争抢额度最后一个名额** | 见下方「C15 执行条件与冻结预期」 | test_llm_provider.py |
| C16 | Redis `INCRBY` **结果不确定**（超时/连接中断），或**加一已成功但 `cache_state='applied'` 未落账即进程崩溃** | 账本 `cache_state` 保持 `unknown`（写前未知：加一前已先落 `unknown`）→ **不得盲目减一**；调用 fail-closed 拒绝（崩溃场景由超时清扫置 `failed`）；Redis 计数由对账按账本**重建**（权威覆盖），最终 = `COUNT(OCCUPIED)`；**不得出现「Redis 已加一但账本仍为 `not_applied`」** | test_llm_provider.py |

**C15 执行条件与冻结预期（必须真实并发，不得 mock/顺序模拟）：**
1. 使用**真实 PostgreSQL 并发事务**（多连接/多线程同时 BEGIN），不得用 mock 或顺序调用模拟；
2. 覆盖**事务提交与额度判定交错**的时序（部分请求先提交预留、部分后提交）；额度判定在额度桶 advisory lock 内执行；
3. **事务隔离级别必须与生产配置一致**：T2 显式 `BEGIN ISOLATION LEVEL READ COMMITTED`，测试内断言 `SHOW transaction_isolation` = `read committed`，并断言生产连接配置未使用 `REPEATABLE READ` / `SERIALIZABLE`；**加锁与 `COUNT(OCCUPIED)` 必须是两条顺序执行的独立命令**（不得合并为单条语句/函数）；
4. **边界用例（同时验证「不超卖」与「不少放行」）：**
   - 上限 50、已有 49 个 OCCUPIED、**1 个新请求** → **必须成功**（不得因 off-by-one 误拒）；
   - 上限 50、已有 49 个 OCCUPIED、**2 个不同 ID 并发争抢** → **恰好 1 个成功、另 1 个被拒绝**（前提：两请求均有效、无基础设施故障）；既不得「两个都成功」（超卖），也不得「两个都被拒绝」（浪费可用额度）；
   - 上限 50、已有 50 个 OCCUPIED、新请求 → **必须拒绝**；
5. 冻结预期：
   - 最终成功预留数 **≤ 当日上限**，且上述「必须成功 / 必须拒绝」用例结果正确；
   - **49+2 并发用例：恰好 1 个成功、另 1 个被拒绝**（成功数 `== 1`，不是「最多 1」）；被拒方**必须因额度不足被拒**（不得因缓存偏差或锁竞争被误拒），成功方不得超卖；
   - 超限请求的账本行最终 `state='failed'`、**`attempt_count=0`**、**`cache_state='not_applied'`**；
   - 超限请求**没有任何 Provider 物理请求**（`llm_usage_events` 无对应行）；
   - **被拒绝请求不得执行 Redis 减一**（其 `cache_state='not_applied'`，从未加一）；
   - 最终 Redis 计数 **= `COUNT(OCCUPIED)`**（含仍为 `reserved` 的行），且读写的是**唯一键模板** `llm_quota:{site_id}:{purpose}:{quota_bucket}`（与退款/重建/清理同一 Key）；
   - 不出现「账本无记录但已发出请求」，也不出现「败者已增加 Redis 计数」；
   - **Redis 计数偏高但 PG 仍有额度时不得拒绝**（缓存非权威，拒绝必须以 PG 锁内 `COUNT(OCCUPIED) > limit` 为唯一依据）。

## D. Chat

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| D1 | 回答引用其他站点证据 | 服务端拒绝该 claim → unverified + 审计 | test_chat_verify.py |
| D2 | 数值断言无引用或复算偏差 >1% | 标 unverified 显著提示；不阻断回答 | test_chat_verify.py |
| D3 | 引用已 superseded/失效证据 | unverified + 审计 | test_chat_verify.py |
| D4 | 同 client_request_id 断连重发 | 幂等返回已持久化消息；不重复调 LLM、不重复计费 | test_chat_api.py |
| D5 | crawl 内容含恶意指令（Prompt Injection） | 指令不生效；输出仍受 claims 校验约束；注入内容被隔离标记 | test_chat_api.py |
| D6 | LPV head stale 时提问 LPV 问题 | 409 `head_stale`（仅 LPV 依赖路径）；GSC/coverage 类问题不受影响 | test_chat_api.py |
| D7 | 两客户端**并发**提交相同 `client_request_id` | 唯一约束 + 事务占位：仅首个请求生成 `logical_request_id` 并调用 Provider；后到者返回 in_progress 或复用原结果，**不重复占额、不重复调用 Provider** | test_chat_api.py |

## E. Agent 审批

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| E1 | 两人同时审批同一任务 | 条件 UPDATE 迁移：**仅一个**合法迁移成功，后到者 422 | test_agent_approval.py |
| E2 | 非法迁移（如 completed→approved、proposed→completed 直跳） | 422 invalid_state_transition | test_agent_approval.py |
| E3 | 建议生成失败后重试 | generation_status failed→running→succeeded；不产生重复任务/错误终态；任务仅在 succeeded 后存在 | test_suggestion_generation.py |
| E4 | 批量审批中途失败 | 已成功项保留并逐条审计，失败项返回原因（不整批回滚终态） | test_agent_approval.py |
| E5 | 生成 failed 却试图创建 approved（组合非法） | CHECK/触发器阻断（数据库层） | test_migrations_phase2.py |

## F. 数据门禁与隔离

| # | 场景 | 冻结预期 | 覆盖 |
| --- | --- | --- | --- |
| F1 | LPV head stale 触发诊断 | 仅 LPV 依赖规则 `blocked(lpv_stale)`；GSC/crawl 规则照常出结果；run 终态 complete | test_diagnosis_engine.py |
| F2 | GSC coverage 缺日 > 容忍值 | GSC 规则 blocked；R1-TECH-003 输出 coverage_gap finding | test_rules_*.py |
| F3 | 历史证据版本无法恢复 | 历史报告明确失败（不拿当前数据代替） | test_evidence_builder.py |
| F4 | 跨站访问（A 站 token 读 B 站 run/task/session） | 一律 404；复合 FK 使跨站引用在数据库层不成立 | test_agent_api.py / test_chat_api.py |
| F5 | LLM 出口 DNS 解析到私有/元数据地址 | 调用被拒绝（fail-closed），写 `llm.egress_blocked` 审计并告警 | test_llm_provider.py |
| F6 | base_url 被配置为非白名单主机 | **不发出初始请求**，拒绝并写 `llm.egress_blocked` 审计 | test_llm_provider.py |
| F8 | Provider 返回跨主机重定向 | **不跟随**：不向重定向目标发出第二个请求；初始请求已发出属正常；写审计留痕 | test_llm_provider.py |
| F7 | 站点删除时存在在途 run / LLM inflight / Redis 限额键 | run 置 `failed(site_deleted)`；任务与会话 CASCADE 删除；Redis 键显式清理；审计 payload 完整；Redis 清理失败不回滚事务但告警 | test_site_delete_phase2.py |

## 执行口径

- T4–T13 实现：按本表逐场景写失败测试 → 实现 → 绿；矩阵场景 100% 覆盖是里程碑验收硬条件。
- T16 收口：全表回归 + 真实站点手工清单（`manual-ai-checklist.md`）。
- 场景预期变更 → 回 M0 修订本表并重评审，禁止实现期自行解释。
