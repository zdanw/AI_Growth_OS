# Google Binding Resources（选择 GA4 / GSC）

## 问题

OAuth 只写入凭证与空 `site_google_bindings` 行；`ga4_property_id` / `gsc_site_url` 仍为空，同步无法进行。

## 方案

数据源页：下拉列出 Google 资源 → 保存写入当前 binding。

## API

| Method | Path | 说明 |
| --- | --- | --- |
| GET | `/api/v1/sites/{site_id}/google/resources` | 列出 GSC 站点 + GA4 properties（需已 OAuth） |
| PUT | `/api/v1/sites/{site_id}/google/binding` | body: `{ gsc_site_url?, ga4_property_id? }` |

### 写入规则

- 无有效 binding / 无 refresh token → 400
- **首次**写入 GA4（原为 null）：更新当前 binding，并 Admin API 拉取 timezone/currency
- **更换**已有 GA4 Property：新 binding 行（version+1）；若已有 SiteConfigVersion 则同步钉新 binding
- 仅改 `gsc_site_url`：更新当前有效 binding 行

## UI

数据源页在已绑定后显示两个下拉 +「保存绑定」；保存后刷新 binding 展示。

## 不做

自动猜测资源、多 Google 账号、扩展 OAuth scope。
