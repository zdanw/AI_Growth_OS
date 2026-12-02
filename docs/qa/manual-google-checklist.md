# 手工 Google 验收清单（P0）

真实 Google OAuth / GSC / GA4 联调核对表。无凭证或外网受限时，请改用正式延期单：`docs/qa/manual-deferral-template.md`（勿伪造签字）。

对照规格：`docs/superpowers/specs/2026-11-30-data-foundation-design.md` §17；可靠性矩阵：`docs/qa/reliability-test-matrix.md`。

**进度备注（2026-12-02）：** bebcare.com 本机联调。合入 `20ceb1a` 后：repair → GA4 sync → GSC 补齐窗口缺口日 → Value Recompute；Dashboard **30** 可排名页 / **555 USD**。禁止伪造签字。

## 环境前置

- [x] 本地或预发：API + Web + Postgres + Redis 可启动
- [x] Google Cloud OAuth 客户端已配置（redirect URI 与环境一致）
- [x] 测试站点域名 / GSC property / GA4 property 已准备，币种与时区已知（站点时区已对齐 GA4 `America/New_York`）
- [x] 管理员账号可登录；Sites 中已创建目标站点（bebcare）

## A. 五页工作台（无 AI）

- [x] Login → Sites → 选择站点后可进入五页：**Dashboard · Pages · Data Sources · Business Profile · Sync Jobs**
- [ ] 切换站点后缓存不串数据（请求与展示均绑定当前 `siteId`）— 有自动化测；多站真机未再勾
- [x] 界面无 AI 对话 / Agent 入口

## B. Google OAuth / 连接生命周期

- [x] Data Sources：启动 OAuth → 授权成功 → binding 可见（GA4 property / 币种 / 时区）
- [ ] Disconnect：本地 token 清除；后续同步停止；历史指标 / 快照仍可查；状态为 disconnected
- [ ] Revoke（若启用）：在 Disconnect 基础上调用 Google revoke；`revoke_status` 记录成功/失败；**失败也不得恢复本地 token**
- [x] 日志 / 响应中无 access_token、refresh_token、Authorization、OAuth code（联调过程未见泄露）

## C. GSC 同步

- [x] Sync Jobs：触发 GSC sync；任务可观察（bebcare **complete**；含补齐窗口首日 2026-11-03）
- [x] `SourceDateCoverage`（或 Data Sources / data-health）反映按日覆盖；缺口日不可当完整日进主榜
- [x] Search Analytics 落地后 Pages / Dashboard 有对应流量侧输入（与 coverage 一致）— Dashboard `rankable_page_count=30`，`page-values` 返回 30 行 known
- [ ] 同站同 kind 重复触发：锁冲突或幂等行为符合预期（不双写脏窗）

## D. GA4 同步与价值

- [x] 触发 GA4 sync；landing / conversion / daily 与 binding 对齐（合入后 `ga4` job **complete**；`conversion_daily` known 约 5.7k 行）
- [x] Business Profile：转化定义保存（`event_count` Purchase/Checkout/Cart；config v7）；异币种 fixed 拒存 — 拒存路径靠单测，真机未再勾
- [x] PageValueRow 分列字段完整；**主榜仅 realized**；`landing_page_realized_value_status=known`；`is_rankable=true`（API 抽样首页 240 USD 等）
- [x] known+0 显示为 0；partial / unknown **不**显示为硬零冒充完整 — 当前主榜均为 known；partial 冒充零靠既有单测
- [x] unique 缺参或能力 unsupported → partial / 不宣称 unique（不进 known realized）— 联调确认 unique+`schema_restriction` 不冒充 known；现用 `event_count`
- [ ] `currency_mismatch` → 页面 partial，不进主榜 — 真机未再勾（单测覆盖）

## E. 时区与快照

- [x] API 日期为站点时区日历日 `YYYY-MM-DD`，并返回 `timezone`（站点 `America/New_York`；同步窗与「昨日」按站点日历）
- [ ] DST 边界日行为符合 IANA（不把同一 UTC 瞬间算成两个业务日）
- [x] 快照多版本 ID；同输入再算产生**新行**（不可覆盖旧快照）— repair / GA4 / GSC 后多次重算产生新 `snapshot_id`

**联调发现（已处理）：** 仅 GA4 齐、窗口首日缺 GSC → 日 `rankable=false` → 整窗不出主榜。补跑 GSC 覆盖缺口日后恢复。

## F. 已知未完成 / 待真机再验

以下代码已具备（`30a2f55`+），仍需真机勾选：

- [ ] **Crawl POST**：`POST /api/v1/sites/{site_id}/crawl/jobs`；核对 robots / `crawl_urls` / 终态
- [x] **Sync 触发**：`POST .../sync/jobs` 创建 pending 并入队；Worker 在线时 GSC/GA4 均可跑完 — **无 Worker** 返回 503 路径待勾

**已合入并复验：**

- [x] Identity rules 建站/保存自动种子
- [x] Domain 主机名规范化
- [x] `event_count` → `ga4_conversion_daily` 物化 + LPV 出榜（Dashboard 30 / 555 USD）

## G. 通过条件

- 本节 A–E 全部勾选 **或**
- 未勾选的真实 Google / 未完成项已写入并签字的 `manual-deferral-template.md`（字段齐全：签字人 / 原因 / 未完成 / 责任人 / 日期）

**当前：** A–E 大部分已勾；剩余 Disconnect/Revoke、多站缓存真机、重复同步锁、currency_mismatch 真机、DST、Crawl、无 Worker 503 — 可继续真机或走延期单签字。
