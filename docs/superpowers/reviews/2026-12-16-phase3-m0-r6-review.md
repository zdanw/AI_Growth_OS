# 第六轮评审纪要（M0 @ fdd82ee / r5）

**结论：** APPROVE_WITH_CHANGES — 继续预审；**不** Formal；**不**授权 M1/M2。

## P0 → 补丁

| ID | 问题 | 落盘 |
| --- | --- | --- |
| D30 | Run 与 parse 状态混淆；领取 SQL 缺 status | `geo_parse_jobs` + Queue WHERE |
| D31 | incremental 用 last_observed_at 刷新 | 来源时间证明；B19 |
| D32 | partial close 与 complete 冲突 | 保留 pending；不批量 skipped |

## P1

D33 请求指纹；PSL 钉扎 + domain golden 扩展。

**仍 NOT FROZEN**；OQ 未签。
