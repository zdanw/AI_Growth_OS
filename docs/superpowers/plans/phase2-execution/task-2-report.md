# Task 2 Report: 诊断证据装配层（Evidence Builder）

**Status:** DONE_WITH_CONCERNS  
**Branch:** `SEO_Growth`  
**Commits:** none（按用户政策未 commit）  
**Base:** 7817875（与 LEDGER 一致）  
**Date:** 2026-12-09  
**Review round 1:** REQUEST_CHANGES → fixes applied（见下文）

## Deliverables

| Path | Role |
| --- | --- |
| `apps/api/app/services/evidence_builder.py` | `build_evidence_snapshot(db, …)` → 不可变 `evidence_snapshot_json` |
| `apps/api/tests/test_evidence_builder.py` | TDD 覆盖（11 cases） |

未创建二期 migration / ORM（留给 T3）。未启动规则引擎 / LLM。

## API（实现口径）

```python
build_evidence_snapshot(
    db,
    *,
    site_id,
    data_through_date,          # 窗口右端（站点日历日）
    diagnosed_at,
    ruleset_version,            # 参数钉住（T3 表尚未落地）
    diagnosis_rule_config_version,
    channel="organic",
    window_days=28,
) -> dict
```

失败：`EvidenceBuildError(reason="snapshot_too_large")`（超过 `SNAPSHOT_MAX_BYTES=2MB`，不截断）。

## 行为覆盖（对照 brief）

| 要求 | 实现 |
| --- | --- |
| 缺 GSC 日透传 | `coverage.gsc_page.missing_dates`；不 invent complete/0 |
| unknown / partial 透传 | LPV partial/unknown 排除出 rankable 行并计数；coverage `status` 原样写入 |
| 缺行 ≠ 0 | GSC 候选页 `missing_row_dates`；不写 `impressions=0` |
| 同输入同指纹 | `input_fingerprint` = SHA-256(canonical `input_manifest`) |
| 来源/版本变更指纹变 | 覆盖 ruleset / rule_config / GSC impressions 变更 |
| LPV head stale | **仅** `availability.lpv.available=False, reason=lpv_stale` |
| 版本钉住清单 | 全部 checklist 键写入快照顶层 |
| 禁止读 `url_relations` | 入度只来自 `url_relation_versions.graph_json`（测试用 runtime 异边证明） |
| §10 裁剪 + 2MB | GSC/crawl 仅候选/money_pages；超限失败 |

## TDD Evidence

### RED

**Command:**

```text
$env:TEST_DATABASE_URL='postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test'
cd c:\SEO\apps\api
python -m pytest tests/test_evidence_builder.py -q --tb=line
```

**Output (excerpt):**

```text
FFFFFFFFFFF                                                              [100%]
E   ModuleNotFoundError: No module named 'app.services.evidence_builder'
...
FAILED tests/test_evidence_builder.py::test_version_pin_checklist_complete
...
11 failed, 1 warning in 4.28s
```

完整日志：`docs/superpowers/plans/phase2-execution/task-2-red.txt`

### GREEN

**Command:**（同上 `TEST_DATABASE_URL`）

```text
python -m pytest tests/test_evidence_builder.py -q --tb=line
```

**Output:**

```text
...........                                                              [100%]
11 passed, 1 warning in 5.09s
```

完整日志：`docs/superpowers/plans/phase2-execution/task-2-green.txt`

## Self-review

- 无读 `UrlRelation` / 运行时图。
- 无二期表 / migration。
- crawl 快照字段使用 `error`/`fetched_at`（禁止 `fail_reason`/`attempted_at`）。
- 计划文件 T2 两勾已勾选。

## Concerns

1. **`word_count` / `h2_count`（诚实不可用）：** 一期无列 → 键仍为 `null`；现显式 `availability.content_metrics.reason=crawl_content_not_persisted_phase1` + `limitations` 声明 R3-CONTENT 无法仅靠冻结复算。需一期补持久化或改规格后才能关。
2. **测试库：** 本机默认 `website_intelligence_test@5432` 不可达。Round 1 仍用 `seo-test-pg@5433` + `TEST_DATABASE_URL`。
3. **`diagnosis_rule_config_version` / `ruleset_version`：** 仍为调用方参数钉住（T3 前无表）。
4. **R3-LINK：** 入度仅计 `relation_type=link`；一期常见仅有 canonical/redirect → inbound 常为空并写入 limitations（非假装真实内链）。

## Plan checkboxes

`docs/superpowers/plans/2026-12-04-phase2-ai-growth-engine.md` Task 2 两项已 `[x]`。

---

## Round 1 fix report（review REQUEST_CHANGES）

**Review:** `task-2-review.md`  
**Date:** 2026-12-09

### What changed

| # | Item | Change |
| --- | --- | --- |
| 1 | GSC baseline 84d | `gsc.baseline` + `coverage.baseline` + `availability.baseline`；窗口结束于 `data_through - primary_days`；钉入 `content_fingerprints` / fingerprint |
| 2 | Prev LPV | `lpv.prev_page_value_snapshot_id` + `prev_rows`（排除 partial）；manifest + fingerprint |
| 3 | Brand + money types | `brand.brand_name` / `brand_terms`；`money_pages[{url_identity_id,category,raw_url}]`；变更改指纹 |
| 4 | GSC availability | 分 dataset（page/query/query_page）；overall 需全部 primary complete；baseline 同结构 |
| 5 | Trim `input_manifest` | 去掉 `content` 整块；仅 versions/generations/hashes/window + `content_fingerprints` |
| 6 | Inbound types | 仅 `relation_type=link`；canonical/redirect 不计；代码注释对齐 R3-LINK / phase-1 |
| 7 | Content metrics | `null` + `availability.content_metrics` + `limitations`；测试断言诚实不可用 |
| 8 | Crawl match | `normalize_url` 对齐 money_pages（CrawlUrl 无 identity 列）；`match_mode=normalized_url` + limitation |

### Commands

```text
$env:TEST_DATABASE_URL='postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test'
cd c:\SEO\apps\api
python -m pytest tests/test_evidence_builder.py -q --tb=line
```

### Output（GREEN after fixes）

```text
..................                                                       [100%]
18 passed, 1 warning in 7.50s
```

日志：`docs/superpowers/plans/phase2-execution/task-2-green-r1.txt`

**Commits:** none  
**T3:** not started
