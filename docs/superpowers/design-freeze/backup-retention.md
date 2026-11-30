# 备份与保留策略

**状态：** 设计冻结稿

## PostgreSQL

- 每日逻辑备份（pg_dump 或快照）保留 **30** 天。  
- 周备份额外保留 **12** 周。  
- 备份含全部业务库；加密存储。  

## 对象 / 日志

- API/Worker 应用日志保留 **14** 天（可配置）。  
- `audit_events`：**不**因站点删除物理清理历史审计行（`site_id_historical`）。  

## 同步与爬虫产物

- `sync_jobs` / `crawl_*` 终态记录保留 **90** 天可查。  
- Coverage history / scope proof：**append-only**，一期不做自动 TTL 删除。  

## 恢复

- RPO 目标 ≤ 24h；恢复演练文档化于运维手册（实现期）。
