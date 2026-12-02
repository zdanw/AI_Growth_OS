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
