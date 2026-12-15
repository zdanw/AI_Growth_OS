# M1 Backlinks — 子计划（骨架）

> **状态：** 骨架。细步 TDD 步骤在 **M0 冻结后** 由执行 Agent 补全。  
> **权威验收：** 总计划 `../2026-12-15-phase3-authority-geo.md` § M1。  
> **设计：** `../../specs/2026-12-15-phase3-authority-geo-design.md` §4–6、§8。

## 范围

- `gsc_export` + `competitor_csv` 导入  
- `R4-LINK-NEED-001` / `R4-LINK-GAP-001`  
- 移除运行时 `not_implemented` 占位  
- Diagnosis 层 6 + Data Sources 导入 UI  

## 不做

- `gsc_api` 实现、GEO、outreach、付费外链库  

## Tasks（对齐总计划 T1–T9）

| ID | 名称 | 状态 |
| --- | --- | --- |
| T1 | ORM + 迁移 | 待 M0 |
| T2 | CSV 解析 + import job | 待 M0 |
| T3 | Edges / coverage API | 待 M0 |
| T4 | Evidence 外链块 | 待 M0 |
| T5 | R4-LINK-NEED-001 | 待 M0 |
| T6 | R4-LINK-GAP-001 | 待 M0 |
| T7 | 下线 R4-LINK-EXT 占位 | 待 M0 |
| T8 | UI 层 6 + 导入 | 待 M0 |
| T9 | M1 验收 | 待 M0 |

## 依赖文件（实现时）

见总计划「文件结构（增量）」。
