# 中英双语（i18n）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 Website Intelligence 工作台交付中/英双语切换：账号存 `locale`，前端用 `react-i18next`，API 错误按 `code` 在前端翻译。

**Architecture:** Alembic 为 `users` 增加 `locale`；`GET/PATCH /auth/me` 读写偏好。前端初始化 i18next（默认 `zh-CN`），未登录用 `localStorage`，登录后以账号覆盖；已登录切换乐观更新后 PATCH，失败回滚。

**Tech Stack:** FastAPI、SQLAlchemy 2、Alembic、pytest；React 18、Vite、TypeScript、i18next、react-i18next、Vitest。

**Spec:** `docs/superpowers/specs/2026-12-01-i18n-bilingual-design.md`


## 实现进度（2026-12-02 回填）

**状态：完成。** 后端 714436b（users.locale + /auth/me）；前端 677b390（react-i18next + 账号语言同步）。

## Global Constraints

- 支持语言仅 `zh-CN` | `en`；新产品/新用户默认 `zh-CN`
- API `error.message` 保持英文；UI 只按 `error.code` 翻译
- localStorage 键：`wi.locale`
- 不翻译业务数据（站点名、URL 等）
- 非法 PATCH locale → `422` + `validation_error`

---

## File Structure

| Path | Responsibility |
| --- | --- |
| `apps/api/alembic/versions/20261201_0005_user_locale.py` | 添加 `users.locale` |
| `apps/api/app/models/core.py` | `User.locale` 字段 |
| `apps/api/app/api/routes_auth.py` | `MeResponse` + `PATCH /me` |
| `apps/api/tests/test_auth.py` | locale API 测试 |
| `apps/web/src/i18n/index.ts` | i18next 初始化 |
| `apps/web/src/locales/{zh-CN,en}/{common,errors}.json` | 文案资源 |
| `apps/web/src/lib/localeStorage.ts` | 读写 `wi.locale` |
| `apps/web/src/lib/apiErrorMessage.ts` | code → 文案 |
| `apps/web/src/components/LanguageSwitcher.tsx` | 语言切换控件 |
| `apps/web/src/auth/AuthContext.tsx` | 同步 locale / `setLocale` |
| `apps/web/src/main.tsx`、`Layout.tsx`、各 pages、`RankingTable.tsx` | 接入 `t()` |
| `apps/web/src/**/*.test.tsx` | 前端 locale / 错误映射测 |

---

### Task 1: Backend `users.locale` + `GET/PATCH /auth/me`

**Files:**
- Create: `apps/api/alembic/versions/20261201_0005_user_locale.py`
- Modify: `apps/api/app/models/core.py`
- Modify: `apps/api/app/api/routes_auth.py`
- Test: `apps/api/tests/test_auth.py`

**Interfaces:**
- Produces: `User.locale: str`；`MeResponse(email: str, locale: str)`；`PATCH /api/v1/auth/me` body `{ locale: str }` → `MeResponse`
- Allowed locales: frozenset `{"zh-CN", "en"}`

- [x] **Step 1: Write failing tests in `test_auth.py`**

```python
@requires_postgres
def test_me_returns_default_locale_zh_cn(auth_client):
    login = auth_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    token = login.json()["access_token"]
    response = auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == ADMIN_EMAIL
    assert body["locale"] == "zh-CN"


@requires_postgres
def test_patch_me_locale_updates(auth_client):
    login = auth_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    patched = auth_client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"locale": "en"},
    )
    assert patched.status_code == 200
    assert patched.json()["locale"] == "en"
    me = auth_client.get("/api/v1/auth/me", headers=headers)
    assert me.json()["locale"] == "en"


@requires_postgres
def test_patch_me_locale_rejects_invalid(auth_client):
    login = auth_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    token = login.json()["access_token"]
    response = auth_client.patch(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
        json={"locale": "fr"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


@requires_postgres
def test_patch_me_requires_auth(auth_client):
    response = auth_client.patch("/api/v1/auth/me", json={"locale": "en"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
```

Also update `test_protected_route_with_valid_token` to assert `"locale" in body`.

- [x] **Step 2: Run tests — expect fail**

Run: `conda activate Ai_growth_os; cd apps/api; pytest tests/test_auth.py -v -k locale`

Expected: FAIL（无 `locale` 字段 / 无 PATCH）

- [x] **Step 3: Migration + model**

Migration `20261201_0005` revises `20261130_0004`:

```python
def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("locale", sa.Text(), nullable=False, server_default="zh-CN"),
    )


def downgrade() -> None:
    op.drop_column("users", "locale")
```

`User` model add:

