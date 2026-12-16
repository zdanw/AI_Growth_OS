# retention-and-site-delete-phase3（编制稿 · PRE-REVIEW · r4）

**状态：** PRE-REVIEW DRAFT

## 保留

| 数据 | TTL | 豁免 |
| --- | --- | --- |
| backlink jobs/edges/observations/coverage | 365d | 仍被 diagnosis evidence_snapshot 引用的 generation |
| geo runs/slots/answers/snapshots/events | 180d | 被 geo_findings 引用的 run/snapshot |
| geo_findings | 同二期 findings | |
| question_bank_versions | 永久（published/superseded） | |

## 清理执行顺序（cron）

1. 计算豁免 generation/run id 集合。  
2. 删 answers → slot events → slots → runs（非豁免）。  
3. 删 edges → observations → coverage → jobs（非豁免）。  
4. 审计 `retention.phase3_purge` 含计数。

## 删站

1. 应用层：禁新 job。  
2. DB：`DELETE FROM sites` → CASCADE 三期表。  
3. Redis 键清理。  
4. 审计 `site.deleted` 已有则附加 phase3_tables=ok。  

**禁止**在仍有 running lease 时硬删（先标记 deleting 或等 lease 过期，契约：删站 API 422 `jobs_in_flight`）。
