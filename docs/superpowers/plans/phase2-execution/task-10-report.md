### Task 10 报告：服务端 claims 证据校验

**日期：** 2026-12-11　**状态：** DONE（chat_verify 11 + chat_api 15 = 26 passed）

## 交付物

| 文件 | 内容 |
| --- | --- |
| `apps/api/app/services/chat_verify.py` | ① `parse_model_output`（T9 保留）② `validate_claims_schema` ③ **`verify_claims` 真实校验器**（替换 T9 stub） |
| `apps/api/app/services/chat_context.py` | 增量：`lpv_snapshot_id` 进 ChatContext 并入装配指纹 |
| `apps/api/tests/test_chat_verify.py` | 11 个测试 |

## 冻结 §3.1 七条校验对照

| # | 校验 | 实现与 reason 码 |
| --- | --- | --- |
| 1 | 引用存在可定位 | `evidence_not_found` / `evidence_not_locatable` / `evidence_missing` |
| 2 | 归属本站 | `cross_site_reference`（UrlIdentity.site_id 比对）+ **审计** |
| 3 | 归属当前上下文快照 | 装配指纹钉住 `lpv_snapshot_id`；head 指向新快照 → `snapshot_superseded` |
| 4 | 数值可复算（>1% → unverified） | metric ∈ {realized_value, landing_page_realized_value} 与 PageValueRow 绝对值比对 → `value_mismatch`；`unit="%"` 无法由单行复算 → `not_recomputable`（诚实降级，不假验证） |
| 5 | 不完整数据 | `landing_page_realized_value_status != known` → `incomplete_data` |
| 6 | 币种一致 | 三字母货币 unit 与行币种比对 → `currency_mismatch` |
| 7 | 证据未失效 | head stale → `evidence_stale`；快照被替换 → `snapshot_superseded` |

## 聚合与降级（§3.2）

- 全部 verified → `verified`；部分 → `partial`；全 unverified → `unverified`
- 每条 unverified claim 写 `audit_events(action="chat.claim_unverified")`（payload 含 claim/reasons/指纹/引用），与回答落库同事务
- 「数据不足」回答（结构化 JSON 无 claims）→ verify_status NULL，不误报；纯解释性文本（无数值断言）可 verified 不误报
- 校验失败**不阻断回答**（错误不抛出，逐条降级）

## 边界（诚实记录）

- 服务端可复算的证据目前仅 `lpv_head`/`page_value_rows` 白名单源；`gsc_raw` 等其他 source 标 `evidence_source_unverifiable`（unverified），不假验证——GSC 聚合行上下文注入属 T13+ 证据展开范围
- `%` 相对变化断言无法由快照单行复算 → unverified；如需支持需把窗口基线值并入证据块（T13 可评估）