```python
locale: Mapped[str] = mapped_column(
    Text, nullable=False, server_default=text("'zh-CN'")
)
```

- [x] **Step 4: Routes**

In `routes_auth.py`:

```python
ALLOWED_LOCALES = frozenset({"zh-CN", "en"})

class MeResponse(BaseModel):
    email: str
    locale: str

class MeUpdateRequest(BaseModel):
    locale: str

@router.get("/me", response_model=MeResponse)
def me(current_user: User = Depends(get_current_user)) -> MeResponse:
    return MeResponse(email=current_user.email, locale=current_user.locale)

@router.patch("/me", response_model=MeResponse)
def patch_me(
    body: MeUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MeResponse:
    if body.locale not in ALLOWED_LOCALES:
        raise api_error(
            "validation_error",
            f"locale must be one of: {', '.join(sorted(ALLOWED_LOCALES))}",
            422,
        )
    current_user.locale = body.locale
    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    return MeResponse(email=current_user.email, locale=current_user.locale)
```

- [x] **Step 5: Run tests — expect pass**

Run: `pytest tests/test_auth.py -v`

Expected: PASS（含 postgres 时）

- [x] **Step 6: Commit**

```bash
git add apps/api/alembic/versions/20261201_0005_user_locale.py apps/api/app/models/core.py apps/api/app/api/routes_auth.py apps/api/tests/test_auth.py
git commit -m "feat(api): persist user locale on /auth/me"
```

---

### Task 2: Frontend i18n bootstrap + locale storage + LanguageSwitcher

**Files:**
- Create: `apps/web/src/i18n/index.ts`
- Create: `apps/web/src/locales/zh-CN/common.json`, `errors.json`
- Create: `apps/web/src/locales/en/common.json`, `errors.json`
- Create: `apps/web/src/lib/localeStorage.ts`
- Create: `apps/web/src/lib/apiErrorMessage.ts`
- Create: `apps/web/src/components/LanguageSwitcher.tsx`
- Modify: `apps/web/src/main.tsx`
- Modify: `apps/web/package.json`（安装依赖）
- Test: `apps/web/src/lib/localeStorage.test.ts`, `apps/web/src/lib/apiErrorMessage.test.ts`

**Interfaces:**
- Produces: `getStoredLocale(): "zh-CN" | "en"`；`setStoredLocale(locale)`；`applyDocumentLang(locale)`；`apiErrorMessage(err, t): string`；`LanguageSwitcher` props `{ onLocaleChange?: (locale) => Promise<void> | void }`
- Consumes: i18next resources `common` / `errors`

- [x] **Step 1: Install deps**

```bash
cd apps/web
npm install i18next react-i18next
```

- [x] **Step 2: Write failing unit tests**

`localeStorage.test.ts`: get/set roundtrip；非法值回退 `zh-CN`。

`apiErrorMessage.test.ts`: `ApiError` with `invalid_credentials` → 中文 key 文案；未知 code → 英文 message；无 message → `unknown`。

- [x] **Step 3: Implement localeStorage + apiErrorMessage + i18n + JSON + LanguageSwitcher**

`localeStorage.ts`:

```typescript
export type AppLocale = "zh-CN" | "en";
export const LOCALE_STORAGE_KEY = "wi.locale";
export const DEFAULT_LOCALE: AppLocale = "zh-CN";

export function isAppLocale(value: string): value is AppLocale {
  return value === "zh-CN" || value === "en";
}

export function getStoredLocale(): AppLocale {
  const raw = localStorage.getItem(LOCALE_STORAGE_KEY);
  return raw && isAppLocale(raw) ? raw : DEFAULT_LOCALE;
}

export function setStoredLocale(locale: AppLocale): void {
  localStorage.setItem(LOCALE_STORAGE_KEY, locale);
}

export function applyDocumentLang(locale: AppLocale): void {
  document.documentElement.lang = locale;
}
```

`i18n/index.ts`: init with resources from JSON imports；`lng: getStoredLocale()`；`fallbackLng: "en"`；`ns: ["common", "errors"]`；on `languageChanged` → `setStoredLocale` + `applyDocumentLang`（仅当 isAppLocale）。

`LanguageSwitcher`：两个按钮/select；调用 `i18n.changeLanguage`；若传入 `onLocaleChange` 则交给父组件（Auth 层）做 PATCH。

`errors` JSON 至少含：`unauthorized`、`invalid_credentials`、`not_found`、`conflict`、`validation_error`、`head_stale`、`site_busy`、`oauth_state_invalid`、`not_implemented`、`network`、`unknown`。

`common` JSON 至少含：nav 各页、login、logout、loading、noSite、品牌旁站点标签、语言切换 aria。

