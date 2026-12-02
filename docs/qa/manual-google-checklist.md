# 手工 Google 验收清单（P0）

真实 Google OAuth / GSC / GA4 联调核对表。无凭证或外网受限时，请改用正式延期单：`docs/qa/manual-deferral-template.md`（勿伪造签字）。

对照规格：`docs/superpowers/specs/2026-11-30-data-foundation-design.md` §17；可靠性矩阵：`docs/qa/reliability-test-matrix.md`。

**进度备注（2026-12-02 下午）：** bebcare 真机第二轮：多站隔离、重复同步锁、currency_mismatch、DST、无 Redis 503、Revoke 均已验。Dashboard 历史榜 **29 页 / 538 USD**（窗口滚动至 11-04–12-01）。Revoke 后 bebcare 已断开，**需手动重新 OAuth** 才能再同步。Crawl 成功抓取仍被本机 fake-IP DNS 阻塞（见 F）。禁止伪造签字。

## 环境前置

- [x] 本地或预发：API + Web + Postgres + Redis 可启动
- [x] Google Cloud OAuth 客户端已配置（redirect URI 与环境一致）
- [x] 测试站点域名 / GSC property / GA4 property 已准备，币种与时区已知（站点时区已对齐 GA4 `America/New_York`）
- [x] 管理员账号可登录；Sites 中已创建目标站点（bebcare）

## A. 五页工作台（无 AI）

- [x] Login → Sites → 选择站点后可进入五页：**Dashboard · Pages · Data Sources · Business Profile · Sync Jobs**
- [x] 切换站点后缓存不串数据 — 真机 API：新建临时站 dashboard/page-values 均为 0，bebcare 仍 30 行；删临时站后 bebcare 不变（前端缓存键另有 `cacheKeys` 单测）
- [x] 界面无 AI 对话 / Agent 入口

## B. Google OAuth / 连接生命周期

- [x] Data Sources：启动 OAuth → 授权成功 → binding 可见（GA4 property / 币种 / 时区）
- [x] Disconnect（经 Revoke 超集路径验证）：本地 refresh/access token 均已清空；后续 GA4 同步 **failed: Site has no Google refresh token**；历史 Dashboard 仍可查（29 / 538 USD）；状态 disconnected
- [x] Revoke：`POST /google/revoke` → `revoke_status=succeeded`，本地 token 同步清空（失败也不恢复的逻辑另有单测）
- [x] 日志 / 响应中无 access_token、refresh_token、Authorization、OAuth code（联调过程未见泄露；本清单不记录 token 明文）

**注意：** Revoke 已真实吊销 Google token。继续同步前，请在 Data Sources 对 bebcare **重新 OAuth**。

## C. GSC 同步

- [x] Sync Jobs：触发 GSC sync；任务可观察（bebcare **complete**；含补齐窗口首日 2026-11-03）
- [x] `SourceDateCoverage`（或 Data Sources / data-health）反映按日覆盖；缺口日不可当完整日进主榜
- [x] Search Analytics 落地后 Pages / Dashboard 有对应流量侧输入（与 coverage 一致）— Dashboard `rankable_page_count=29–30`，`page-values` 返回 known 行
- [x] 同站同 kind 重复触发：第二次 GA4 触发返回 **409 conflict**（Active sync job already exists），第一次最终 **complete**，未双写脏窗

## D. GA4 同步与价值

- [x] 触发 GA4 sync；landing / conversion / daily 与 binding 对齐（`ga4` job **complete**；`conversion_daily` known 约 5.7k 行）
- [x] Business Profile：转化定义保存（`event_count` Purchase/Checkout/Cart；config v7）；异币种 fixed 拒存 — 真机 PUT `value_currency=EUR` 返回 **422**，config 仍 v7
- [x] PageValueRow 分列字段完整；**主榜仅 realized**；`landing_page_realized_value_status=known`；`is_rankable=true`（API 抽样首页 240 USD 等）
- [x] known+0 显示为 0；partial / unknown **不**显示为硬零冒充完整 — 当前主榜均为 known；partial 冒充零靠既有单测
- [x] unique 缺参或能力 unsupported → partial / 不宣称 unique（不进 known realized）— 联调确认 unique+`schema_restriction` 不冒充 known；现用 `event_count`
- [x] `currency_mismatch` → 页面 partial，不进主榜 — 真机（真实数据临时翻转）：`/collections/baby-monitors` 的 `source_currency` USD→EUR 后重算为 **partial + `currency_mismatch` + 不可排名**（可排名总数 29→28）；恢复 USD 后回 **known + 可排名**（29）

## E. 时区与快照

- [x] API 日期为站点时区日历日 `YYYY-MM-DD`，并返回 `timezone`（站点 `America/New_York`；同步窗与「昨日」按站点日历）
- [x] DST 边界日行为符合 IANA — 真机代码路径 `site_time`：2026-11-01 回拨的两个 01:30（EDT/EST）均映射 **同一日历日 11-01**；2026-03-08 跳变日前后均为 03-08；跨 DST 的 28 日窗仍为 28 个日历日
- [x] 快照多版本 ID；同输入再算产生**新行**（不可覆盖旧快照）— repair / GA4 / GSC / currency 复验后多次重算产生新 `snapshot_id`

**联调发现（已处理）：** 仅 GA4 齐、窗口首日缺 GSC → 日 `rankable=false` → 整窗不出主榜。补跑 GSC 覆盖缺口日后恢复。

## F. 已知未完成 / 待真机再验

- [ ] **Crawl 成功抓取**：`POST /crawl/jobs` 链路已真机跑通至终态（pending → **failed**，`crawl_urls` 落库 1 行），但本机 DNS 为 fake-IP（`bebcare.com → 198.18.0.166`，含 Docker 内解析），被 SafeHttp 以 `ssrf_blocked` 正确拦截，`fetched=0`。需在非 TUN/fake-IP 网络（或管理员 hosts 指向真实 IP `23.227.38.32`）下重跑，核对 robots 跳过与 fetched>0。**禁止**为此放宽 SSRF 策略。
- [x] **Sync 触发 / 入队失败**：Worker 在线时 GSC/GA4 均可跑完；停 Redis 后 `POST /sync/jobs` 返回 **503**（Timeout connecting to server，耗时较长），任务置 **failed** 而非长期 pending。注：仅停 Worker 而 Redis 在线时 ARQ 只会排队，不会 503。

**已合入并复验：**

- [x] Identity rules 建站/保存自动种子
- [x] Domain 主机名规范化
- [x] `event_count` → `ga4_conversion_daily` 物化 + LPV 出榜（Dashboard 29–30 页）

## G. 通过条件

- 本节 A–E 全部勾选 **或**
- 未勾选的真实 Google / 未完成项已写入并签字的 `manual-deferral-template.md`（字段齐全：签字人 / 原因 / 未完成 / 责任人 / 日期）

**当前：** A–E **已全部勾选**（Google P0 通过）。F 中 Crawl 成功抓取为网络环境阻塞项，不属于 A–E Google 门禁；可换网络重跑或单独记录。bebcare 需重新 OAuth 后才能继续同步。
