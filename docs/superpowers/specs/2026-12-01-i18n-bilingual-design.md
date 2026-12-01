# Website Intelligence — 中英双语（i18n）设计规格

**日期：** 2026-12-01  
**状态：** 待用户审阅  
**范围：** 前端完整双语 + 账号语言偏好；API 错误消息保持英文，展示层按错误码翻译  
**决策摘要：** 采用 `react-i18next`；偏好存 `users.locale`；未登录用 localStorage，登录后以账号为准并可回写。

## 1. 背景与目标

当前前端与 API 用户可见文案均为英文，无国际化框架。产品需要中/英可切换，默认中文，且语言偏好跟随账号跨设备一致。

### 1.1 成功标准

1. 未登录可在登录页切换中/英，刷新后仍保持（localStorage）。
2. 登录后 UI 采用账号 `locale`；侧栏切换后，刷新或再次 `/auth/me` 仍为所选语言。
3. 登录失败等场景显示当前语言的错误文案（基于 `error.code`，非裸英文 API `message`）。
4. 导航、按钮、空状态、加载中等壳层用户可见文案均有中英资源。
5. 相关 API 与前端单测通过。

### 1.2 明确不做

- 后端按 `Accept-Language` 或用户偏好返回本地化 `message`
- 业务数据字段翻译（站点名、URL、GA 维度值等）
- 第三语言或浏览器语言自动覆盖账号偏好

## 2. 架构

```
登录页 / Layout LanguageSwitcher
        ↓
i18next (zh-CN | en) + localStorage(wi.locale)
        ↓ 已登录时
PATCH /api/v1/auth/me { locale } → users.locale
        ↑
GET /api/v1/auth/me → { email, locale } → changeLanguage
```

- **前端：** `i18next` + `react-i18next`；资源目录 `apps/web/src/locales/{zh-CN,en}/`
- **后端：** `users.locale`；`GET/PATCH /auth/me` 读写偏好
- **错误展示：** API 继续英文 `message` + 稳定 `code`；前端 `errors` namespace 映射

## 3. 语言与默认值

| 项 | 约定 |
| --- | --- |
| 支持语言 | `zh-CN`、`en` |
| 新产品默认 / 新用户默认 | `zh-CN` |
| 非法 locale（PATCH） | `422` + `validation_error` |
| `document.documentElement.lang` | 随当前语言更新 |

### 3.1 同步规则

1. **未登录：** 读/写 `localStorage` 键 `wi.locale`；登录页提供切换。
2. **登录成功或 `refreshMe`：** 以账号 `locale` 覆盖前端，调用 `i18n.changeLanguage`，并写回 `localStorage`。
3. **已登录切换：** 乐观更新 UI + localStorage → `PATCH /auth/me`；失败则回滚语言并提示用户。

## 4. 后端设计

### 4.1 数据模型

`users` 表新增：

| 列 | 类型 | 约束 |
| --- | --- | --- |
| `locale` | `Text` | `NOT NULL`，server default `zh-CN` |

应用层校验仅允许 `zh-CN` | `en`。既有用户由迁移 default 回填为 `zh-CN`。

### 4.2 API

**`GET /api/v1/auth/me`**

```json
{ "email": "admin@localhost", "locale": "zh-CN" }
```

**`PATCH /api/v1/auth/me`**

请求：

```json
{ "locale": "en" }
```

响应：与 `GET /me` 相同的 `MeResponse`。

- 未认证：现有 `401 unauthorized`
- 非法值：`422 validation_error`（英文 message 不变）

### 4.3 错误契约（不变）

继续使用 `api_error(code, message, status)`；`message` 保持英文。前端只依赖 `code` 做展示翻译。

## 5. 前端设计

### 5.1 依赖与初始化

- 新增依赖：`i18next`、`react-i18next`
- 入口 `import "./i18n"`（或等价初始化），默认 `lng` 来自 `localStorage` 否则 `zh-CN`，`fallbackLng: "en"`
- Namespace：至少 `common`、`errors`

### 5.2 模块

| 模块 | 职责 |
| --- | --- |
| `src/i18n/index.ts` | i18next 初始化与资源注册 |
| `src/locales/zh-CN/*.json`、`en/*.json` | 文案 |
| `src/lib/localeStorage.ts` | 读写 `wi.locale` |
| `src/lib/apiErrorMessage.ts` | `ApiError.code` → `t("errors:…")`，缺 key 回退英文 message / `errors:unknown` |
| `src/components/LanguageSwitcher.tsx` | 中/英切换；登录页与侧栏各一处 |

### 5.3 改动面

- `AuthContext`：`MeResponse` 含 `locale`；`login` / `refreshMe` 后同步语言；暴露或配合 `setLocale` 调用 PATCH
- 所有页面、`Layout`、`RankingTable` 等硬编码英文改为 `useTranslation()`
- 展示 `ApiError` / 网络错误处统一走 `apiErrorMessage`

### 5.4 错误码映射范围

`errors` namespace 至少覆盖现有稳定码，例如：

`unauthorized`、`invalid_credentials`、`not_found`、`conflict`、`validation_error`、`head_stale`、`site_busy`、`oauth_state_invalid`、`not_implemented`、`network`、`unknown`

无对应 key：回退 API 英文 `message`，再不行用 `errors:unknown`。

## 6. 测试

**API**

- 新用户 / 迁移后默认 `locale=zh-CN`
- `GET /me` 返回 `locale`
- `PATCH` 合法值更新成功；非法值 `422`
- 未登录 PATCH → `401`

**前端**

- 切换语言后导航等 `common` 文案变化
- `invalid_credentials` 等 code 映射为当前语言
- 未登录时 localStorage 持久化
- 已登录切换失败时语言回滚（可用 mock）

## 7. 实施顺序（指引）

1. 后端迁移 + `MeResponse` / `PATCH /auth/me` + 测试  
2. 前端安装 i18next、初始化、localeStorage、LanguageSwitcher  
3. 抽出 `common` / `errors` 资源并替换页面硬编码  
4. Auth 同步与乐观 PATCH  
5. 错误展示统一 + 回归测试  

## 8. 风险与缓解

| 风险 | 缓解 |
| --- | --- |
| 文案遗漏仍显示英文 | 验收清单扫壳层页面；缺 key 时 fallback 可见 |
| PATCH 失败导致账号与 UI 不一致 | 失败回滚 UI；下次 `/me` 再对齐 |
| 错误码新增未译 | `apiErrorMessage` 回退英文 message，不阻断流程 |
