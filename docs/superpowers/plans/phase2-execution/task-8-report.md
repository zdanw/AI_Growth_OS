# Task 8 Report: R3 内容与内链

**Status:** DONE（实现已落盘；未 commit）  
**Commits:** none  
**Date:** 2026-12-09

## Deliverables

| Path | Role |
| --- | --- |
| `apps/api/app/services/rules_content.py` | R3-CONTENT-001 / R3-LINK-001 / R3-DROP-001 + R4-LINK-EXT 占位 + `register_r3_rules` |
| `apps/api/tests/test_rules_content.py` | 薄内容/低入度/掉榜 hit+miss、content_metrics 门禁、LPV partial 排除、层 6 占位 |

## Coverage vs brief

| 要求 | 证据 |
| --- | --- |
| 薄内容 hit+miss（字数+H2 联合，不单看字数） | `test_r3_content_hit_thin_with_low_h2_and_high_lpv` / `test_r3_content_miss_word_count_alone_or_healthy` |
| content_metrics 不可用 → blocked，非误报 | `test_r3_content_metrics_unavailable_blocked_not_false_hit` |
| 低入度 hit+miss（钉版本 `relations.inbound`） | `test_r3_link_hit_low_inbound_vs_group_median` / `test_r3_link_miss_above_threshold` |
| LPV partial 不参与 | `test_r3_link_lpv_partial_excluded_from_group` / `test_r3_drop_partial_prev_excluded` |
| rankable 掉榜 + coverage 缺口归因 | `test_r3_drop_hit_with_coverage_gap_attribution` / `test_r3_drop_miss_still_rankable` |
| 层 6 `not_implemented` 占位 | `test_r4_link_ext_not_implemented_placeholder`（`status=not_implemented`，固定文案） |
| `register_r3_rules` | `test_r3_rules_registered` |

## Tests (fresh)

```text
python -m pytest tests/test_rules_content.py -q
→ 11 passed
```

## Notes

- CONTENT `data_quality_gate=lpv,crawl,content_metrics`：T2 parked `available=false` 时引擎 blocked（`crawl_content_not_persisted_phase1`），不发 open。
- LINK 仅读快照 `relations.inbound`（钉版本）；同 `money_pages.category` 组中位数 × coefficient，组样本 ≥8。
- DROP 用 `lpv.prev_rows` vs `lpv.rows` 差集；缺 prev → `blocked(prev_lpv_missing)`；coverage `missing_dates` 写入证据。
- R4-LINK-EXT：层 6 占位 finding（`not_implemented`），文案对齐规格「外链诊断将在后续阶段提供（not_implemented）。」
- 未实现 Chat/LLM；未 commit。
