# M2 GEO — 子计划（骨架）

> **状态：** 骨架。细步 TDD 步骤在 **M1 PASS 后** 由执行 Agent 补全。  
> **权威验收：** 总计划 `../2026-12-15-phase3-authority-geo.md` § M2。  
> **设计：** `../../specs/2026-12-15-phase3-authority-geo-design.md` §4.4、§6.2、§7、§9。

## 范围

- 问题库版本化 + publish  
- 采集 run + 人工粘贴  
- 确定性解析 + 不可变 result snapshot  
- Mention / Citation / **Competitor Mention Rate** + ValidBenchmark / coverage  
- snapshot 钉住品牌/竞品/parser 版本；环比可比性  

- `VisibilityPage`  
- 按 OQ3 接通 findings / Gap  

## 不做

- 全自动外部 AI API 采集、AI Referral/Leads、outreach  

## Tasks（对齐总计划 T10–T17）

| ID | 名称 | 状态 |
| --- | --- | --- |
| T10 | ORM + 迁移 | 待 M1 |
| T11 | 问题库 API | 待 M1 |
| T12 | Run + 粘贴 API | 待 M1 |
| T13 | 解析 + snapshot | 待 M1 |
| T14 | Metrics API | 待 M1 |
| T15 | GEO 规则 / findings 管道 | 待 M1 |
| T16 | VisibilityPage | 待 M1 |
| T17 | M2 验收 | 待 M1 |

## 依赖文件（实现时）

见总计划「文件结构（增量）」。
