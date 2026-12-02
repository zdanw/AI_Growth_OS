# 商用数据台 UI 改版 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 将 Website Intelligence 前端升级为 Ahrefs/Semrush 风格的浅色蓝强调数据工作台（深色侧栏 + 顶栏 + 指标卡 + 高密度表格）。

**Architecture:** 仅改 `apps/web` 样式与壳层组件；不引入组件库；保留路由、API、i18n 语义。

**Tech Stack:** React 18、Vite、CSS 变量、Google Fonts（Plus Jakarta Sans + IBM Plex Sans）。

**Spec:** `docs/superpowers/specs/2026-12-01-commercial-ui-redesign-design.md`


## 实现进度（2026-12-02 回填）

**状态：完成。** 6a0fede commercial data-console UI shell and metrics。

## Global Constraints

- 主色 `#2563eb`；背景 `#f4f6f9`；侧栏 `#0b1220`
- 禁止暖奶油大底、紫渐变、组件库、暗黑主题开关
- 不改业务逻辑 / 缓存键 / API
- 窄屏 ≤860px：顶部横滑 nav + 表格横向滚动

---

### Task 1: Design tokens + fonts + base CSS

**Files:** `apps/web/index.html`, `apps/web/src/styles.css`

- [x] 引入字体链接
- [x] 重写 CSS 变量与按钮/输入/panel/table/toolbar/metric-grid/shell/topbar
- [x] Commit: `style(web): commercial data-console design tokens`

### Task 2: Shell + Login + LanguageSwitcher

**Files:** `Layout.tsx`, `LanguageSwitcher.tsx`, `LoginPage.tsx`, locale JSON（如需）

- [x] Layout：深色侧栏 + 顶栏（站点/语言/用户/退出）
- [x] Login：居中认证卡
- [x] LanguageSwitcher：segmented 样式
- [x] Commit: `feat(web): commercial shell layout and login`

### Task 3: Dashboard metrics + RankingTable + page polish

**Files:** `DashboardPage.tsx`, `RankingTable.tsx`, 其他 pages（toolbar class）

- [x] Dashboard `.metric-grid`
- [x] RankingTable 粘头/hover/数值右对齐 + `.table-scroll`
- [x] 各页 page-header / toolbar 对齐
- [x] Commit: `feat(web): metric cards and dense tables`

### Task 4: Verify

- [x] `npm test` + `npm run build`
- [x] 修复测试选择器（若有）
