# AI Growth OS — Authority & GEO Engine（第三期）设计规格

**日期：** 2026-12-16  
**状态：** **草案 v0.4.1+r7 — M0 预审；NOT FROZEN；禁止业务代码**  
**评审：** r1–r6 · **r7** `reviews/2026-12-16-phase3-m0-r7-review.md`

| ID | 修正 |
| --- | --- |
| D17–D33 | 同 r6 |
| D34 | Job 表统一 `max_attempts`；失败机：&lt;max → queued 退避；≥max → failed 终态 |
| D35 | Run 幂等并发：UK 仲裁 + 再读指纹 |
| D36 | Incremental 时间证明优先级；坏/未来日期处理 |

**ruleset：** 现行 `phase3-r6-geo-v1`（历史 `phase3-r5-geo-v1` 不改写）。  
**PSL：** `include_private=true` + `psl_content_sha256` 钉扎。  
**OQ / Formal：** 签字栏空；**NOT FROZEN**。
