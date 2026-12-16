# Phase 3 Execution Ledger

**阶段：** **M0 FROZEN** · **M1 DONE** · **M2 DONE** · **M3 AUTHORIZED**（2026-12-16）  
**OQ：** OQ-FINAL-1 **SIGNED**  
**Formal：** **PASS**  
**冻结基线 SHA：** `31b6a2ae4f318659e0d918a28ae3317429751e98`  
**ERRATA-1：** `6424938`  
**M1 落地：** `cd92921`  
**M2 落地：** `3030405`

| 项 | 状态 |
| --- | --- |
| M0 FROZEN | **是** |
| **M1 Backlinks** | **DONE** |
| **M2 GEO** | **DONE** |
| **M3 Agent D18** | **DONE**（A–F；G 保留 finding_id 别名） |

**M1 范围：** scopes/jobs/edges/observations/coverage · linking_sites 导入 · freshness · R4 NEED/GAP · 替换 EXT 占位 · ruleset `phase3-r6-geo-v1`

**M2 范围：** question banks · runs/slots/close · parse jobs · citation · metrics · geo_findings（**不含** D18/agent_tasks）

**M3 范围：** D18 A–F（列回填、双 UK、task_type 扩展、读路径 coalesce、`geo_tasks_enabled`）；G 可选保留 `finding_id` 别名
