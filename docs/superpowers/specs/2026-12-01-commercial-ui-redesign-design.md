# Website Intelligence — 商用数据台 UI 改版设计规格

**日期：** 2026-12-01  
**状态：** 待用户审阅  
**范围：** 视觉系统 + 壳层布局升级（对齐 Ahrefs / Semrush 类数据产品）；不引入组件库  
**决策摘要：** 方案 1；蓝系主色；保留现有路由与 i18n；升级 Layout / Login / Dashboard 指标卡 / 表格密度。

## 1. 背景与目标

当前 UI 为暖色纸感壳页面，信息密度低，侧栏与表格质感偏演示稿，不像可售卖的 SEO/站点情报台。本改版目标：在**不换技术栈、不接 Ant Design 等组件库**的前提下，把工作台观感拉到市面常见数据产品水准。

### 1.1 成功标准

1. 打开登录页与登录后壳层，第一眼为「浅色数据产品 + 蓝强调」，而非暖奶油纸感。
2. 侧栏深色、顶栏承载站点上下文 / 语言 / 用户；主内容区留白克制、表格可读。
3. Dashboard 摘要为指标卡网格；表格具备粘性表头与行悬停。
4. 中英切换、现有页面功能与 API 调用行为不变。
5. 桌面与 ≤860px 窄屏可用（侧栏可收为顶/底导航或折叠，不出现不可用横向溢出）。

### 1.2 明确不做

- 不引入 React 组件库 / CSS 框架（无 Ant Design、MUI、Tailwind 强制迁移）
- 不改业务逻辑、缓存键、API 契约、i18n key 语义（可增少量 UI 专用文案 key）
- 不做暗黑主题开关、图表库、拖拽看板
- 不重做信息架构（五页 + Sites + Login 路由保持）

## 2. 视觉体系

### 2.1 色板（CSS 变量）

| Token | 值 | 用途 |
| --- | --- | --- |
| `--bg` | `#f4f6f9` | 主内容区浅灰底 |
| `--surface` | `#ffffff` | 卡片 / 面板 / 表格表面 |
| `--ink` | `#0f172a` | 主文字 |
| `--muted` | `#64748b` | 次要文字 |
| `--line` | `#e2e8f0` | 边框 / 分割线 |
| `--accent` | `#2563eb` | 主按钮、链接、选中强调（蓝） |
| `--accent-soft` | `rgba(37, 99, 235, 0.10)` | 选中底、轻高亮 |
| `--sidebar-bg` | `#0b1220` | 深色侧栏 |
| `--sidebar-ink` | `#e2e8f0` | 侧栏文字 |
| `--sidebar-muted` | `#94a3b8` | 侧栏次要 |
| `--ok` / `--warn` / `--danger` | 绿 / 琥珀 / 红（略提亮对比） | 状态徽章 |

禁止：暖奶油大底、紫渐变、多层重阴影、圆角胶囊堆砌。

### 2.2 字体

- 加载 Google Fonts：`Plus Jakarta Sans`（UI / 标题）、`IBM Plex Sans`（表格与表单，等宽数字感更好时可对数值列用 `tabular-nums`）
- 禁止默认系统栈作为主字体（Inter / Roboto / Arial / system-ui 不作为品牌字体）
- 字号阶梯：页面标题 ~22–24px；区块标题 ~15–16px；正文 14px；表格 13px；辅助 12px

### 2.3 圆角与阴影

- 控件圆角：`6px`；卡片：`8px`
- 阴影：仅卡片使用极轻一层 `0 1px 2px rgba(15, 23, 42, 0.06)`，禁止多层 glow

### 2.4 控件

- **主按钮**：实心 `--accent`，白字；hover 略加深
- **次按钮**：白底 + `--line` 边框 + `--ink` 字；hover 浅灰底
- **输入**：白底、清晰边框、focus 蓝环（`outline` / `box-shadow`）
- **状态徽章**：保留 known/partial/unknown/failed 语义色，改为小圆角矩形（非 oversized pill）

## 3. 壳层布局

### 3.1 信息架构（壳）

