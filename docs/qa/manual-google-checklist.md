# 手工 Google 验收清单（P0）

真实 Google OAuth / GSC / GA4 联调核对表。无凭证或外网受限时，请改用正式延期单：`docs/qa/manual-deferral-template.md`（勿伪造签字）。

对照规格：`docs/superpowers/specs/2026-11-30-data-foundation-design.md` §17；可靠性矩阵：`docs/qa/reliability-test-matrix.md`。

## 环境前置

- [ ] 本地或预发：API + Web + Postgres + Redis 可启动
- [ ] Google Cloud OAuth 客户端已配置（redirect URI 与环境一致）
- [ ] 测试站点域名 / GSC property / GA4 property 已准备，币种与时区已知
- [ ] 管理员账号可登录；Sites 中已创建目标站点

## A. 五页工作台（无 AI）

- [ ] Login → Sites → 选择站点后可进入五页：**Dashboard · Pages · Data Sources · Business Profile · Sync Jobs**
- [ ] 切换站点后缓存不串数据（请求与展示均绑定当前 `siteId`）
- [ ] 界面无 AI 对话 / Agent 入口

## B. Google OAuth / 连接生命周期

- [ ] Data Sources：启动 OAuth → 授权成功 → binding 可见（GA4 property / 币种 / 时区）
- [ ] Disconnect：本地 token 清除；后续同步停止；历史指标 / 快照仍可查；状态为 disconnected
- [ ] Revoke（若启用）：在 Disconnect 基础上调用 Google revoke；`revoke_status` 记录成功/失败；**失败也不得恢复本地 token**
- [ ] 日志 / 响应中无 access_token、refresh_token、Authorization、OAuth code

## C. GSC 同步

- [ ] Sync Jobs：触发 GSC sync；任务可观察（至少出现 pending/running/succeeded 或诚实失败）
- [ ] `SourceDateCoverage`（或 Data Sources / data-health）反映按日覆盖；缺口日不可当完整日进主榜
- [ ] Search Analytics 落地后 Pages / Dashboard 有对应流量侧输入（与 coverage 一致）
- [ ] 同站同 kind 重复触发：锁冲突或幂等行为符合预期（不双写脏窗）

## D. GA4 同步与价值

- [ ] 触发 GA4 sync；conversion / daily 与 binding 对齐（跨 Property 不覆盖）
- [ ] Business Profile：转化定义保存；异币种 fixed 拒存
- [ ] PageValueRow 分列字段完整；**主榜仅 realized**；`landing_page_realized_value_status` 区分 known / partial / unknown / failed
- [ ] known+0 显示为 0；partial / unknown **不**显示为硬零冒充完整
- [ ] unique 缺参或能力 unsupported → partial / 不宣称 unique（不进 known realized）
- [ ] `currency_mismatch` → 页面 partial，不进主榜

## E. 时区与快照

- [ ] API 日期为站点时区日历日 `YYYY-MM-DD`，并返回 `timezone`
- [ ] DST 边界日行为符合 IANA（不把同一 UTC 瞬间算成两个业务日）
- [ ] 快照多版本 ID；同输入再算产生**新行**（不可覆盖旧快照）

## F. 已知未完成（实现期缺口，可写入延期单）

以下项来自 M4 收尾（T16），手工验收时如实记录，勿假装通过：

- [ ] **Crawl POST**：`POST /api/v1/sites/{site_id}/crawl/jobs` 创建 pending 任务并依赖 Redis/Worker 执行；核对 robots 跳过、`crawl_urls` 落库与终态（complete/partial/failed）
- [ ] **Sync 触发**：`POST .../sync/jobs` 创建 pending 锁并立即入队；Worker 未启动时应返回 503 并将任务置 failed，而非长期 pending

## G. 通过条件

- 本节 A–E 全部勾选 **或**
- 未勾选的真实 Google / 未完成项已写入并签字的 `manual-deferral-template.md`（字段齐全：签字人 / 原因 / 未完成 / 责任人 / 日期）
