# Task 7 Report: R2 关键词内耗与 CTR

**Status:** DONE（实现已落盘；未 commit）  
**Commits:** none  
**Date:** 2026-12-09

## Deliverables

| Path | Role |
| --- | --- |
| `apps/api/app/services/rules_keywords.py` | R2-CANNIB-001 / R2-CTR-001 / R2-OPPORT-001 + `register_r2_rules` |
| `apps/api/tests/test_rules_keywords.py` | 命中/未命中、品牌过滤、阈值变更、DB config version 夹具 |

## Coverage vs brief

| 要求 | 证据 |
| --- | --- |
| 内耗 hit+miss | `test_r2_cannib_hit_multi_url_competition` / `test_r2_cannib_miss_single_url_or_below_threshold` |
| 低 CTR 自身基线 hit+miss（禁行业均值） | `test_r2_ctr_hit_below_own_baseline` / `test_r2_ctr_miss_*` / `test_r2_ctr_never_uses_industry_mean_field` |
| 品牌词剔除；缺失 → blocked | `test_r2_brand_filter_removes_brand_queries` / `test_r2_brand_terms_missing_blocked` |
| 机会位 11–20 hit+miss | `test_r2_opport_hit_rank_11_20` / `test_r2_opport_miss_outside_band_or_low_impressions` |
| 阈值改配置 → 结果变化；run 记录 config version | `test_r2_threshold_config_change_alters_outcomes` + `test_r2_threshold_change_recorded_on_run_config_version`（需 PG） |

## Tests (fresh)

```text
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test
python -m pytest tests/test_rules_keywords.py -q
→ 12 passed, 1 skipped

# skip 原因：本机 Docker/Postgres:5433 不可达；DB 夹具用 @requires_postgres
# 回归：tests/test_rules_tech.py + test_rules_keywords.py → 36 passed, 1 skipped
```

## Notes

- CTR 基线仅用 `gsc.baseline.query_page_aggregates` 自身 CTR；证据无 `industry_*`。
- 品牌并集：`brand.brand_name` ∪ `brand_terms_extra` ∪ 规则 `brand_terms`；CTR/OPPORT 缺失则 `blocked(brand_terms_missing)`。
- 未实现 R3 / 未引入 LLM。
