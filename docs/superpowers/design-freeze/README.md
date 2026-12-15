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

# 第二期设计冻结包（AI Growth Engine · M0 **已冻结**）

**状态：** **已冻结，允许启动 T1**（2026-12-09）——与上方一期「已冻结」并列；二期实现须遵守本包，不得修改一期冻结语义。

**评审记录：** 2026-12-09 用户授权交叉审查通过（生产级收敛方案 A + 一期接入对齐）。审查中关闭阻塞项：egress 矩阵计数 47、R1 快照字段名对齐 `crawl_urls.error/fetched_at`、API `rate_limited` Redis 不可用 fail-open、路径 `/api/v1`、诊断触发分级门禁（无整 run `head_stale` 409）。一期冻结文件未改动。

| # | 文档 | 用途 | 状态 |
| --- | --- | --- | --- |
| 1 | [../specs/2026-12-04-ai-growth-engine-design.md](../specs/2026-12-04-ai-growth-engine-design.md) | 主 Spec | **已冻结** v0.12 [x] |
| 2 | [AI_DIAGNOSIS_RULES.md](./AI_DIAGNOSIS_RULES.md) | R1–R3、`brand_name`、R1↔crawl 映射 | **已冻结** v0.3 [x] |
| 3 | [AGENT_TASK_CONTRACT.md](./AGENT_TASK_CONTRACT.md) | 状态机、双入口优先级 | **已冻结** v0.2 [x] |
| 4 | [CHAT_CONTEXT_CONTRACT.md](./CHAT_CONTEXT_CONTRACT.md) | Chat 上下文/claims/SSE | **已冻结** v0.2 [x] |
| 5 | [LLM_PROVIDER_CONTRACT.md](./LLM_PROVIDER_CONTRACT.md) | DeepSeek、PG 限额、Redis 可选 | **已冻结** v0.2 [x] |
| 6 | [DATA_DICTIONARY_PHASE2.md](./DATA_DICTIONARY_PHASE2.md) | **8 张新表** | **已冻结** v0.2 [x] |
| 7 | [OPENAPI_PHASE2.md](./OPENAPI_PHASE2.md) | 二期端点 `/api/v1` | **已冻结** v0.3 [x] |
| 8 | [AI_GROWTH_RELIABILITY_MATRIX.md](./AI_GROWTH_RELIABILITY_MATRIX.md) | **47** 场景 | **已冻结** v0.2 [x] |
| 9 | [../../ops/egress-firewall-phase2.md](../../ops/egress-firewall-phase2.md) | DeepSeek 出站 | **已冻结** v0.2 [x] |
| 10 | [../../ops/QUEUE_CONTRACTS_PHASE2.md](../../ops/QUEUE_CONTRACTS_PHASE2.md) | 诊断/建议队列与 cron | **已冻结** v0.2 [x] |
| 11 | [../../ops/retention-and-site-delete-phase2.md](../../ops/retention-and-site-delete-phase2.md) | 保留与删站 | **已冻结** v0.2 [x] |

**冻结进度：** **11/11 已评审并冻结。** 允许按实施计划启动 **T1**（仍禁止绕过字典/契约发明字段）。
