# AI Growth OS — Authority & GEO Engine（第三期）设计规格

**日期：** 2026-12-16  
**状态：** **草案 v0.4.1+r6 — M0 预审收敛；NOT FROZEN；禁止业务代码**  
**评审：** r1–r5 · **r6** `reviews/2026-12-16-phase3-m0-r6-review.md`

| ID | 修正 |
| --- | --- |
| D17–D29 | 同 r5 |
| D30 | **`geo_parse_jobs`** 独立；Run 仅 open/closed/failed；Queue WHERE 含 status |
| D31 | incremental freshness **仅**来源时间证明；禁 last_observed_at 刷新 |
| D32 | partial close **保留 pending**；completion=partial；close 不批量 skipped |
| D33 | Run 幂等：`request_fingerprint`；冲突 409 |

## 要点

- **发布：** `backlink_import_scopes` 行锁事务（D25）。  
- **R4：** 仅 `fresh`；linking_sites；domain_norm + **钉扎 psl_version**。  
- **GEO：** close 同事务建 parse job；partial ≠ complete；official 需 complete。  
- **OQ：** 终值已写，**签字栏空**。Formal **未批准**。
