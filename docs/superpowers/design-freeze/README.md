# M0 设计冻结包

**状态：** **已冻结并用于实现**（2026-12-02 进度回填）。第一阶段 M1–M4 / T1–T17 已按本包落地；本目录仍为字段与契约的只读权威。

本目录为权威设计交付物。实现期同步副本至：

- `apps/api/docs/DATA_DICTIONARY.md`
- `apps/api/docs/GA4_CAPABILITIES.md`
- `apps/api/docs/openapi-frozen.md`
- `docs/ops/backup-retention.md`
- `docs/ops/egress-firewall.md`
- `docs/qa/reliability-test-matrix.md`

| 文档 | 用途 | 完成 |
| --- | --- | --- |
| [DATA_DICTIONARY.md](./DATA_DICTIONARY.md) | 全表字段/UK/索引/FK/ON DELETE | [x] |
| [openapi-frozen.md](./openapi-frozen.md) | API 契约 | [x] |
| [GA4_CAPABILITIES.md](./GA4_CAPABILITIES.md) | 能力与质量门槛 | [x] |
| [reliability-test-matrix.md](./reliability-test-matrix.md) | 必测矩阵 | [x] |
| [backup-retention.md](./backup-retention.md) | 备份保留 | [x] |
| [egress-firewall.md](./egress-firewall.md) | 出站防火墙 | [x] |
| [QUEUE_CONTRACTS.md](./QUEUE_CONTRACTS.md) | Outbox + Value Recompute | [x] |
| [LPV_STATUS_RULES.md](./LPV_STATUS_RULES.md) | 日/窗口状态与 rankable | [x] |

**规则：** 文档内禁止「…」「同理」「待定」作为最终状态；缺口必须显式列为未完成并阻塞冻结。  
**变更：** 冻结后若需改字段/契约，先改本目录并同步实现副本，再改代码；禁止在 Task 内静默发明字段。

---

# 第二期设计冻结包（AI Growth Engine · M0 进行中）

**状态：** **草案 / 未冻结**（2026-12-04 起草，M0 评审中）——**与上方一期「已冻结」状态严格区分**；冻结前禁止 T1–T16 任何实现。

| # | 文档 | 用途 | 状态 |
| --- | --- | --- | --- |
| 1 | [../specs/2026-12-04-ai-growth-engine-design.md](../specs/2026-12-04-ai-growth-engine-design.md) | 主 Spec：范围/架构/模块职责三分/数据流/业务规则 | 草案 |
| 2 | [AI_DIAGNOSIS_RULES.md](./AI_DIAGNOSIS_RULES.md) | R1–R3 全规则 15 字段规格、双版本、数据门禁、快照裁剪 | 草案 |
| 3 | [AGENT_TASK_CONTRACT.md](./AGENT_TASK_CONTRACT.md) | 生成/人工任务状态二分、迁移表、审计、禁止执行边界 | 草案 |
| 4 | [CHAT_CONTEXT_CONTRACT.md](./CHAT_CONTEXT_CONTRACT.md) | 数据范围白名单、claims JSON、SSE、反编造、Prompt Injection 防护 | 草案 |
| 5 | [LLM_PROVIDER_CONTRACT.md](./LLM_PROVIDER_CONTRACT.md) | DeepSeek 双 ID 计量、fail-closed 限额、密钥、降级 | 草案 |
| 6 | [DATA_DICTIONARY_PHASE2.md](./DATA_DICTIONARY_PHASE2.md) | **9 张新表**字段级定义（含 `llm_reservations` 权威预留账本 + `llm_reservation_tombstones` 永久幂等墓碑）+ 触发器契约（一期字典零修改） | 草案 |
| 7 | [OPENAPI_PHASE2.md](./OPENAPI_PHASE2.md) | 二期端点/错误码/SSE 契约（一期契约零修改） | 草案 |
| 8 | [AI_GROWTH_RELIABILITY_MATRIX.md](./AI_GROWTH_RELIABILITY_MATRIX.md) | **48 个**可靠性场景（A7/B5/C16/D7/E5/F8）的冻结预期结果 | 草案 |
| 9 | [../../ops/egress-firewall-phase2.md](../../ops/egress-firewall-phase2.md) | DeepSeek 出站策略：独立通道、base_url 仅环境变量、DNS 钉住、禁跨主机重定向、放行清单 | 草案 |
| 10 | [../../ops/QUEUE_CONTRACTS_PHASE2.md](../../ops/QUEUE_CONTRACTS_PHASE2.md) | 诊断/建议队列、4 个 cron、资源并发上限、观测告警（一期队列契约零修改） | 草案 |
| 11 | [../../ops/retention-and-site-delete-phase2.md](../../ops/retention-and-site-delete-phase2.md) | **9 表**保留期（账本归档→永久墓碑）、被引用版本豁免 TTL、站点删除时在途 run 与 Redis 键处置（一期保留策略零修改） | 草案 |

**冻结进度：** 0/11 已评审。冻结判定标准见实施计划 `plans/2026-12-04-phase2-ai-growth-engine.md`（v1.15）「冻结声明条件」与「跨文档一致性检查清单」。
