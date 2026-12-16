# AUTHORITY_GEO_RELIABILITY_MATRIX（编制稿 · r6）

**状态：** PRE-REVIEW DRAFT — 非 FROZEN  
**场景定义合计：** **52**（B19 + G20 + A6 + C7；按下表 ID 实数）  
**资产说明：** 静态样例写路径；其余 TC + `GEN:*`（M1 落地）。**定义 ≠ 已执行通过。**

| ID | TC | 场景 | 期望 | Fixture / 资产 |
| --- | --- | --- | --- | --- |
| B1 | TC-BL-B1 | 页不在 linking_sites | not_in_sample；NEED 不 hit | `gsc_linking_sites.sample.csv` |
| B2 | TC-BL-B2 | GSC observed_zero | invariant 拒绝 | GEN:obs_zero |
| B3 | TC-BL-B3 | 两 scope 交替导入 | 头互不覆盖 | GEN:dual_scope |
| B4 | TC-BL-B4 | failed generation | 不为当前头 | GEN:job_failed |
| B5 | TC-BL-B5 | 同 fingerprint 普通重导 | 返回原 published | 同文件两 POST |
| B6 | TC-BL-B6 | force_reimport | 新 gen；旧保留 | force=true |
| B7 | TC-BL-B7 | incremental 有来源日 | 按 τ_edge fresh/stale | GEN:incremental |
| B8 | TC-BL-B8 | stale 边 NEED | 不计；blocked | GEN:freshness_stale |
| B9 | TC-BL-B9 | 证据物化后 UPSERT | 旧报告不变 | diagnosis snapshot |
| B10 | TC-BL-B10 | 仅 top_linked | NEED blocked | `gsc_top_linked_pages.sample.csv` |
| B11 | TC-BL-B11 | linking_sites 真域 | `/` → domains=3 | `gsc_linking_sites.sample.csv` |
| B12 | TC-BL-B12 | 哨兵域不计 | 忽略 aggregate | GEN:sentinel |
| B13 | TC-BL-B13 | 同 gen 号不同 scope | 不冲突 | GEN:dual_scope |
| B14 | TC-BL-B14 | GAP 无本站 linking | blocked | `competitor_links.sample.csv` |
| B15 | TC-BL-B15 | GAP C∖S | opportunity | competitor + linking |
| B16 | TC-BL-B16 | rolled_back 不为头 | 跳过 | GEN:rolled_back |
| B17 | TC-BL-B17 | freshness unknown | R4 blocked | GEN:snap_null |
| B18 | TC-BL-B18 | publish 事务头切换 | 无双头/空头 | GEN:publish_tx |
| B19 | TC-BL-B19 | 旧导出今日 incremental | **unknown**；不得变 fresh | GEN:incremental_old_export_imported_today |
| G1 | TC-GEO-G1 | allow_partial close | completion=partial；**pending 保留** | API |
| G2 | TC-GEO-G2 | pending 无 answer | 计 E 不计 A | slots |
| G3 | TC-GEO-G3 | 空 cited_urls | unresolved | `geo/sample_run_answers.json` |
| G4 | TC-GEO-G4 | Visibility Nc | C/Nc | GEN:geo_metrics |
| G5 | TC-GEO-G5 | 分指标 grade | official/obs | GEN:geo_metrics |
| G6 | TC-GEO-G6 | write-once 改正文 | 409 | API |
| G7 | TC-GEO-G7 | partial≠confirmed_none | 422 | GEN:cite_partial |
| G8 | TC-GEO-G8 | manual 缺 note | 422 | API |
| G9 | TC-GEO-G9 | manual 缺 verified_by | 422 | API |
| G10 | TC-GEO-G10 | pending→captured | slot_events | slots |
| G11 | TC-GEO-G11 | 显式 →skipped | 有审计；非 close 批量 | slots |
| G12 | TC-GEO-G12 | skipped→pending | 422 | 状态机 |
| G13 | TC-GEO-G13 | close 建 parse job | run=closed；job=queued 同事务 | API+Queue |
| G14 | TC-GEO-G14 | 缺 Idempotency-Key | 422 | API |
| G15 | TC-GEO-G15 | citation 二次确认 | events≥2 | citation_events |
| G16 | TC-GEO-G16 | parse 领取不改 run | run 仍 closed；job→running | Queue |
| G17 | TC-GEO-G17 | 同 key 不同 fingerprint | 409 conflict | API |
| G18 | TC-GEO-G18 | parse succeeded 过期租约 | **不可**再领取 | Queue WHERE status |
| G19 | TC-GEO-G19 | 并发同 key 同 fingerprint | **一个** Run + 一套 slots | UK 仲裁 |
| G20 | TC-GEO-G20 | 并发同 key 不同 fingerprint | 一胜一 409；无双 slots | UK + 再读 |
| A1 | TC-AG-A1 | UK 前插 GEO | 禁止 | 迁移门禁 |
| A2 | TC-AG-A2 | UK 后并发双 GEO | 第二条失败 | 双 worker |
| A3 | TC-AG-A3 | SEO 回填 source_kind | seo_finding | 迁移 |
| A4 | TC-AG-A4 | 跨站 finding | FK 失败 | 双 site |
| A5 | TC-AG-A5 | GEO 开关关闭 | 403 | API |
| A6 | TC-AG-A6 | 新 task_type 旧 CHECK | 迁移后 | Alembic |
| C1 | TC-CM-C1 | CSV >20MB | 422 | 大文件 |
| C2 | TC-CM-C2 | 坏编码 | 422 | latin1 |
| C3 | TC-CM-C3 | linking 缺 from_domain | 422 | 坏 CSV |
| C4 | TC-CM-C4 | top_linked 声称 R4 | 422 | API |
| C5 | TC-CM-C5 | scope_hash | golden | `scope_hash_golden.json` |
| C6 | TC-CM-C6 | domain_norm 基础 | golden | `domain_norm_golden.json` |
| C7 | TC-CM-C7 | PSL .co.uk/.com.au/github.io/IP | golden 含 reject | `domain_norm_golden.json` |

**实数：** B19 + G20 + A6 + C7 = **52**。
