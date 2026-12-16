# M0 冻结勘误 ERRATA-1（对接一/二期）

**基线：** Formal FROZEN `31b6a2a`  
**性质：** 契约闭合 / 对齐现网删站；**非**功能扩展；**不**自动授权 M1 代码。

| 原缺口 | 处置 |
| --- | --- |
| G1 删站 lifecycle / 422 | **对齐一期**：`409 site_busy`；站点行锁；不新增 `sites.lifecycle` |
| G2 geo_findings 等过薄 | 字典 §6–11 补 banks/runs/slots/parse/metrics/`geo_findings` 列级 |
| G3 money identity | R4 NEED：`blocked(money_identity_missing)` |
| G4 edges to 身份 | `to_url` + `to_url_identity_id` + `identity_rules_version` |
| G5 observations FK | `FK url_identities` + 同站约束说明 |
| G6 规则列 | `has_linking_sites_sample` 存储列；`observed_with_links`=status 派生 |
| G7 coverage 列 | 字段表补全 |
| G8 geo_runs UK | `UK (site_id, id)` + parse 复合 FK |
| RISK-M3 读路径 | Agent 契约写明双写期 coalesce / 分支 JOIN |

**签字：** 技术勘误随本提交生效；产品知悉（OQ 终值未改阈值）。
