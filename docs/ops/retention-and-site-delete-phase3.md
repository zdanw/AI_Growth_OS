# retention-and-site-delete-phase3（编制稿 · PRE-REVIEW · r5）

**状态：** PRE-REVIEW DRAFT

## 保留

| 数据 | TTL | 豁免 |
| --- | --- | --- |
| backlink jobs/edges/observations/coverage/scopes | 365d | diagnosis evidence 引用的 generation |
| geo runs/parse_jobs/slots/answers/slot_events/citation_events/snapshots | 180d | geo_findings 引用 |
| geo_findings | 同二期 findings | |
| question_bank_versions | 永久（published/superseded） | |

## 清理顺序

1. 豁免 id 集合  
2. citation_events → answers → slot_events → slots → runs  
3. edges → observations → coverage → jobs（scopes 行可保留至无 generation）  
4. audit `retention.phase3_purge`

## 删站（并发安全）

**同一站点级事务 / 行锁：**

```text
BEGIN
  SELECT id FROM sites WHERE id=:id FOR UPDATE;
  -- 标记 deleting（禁 POST imports / POST geo/runs / 入队）
  UPDATE sites SET lifecycle='deleting' …;
  -- 检查无有效 lease
  IF EXISTS (… lease_until >= now() …) THEN
     ROLLBACK; → API 422 jobs_in_flight
  END IF;
  DELETE FROM sites WHERE id=:id;  -- CASCADE 三期表
COMMIT
```

「禁新 job」与「检查 lease」必须在 **同一把站点锁** 下，避免检查后入队。  
随后 Redis 清键；audit `site.deleted` + phase3_tables=ok。