- [x] **Step 4: Wire `main.tsx`**

```typescript
import "./i18n";
```

- [x] **Step 5: Run vitest for new tests**

Run: `cd apps/web; npm test -- src/lib/localeStorage.test.ts src/lib/apiErrorMessage.test.ts`

Expected: PASS

- [x] **Step 6: Commit**

```bash
git add apps/web/package.json apps/web/package-lock.json apps/web/src/i18n apps/web/src/locales apps/web/src/lib/localeStorage.ts apps/web/src/lib/localeStorage.test.ts apps/web/src/lib/apiErrorMessage.ts apps/web/src/lib/apiErrorMessage.test.ts apps/web/src/components/LanguageSwitcher.tsx apps/web/src/main.tsx
git commit -m "feat(web): bootstrap i18next and locale helpers"
```

---

### Task 3: Auth sync + replace UI strings + error display

**Files:**
- Modify: `apps/web/src/auth/AuthContext.tsx` (+ tests)
- Modify: `apps/web/src/components/Layout.tsx`
- Modify: `apps/web/src/pages/*.tsx`（Login、Dashboard、Pages、DataSources、BusinessProfile、SyncJobs、Sites）
- Modify: `apps/web/src/components/RankingTable.tsx`
- Test: `apps/web/src/auth/AuthContext.test.tsx`（扩展 locale 行为）

**Interfaces:**
- Consumes: Task 1 `MeResponse.locale`、Task 2 helpers / LanguageSwitcher
- Produces: `AuthContextValue.setLocale(locale: AppLocale): Promise<void>`

- [x] **Step 1: Extend AuthContext**

`Me` type `{ email: string; locale: string }`。

`applyAccountLocale(locale: string)`：若 `isAppLocale` 则 `i18n.changeLanguage` + `setStoredLocale` + `applyDocumentLang`。

`login` / `refreshMe`：读取 `me.locale` 后 `applyAccountLocale`。

`setLocale(locale)`：
1. 记住 `prev = i18n.language`
2. 乐观 `changeLanguage` + storage + document lang
3. 若无 token：结束
4. `PATCH /api/v1/auth/me`；失败则回滚到 `prev` 并 throw / 返回错误供 UI 提示

- [x] **Step 2: Place LanguageSwitcher**

- `LoginPage`：调用 `setLocale` 或未登录时直接 `changeLanguage`（与 Auth 的 `setLocale` 无 token 分支一致更佳）
- `Layout`：侧栏底部，已登录走 `setLocale`

- [x] **Step 3: Replace hardcoded English**

所有用户可见壳文案改 `useTranslation("common")`；错误展示改 `apiErrorMessage(err, t)`（`t` 来自 `useTranslation("errors")` 或 `t("key", { ns: "errors" })`）。

`RankingTable`：`title` / `emptyLabel` 可由父组件传入已翻译字符串（保持组件纯展示）。

- [x] **Step 4: Frontend tests**

- Auth：mock `/me` 返回 `locale: "en"` → 调用后 language 为 `en`
- `setLocale` PATCH 失败回滚（mock fetch reject）

- [x] **Step 5: Run frontend tests**

Run: `cd apps/web; npm test`

Expected: PASS

- [x] **Step 6: Commit**

```bash
git add apps/web/src
git commit -m "feat(web): bilingual UI with account locale sync"
```

---

### Task 4: End-to-end verification

**Files:**
- Possibly touch: missing translation keys discovered during smoke

- [x] **Step 1: Apply migration locally**

Run: `cd apps/api; alembic upgrade head`（或项目既有 migrate 脚本）

Expected: `users.locale` 存在

- [x] **Step 2: API smoke**

Run: `pytest tests/test_auth.py -v`

Expected: PASS

- [x] **Step 3: Manual checklist**

1. 登录页切中/英，刷新保持  
2. 登录后为账号语言  
3. 侧栏切换后刷新仍保持  
4. 错误密码显示当前语言文案  
5. 导航/按钮无裸英文壳文案（业务数据除外）

- [x] **Step 4: Final commit if fixes**

```bash
git commit -m "fix: i18n smoke follow-ups"
```

---

## Spec coverage (self-review)

| Spec requirement | Task |
| --- | --- |
| `users.locale` + default zh-CN | T1 |
| GET/PATCH `/auth/me` | T1 |
| react-i18next + namespaces | T2 |
| localStorage `wi.locale` + login switcher | T2–T3 |
| Account override on login/refresh | T3 |
| Optimistic PATCH + rollback | T3 |
| Error code mapping | T2–T3 |
| `document.documentElement.lang` | T2–T3 |
| Tests API + frontend | T1–T4 |
