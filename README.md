# Website Intelligence

第一期 **Website Intelligence** 数据基础层：多站点工作台与页面商业价值数据库。  
技术栈：FastAPI + PostgreSQL + Redis/ARQ Worker + React（Vite）。

> 本阶段不做 AI Chat / Agent / SEO 诊断建议。产品边界见设计规格。

## 仓库结构

```
apps/api/          FastAPI 后端、Alembic 迁移、ARQ Worker、pytest
apps/web/          React 前端（Vite）
docker-compose.yml Postgres / Redis / API / Worker
scripts/           迁移与 Compose 冒烟脚本
docs/superpowers/  设计规格、实施计划、设计冻结包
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
| worker | — | ARQ Worker（当前无注册任务，可能退出） |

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

## 后端本地开发（可选）

统一使用 Conda 环境 `Ai_growth_os`（不要使用 venv）：

```powershell
conda activate Ai_growth_os
cd apps\api
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000
```

需本机可达的 Postgres / Redis（可用 `docker compose up -d postgres redis`）。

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

## 默认管理员

由 API 启动时种子写入（见 `.env`）：

- 邮箱：`ADMIN_SEED_EMAIL`（默认 `admin@localhost`）
- 密码：`ADMIN_SEED_PASSWORD`（默认 `admin`）

仅用于本地开发。

## 已知限制

- ARQ Worker 的 `functions` 目前为空，Compose 中 `worker` 可能启动失败；不影响 API `/health`。
- 前端仍为壳页面，完整五页工作台按实施计划推进。
- Google OAuth 需填写 `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` 后才可用。

## 相关文档

| 文档 | 说明 |
| --- | --- |
| [docs/superpowers/specs/2026-11-30-data-foundation-design.md](docs/superpowers/specs/2026-11-30-data-foundation-design.md) | 数据基础层设计规格 |
| [docs/superpowers/plans/2026-11-30-data-foundation.md](docs/superpowers/plans/2026-11-30-data-foundation.md) | 实施计划 |
| [docs/superpowers/design-freeze/README.md](docs/superpowers/design-freeze/README.md) | 设计冻结包索引（数据字典、OpenAPI、队列契约等） |