```
┌──────────┬─────────────────────────────────────────┐
│ Brand    │ Topbar: 当前站点 · 语言 · 用户 · 退出   │
│ Nav…     ├─────────────────────────────────────────┤
│          │ Page title + 短说明                      │
│          │ Content (cards / tables / forms)         │
│ (footer) │                                          │
└──────────┴─────────────────────────────────────────┘
```

- **侧栏（~232px）**：深色；品牌名；导航项（图标可选：用简单 SVG 或 Unicode 即可，不引 icon 库）；底部可放「版本/环境」类次要信息（可选，YAGNI 则可省略）
- **顶栏**：浅色表面；左侧显示当前站点名（无站点则提示去 Sites）；右侧 `LanguageSwitcher` + email + 退出
- **主区**：`--bg` 底；内容最大宽度不强制居中窄栏（数据台应吃满可用宽，左右 padding ~24px）

### 3.2 组件改动

| 文件 | 改动 |
| --- | --- |
| `Layout.tsx` | 拆出顶栏；站点上下文上移；语言/用户从侧栏底迁到顶栏 |
| `LanguageSwitcher.tsx` | 视觉改为分段控件（segmented），贴合顶栏密度 |
| `LoginPage.tsx` | 居中认证卡 + 轻背景；品牌与语言在卡顶 |
| `styles.css` / `index.html` | 变量、字体链接、壳层与表格样式 |
| 各 page | 主要吃新 class；Dashboard 摘要改为 `.metric-grid` |

### 3.3 响应式

- `≤860px`：侧栏改为顶部横滑导航或折叠按钮打开抽屉式侧栏（实现选：**顶部横滑 nav**，改动更小）
- 表格：横向滚动容器 `.table-scroll`，避免撑破布局

## 4. 关键页面

### 4.1 Login

- 全页浅灰底；居中白卡片（max-width ~400px）
- 标题为品牌名；副文案 muted；表单纵向；主按钮全宽
- 语言切换在卡片右上

### 4.2 Dashboard

- 标题行：`Dashboard` + 短 intro（可更收敛为一行）
- **指标卡网格**（3 列桌面 / 1 列移动）：可排名页数、已实现价值合计、Head 是否过期
- 主榜表格：粘性表头、行 hover、空状态居中 muted 文案

### 4.3 Pages / Sync Jobs / Sites / Data Sources / Business Profile

- 统一 page header（h1 + muted intro）
- 工具条（筛选 / 刷新 / 触发按钮）使用 `.toolbar` 行布局
- 表格统一走增强表格样式；表单面板使用 `.panel` 白卡片
- 不新增业务字段；JSON 编辑区保持等宽字体

### 4.4 RankingTable

- thead 粘性、`background: var(--surface)`
- 数值列可右对齐（Realized value）
- 空状态保持 props `emptyLabel`

## 5. i18n

- 现有 key 尽量复用
- 允许新增少量壳层 key（如顶栏 `layout.topbarSite`），中英同步加
- 不改错误码映射逻辑

## 6. 动效（克制）

至少 2 个有意动效（符合产品前端规范）：

1. 侧栏 nav 选中态背景色短过渡（~120ms）
2. 主按钮 / 行 hover 的颜色过渡（~120ms）

禁止弹跳、闪烁、大面积视差。

## 7. 测试与验收

- 现有 Vitest 全绿（Layout/Login 若测 DOM 文案，按新结构更新选择器）
- 手动：登录 → 壳层顶栏/侧栏 → Dashboard 三卡 → 表格滚动粘头 → 中英切换 → 窄屏横滑 nav
- `npm run build` 通过

## 8. 实施顺序

1. `index.html` 字体 + `styles.css` 设计令牌与基础控件  
2. `Layout` 壳层重构 + `LanguageSwitcher` 样式  
3. `LoginPage` 视觉  
4. Dashboard 指标卡 + `RankingTable` 表格增强  
5. 其余页面 toolbar/panel 对齐 + 回归测试  

## 9. 风险

| 风险 | 缓解 |
| --- | --- |
| 深色侧栏对比度不足 | 用 `--sidebar-ink` / muted 分层；选中态用 accent-soft 或左侧条 |
| 表格列过多溢出 | `.table-scroll` + 最小宽度 |
| 改 Layout 导致测试脆弱 | 测行为（logout/locale）而非像素 |
