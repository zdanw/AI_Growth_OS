# retention-and-site-delete-phase3

**状态：** **M0 FROZEN** · **勘误 ERRATA-1**（对齐一期删站，不新增 `sites.lifecycle`）

## 保留

| 数据 | TTL | 豁免 |
| --- | --- | --- |
| backlink jobs/edges/observations/coverage/scopes | 365d | diagnosis evidence 引用的 generation |
| geo runs/parse_jobs/slots/answers/slot_events/citation_events/metric snapshots | 180d | geo_findings 引用 |
| geo_findings | 同二期 findings 保留策略 | |
| question_banks / question_bank_versions | published/superseded **永久** | |

## 清理顺序

1. 豁免 id 集合  
2. citation_events → answers → slot_events → slots → parse_jobs → runs  
3. edges → observations → coverage → competitor_sets → jobs（scopes 可保留至无 generation）  
4. audit `retention.phase3_purge`

## 删站（对齐一期 `site_delete` · ERRATA-1）

**原则：** 不扩展 `sites` 表；不引入 `lifecycle`；忙冲突与一期同码。

```text
BEGIN
  SELECT id FROM sites WHERE id=:id FOR UPDATE;   -- 与一期一致
  -- 若存在三期「进行中」作业则拒绝：
  --   backlink_import_jobs.status='running'
  --   OR geo_parse_jobs.status='running'
  --   OR (lease_until IS NOT NULL AND lease_until >= now())
  --   及一期既有 sync/crawl running 检查
  IF busy THEN
     ROLLBACK; → HTTP 409 code=site_busy   -- 禁止 422 jobs_in_flight
  END IF;
  -- pending 类作业：标 cancelled / failed(reason=site_deleted)（同一期 pending sync 取消）
  SET LOCAL app.allow_site_cascade_delete = 'on';  -- 若沿用一期触发器开关
  DELETE FROM sites WHERE id=:id;  -- CASCADE 三期表
COMMIT
```

写路径（imports / geo runs / 入队）在持有站点锁或等价检查下拒绝已删站点（worker 见 missing → ack + audit）。  
Redis：清 `bl:imp:{site_id}:*` / `geo:parse:{site_id}:*`。  
审计：既有 `site.deleted` + `phase3_tables=ok`。
