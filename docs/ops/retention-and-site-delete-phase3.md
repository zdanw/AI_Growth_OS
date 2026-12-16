# retention-and-site-delete-phase3（编制稿 · PRE-REVIEW）

**状态：** DRAFT

| 数据 | 保留 |
| --- | --- |
| backlink_import_jobs / edges / observations | 365d；被 evidence 引用的 generation 豁免 |
| geo runs / slots / answers / snapshots | 180d；被 geo_findings 引用豁免 |
| geo_findings | 同二期 findings 策略 |
| geo_question_bank_versions | 永久（published/superseded） |

**删站：** CASCADE 三期表；Redis 键前缀清理同二期模式。  
