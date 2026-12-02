# Website Intelligence

第一期 **Website Intelligence** 数据基础层：多站点工作台与可信的页面商业价值（LPV）数据库。  
技术栈：FastAPI + PostgreSQL + Redis/ARQ Worker + React（Vite）+ react-i18next。

工作台固定五页：Dashboard · Pages · Data Sources · Business Profile · Sync Jobs（另含 Login 与 Sites），支持中英双语。

**第一阶段进度（2026-12-02）：** M0–M4 / T1–T17 **已完成**（含 GSC/GA4 同步、LPV、五页工作台、验收夹具）；并已合入 Binding、双语、商用 UI、爬虫/定时同步/CI。  
**联调收尾（同日已合入并复验）：** Identity 自动种子、domain 规范化、`event_count`→`conversion_daily` 物化；bebcare Dashboard **29–30** 可排名页 — 见 [实施计划 · 实现进度](docs/superpowers/plans/2026-11-30-data-foundation.md#实现进度)。  
真机第二轮：[手工清单](docs/qa/manual-google-checklist.md) **A–E 全勾**（含 Revoke）。开放：Crawl 成功抓取（本机 fake-IP 阻塞）、bebcare **重新 OAuth**（Revoke 后需人工操作）。

> 本阶段不做 AI Chat / Agent / SEO 诊断建议。产品边界见设计规格。

## 仓库结构

```
apps/api/          FastAPI 后端、Alembic 迁移、ARQ Worker、pytest
apps/web/          React 前端（Vite，五页工作台 + i18n）
docker-compose.yml Postgres / Redis / API / Worker
scripts/           迁移与 Compose 冒烟脚本
docs/superpowers/  设计规格、实施计划、设计冻结包
docs/ops/          队列契约等运维文档
docs/qa/           验收清单与可靠性测试矩阵
.env.example       环境变量模板
```

## 前置条件

- Docker Desktop（含 Compose）
- 可选本地开发：Conda 环境 `Ai_growth_os`、Node.js 20+

## 快速启动（Docker）

1. 配置环境变量：

```powershell
Copy-Item .env.example .env
```

按需修改 `.env`。开发默认值可用；**生产环境禁止**保留占位密钥与默认管理员密码。

2. 启动基础设施与 API：

```powershell
docker compose up -d --build
```

默认服务：

| 服务 | 端口 | 说明 |
| --- | --- | --- |
| postgres | 5432 | 数据库 `website_intelligence` |
| redis | 6379 | 队列 / 缓存 |
| api | 8000 | FastAPI |
| worker | — | ARQ Worker（GSC/GA4 同步、爬虫、价值重算） |

3. 健康检查：

```powershell
Invoke-WebRequest http://localhost:8000/health -UseBasicParsing
```

期望返回 `{"status":"ok"}`。

4. 一键冒烟（构建并探测 `/health`）：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\compose_smoke.ps1
```

若出现 `Bind for 0.0.0.0:5432/6379/8000 failed`，先停掉占用这些端口的其他容器后再启动。

## 正常配置流程

1. **站点**：创建站点（domain 填主机名如 `bebcare.com`，时区需与 GA4 Property 一致；会自动种子默认 URL identity rules 与 relation v1）。
2. **数据源**：完成 Google OAuth，并绑定 GSC / GA4 资源。
3. **业务资料**：保存 Business Profile / Money Pages / 转化定义（会写出 `SiteConfigVersion`）。`event_count` 转化会在 GA4 同步时从 `landing_event_daily` 物化到 `conversion_daily` 并进入价值榜。
4. **同步任务**：触发 GSC/GA4 同步或爬虫（需 ARQ Worker 在跑）。

已有站点若缺 identity rules，首次保存业务资料时也会自动补齐；缺少 Google 绑定仍会返回 422。站点时区与 GA4 不一致时，覆盖会被标 `partial`，主榜不会出现可排名行。

## 数据库迁移

Compose 启动后，在仓库根目录执行：

```powershell
# Git Bash / WSL
./scripts/migrate.sh
```

或在 API 目录手动执行（需已激活 `Ai_growth_os`，并已配置 `DATABASE_URL`）：

```powershell
conda activate Ai_growth_os
cd apps\api
alembic upgrade head
```

## 前端（本地）

前端不在 Compose 内，需单独启动：

```powershell
cd apps\web
npm install
npm run dev
```

默认通过 `VITE_API_BASE_URL`（见 `.env`）访问后端，一般为 `http://localhost:8000`。

页面与语言：

- 五页工作台：Dashboard、Pages、Data Sources、Business Profile、Sync Jobs；另有 Login 与 Sites。
- 中/英切换：未登录偏好存 `localStorage`，登录后以账号 `users.locale` 为准并可回写。
- 前端测试与构建：`npm run test`（vitest）、`npm run build`。

## 后端本地开发（可选）

统一使用 Conda 环境 `Ai_growth_os`（不要使用 venv）：

```powershell
conda activate Ai_growth_os
cd apps\api
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000
```

需本机可达的 Postgres / Redis（可用 `docker compose up -d postgres redis`）。

## ARQ Worker

同步 GSC/GA4、爬虫、价值重算、定时增量同步都依赖 Worker。未启动时，API 仍可建站与维护资料，但同步/爬虫任务会入队后失败并释放同步锁。

**Docker：** `docker compose up -d --build` 已包含 `worker` 服务，一般无需另开。单独重启：

```powershell
docker compose up -d worker
docker compose logs -f worker
```

**本地开发：** 在 API 进程之外再开一个终端（同样需要 Postgres / Redis 与 `.env` 中的 `DATABASE_URL` / `REDIS_URL`）：

```powershell
conda activate Ai_growth_os
cd apps\api
arq app.workers.settings.WorkerSettings
```

Worker 内置 cron 与队列行为见下方「定时任务与运维」。

## 测试

```powershell
conda activate Ai_growth_os
cd apps\api
pytest
```

集成测试默认使用独立库 `website_intelligence_test`（可用 `TEST_DATABASE_URL` 覆盖），**不会**对开发库 `website_intelligence` 执行 `DROP SCHEMA`。首次跑测前若库不存在：

```powershell
psql -U postgres -c "CREATE DATABASE website_intelligence_test;"
```

前端测试：

```powershell
cd apps\web
npm run test
```

## 默认管理员

由 API 启动时种子写入（见 `.env`）：

- 邮箱：`ADMIN_SEED_EMAIL`（默认 `admin@localhost`）
- 密码：`ADMIN_SEED_PASSWORD`（默认 `admin`）

仅用于本地开发。

## 已知限制

- Google OAuth 需填写 `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`；固定回调地址由 `GOOGLE_OAUTH_REDIRECT_URI` 指定（默认 `/api/v1/sites/oauth-callback-fixed`）。
- 未完成 Google 授权的站点只能建站和维护业务资料，无法同步 GSC/GA4。
- 本阶段仅提供数据事实层，不含 AI Chat、Agent、SEO 诊断建议与内容生成。
- 价值主榜只按 `landing_page_realized_value` 排序；`unknown` / `partial` 行不进主榜，缺数据不等于 0。

## 单管理员模型

本实例是**单管理员**部署：所有持有有效 JWT 的账号都视为管理员，不区分角色。站点隔离依赖每条路由显式的 `site_id` 与外键级联，**没有**按用户归属的 ACL。若未来要多租户，需先改数据模型，而不是只加前端权限判断。

## 定时任务与运维

ARQ Worker 内置：

- 每 20 秒 drain 一次价值重算队列（单次最多 25 条，日志含队列深度）。
- 每日 05:00 UTC：按各站点 `timezone` 的日历日，回溯 3 天增量同步 GSC/GA4（补抓迟到/修订数据）。
- 每日 04:15 UTC：清理 90 天前终态任务元数据（安全审计保留 180 天），见 [docs/ops/backup-retention.md](docs/ops/backup-retention.md)。
- 备份脚本：[scripts/backup.sh](scripts/backup.sh)。

爬虫 `POST /api/v1/sites/{site_id}/crawl/jobs` 会创建任务并入队；默认遵守 robots.txt、仅跟随主域与 `allowed_hosts`、10s 超时、2 并发、单页 2MB、默认 500 最多 2000 页。就绪检查：`GET /readyz`（DB + Redis），存活检查：`GET /health`。


| 文档 | 说明 |
| --- | --- |
| [docs/superpowers/specs/2026-11-30-data-foundation-design.md](docs/superpowers/specs/2026-11-30-data-foundation-design.md) | 数据基础层设计规格 |
| [docs/superpowers/plans/2026-11-30-data-foundation.md](docs/superpowers/plans/2026-11-30-data-foundation.md) | 实施计划 |
| [docs/superpowers/design-freeze/README.md](docs/superpowers/design-freeze/README.md) | 设计冻结包索引（数据字典、OpenAPI、队列契约等） |
| [docs/superpowers/specs/2026-12-01-google-binding-resources-design.md](docs/superpowers/specs/2026-12-01-google-binding-resources-design.md) | GSC/GA4 资源选择与绑定 |
| [docs/superpowers/specs/2026-12-01-commercial-ui-redesign-design.md](docs/superpowers/specs/2026-12-01-commercial-ui-redesign-design.md) | 商用数据台 UI 改版 |
| [docs/superpowers/specs/2026-12-01-i18n-bilingual-design.md](docs/superpowers/specs/2026-12-01-i18n-bilingual-design.md) | 中英双语与账号语言偏好 |
| [docs/ops/QUEUE_CONTRACTS.md](docs/ops/QUEUE_CONTRACTS.md) | 队列与价值重算契约 |
| [docs/qa/reliability-test-matrix.md](docs/qa/reliability-test-matrix.md) | 可靠性测试矩阵 |
