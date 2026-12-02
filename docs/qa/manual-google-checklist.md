# 手工 Google 验收清单（P0）

真实 Google OAuth / GSC / GA4 联调核对表。无凭证或外网受限时，请改用正式延期单：`docs/qa/manual-deferral-template.md`（勿伪造签字）。

对照规格：`docs/superpowers/specs/2026-11-30-data-foundation-design.md` §17；可靠性矩阵：`docs/qa/reliability-test-matrix.md`。

**进度备注（2026-12-02）：** 以下勾选反映 **bebcare.com 本机联调实况**；未勾选项仍待验证或依赖未提交的 WIP 合入后再验。禁止伪造签字。

## 环境前置

- [x] 本地或预发：API + Web + Postgres + Redis 可启动
- [x] Google Cloud OAuth 客户端已配置（redirect URI 与环境一致）
- [x] 测试站点域名 / GSC property / GA4 property 已准备，币种与时区已知（注意：**站点时区须与 GA4 Property 一致**，否则 coverage=`partial`）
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

- [x] Sync Jobs：触发 GSC sync；任务可观察（bebcare 约 107s 后 **complete**）
- [x] `SourceDateCoverage`（或 Data Sources / data-health）反映按日覆盖；缺口日不可当完整日进主榜
- [ ] Search Analytics 落地后 Pages / Dashboard 有对应流量侧输入（与 coverage 一致）— **原始表有数据**；主榜曾空，待 WIP 物化 + 时区对齐后再验
- [ ] 同站同 kind 重复触发：锁冲突或幂等行为符合预期（不双写脏窗）

## D. GA4 同步与价值

- [x] 触发 GA4 sync；landing / daily 与 binding 对齐入库（bebcare `ga4_landing_event_daily` 约 32k 行）
- [ ] Business Profile：转化定义保存；异币种 fixed 拒存 — 曾因缺 identity rules 422；**WIP 已自动种子**，待合入后复验
- [ ] PageValueRow 分列字段完整；**主榜仅 realized**；`landing_page_realized_value_status` 区分 known / partial / unknown / failed — 联调时 `page_value_rows=0`；依赖 `event_count` 物化 WIP
- [ ] known+0 显示为 0；partial / unknown **不**显示为硬零冒充完整
- [x] unique 缺参或能力 unsupported → partial / 不宣称 unique（不进 known realized）— 联调确认 unique+`schema_restriction` 路径不会冒充 known
- [ ] `currency_mismatch` → 页面 partial，不进主榜

## E. 时区与快照

- [ ] API 日期为站点时区日历日 `YYYY-MM-DD`，并返回 `timezone`
- [ ] DST 边界日行为符合 IANA（不把同一 UTC 瞬间算成两个业务日）
- [ ] 快照多版本 ID；同输入再算产生**新行**（不可覆盖旧快照）

**联调发现：** 站点 `UTC` + GA4 `America/New_York` → 全日 `timezone_mismatch` / `partial`。修复方向：站点时区改为与 Property 一致（或重新绑定），不是改「缺行当 0」。

## F. 已知未完成 / 待真机再验

以下曾为 M4 实现缺口；**`30a2f55` 后代码已具备**，仍需真机勾选：

- [ ] **Crawl POST**：`POST /api/v1/sites/{site_id}/crawl/jobs` 创建 pending 任务并依赖 Redis/Worker 执行；核对 robots 跳过、`crawl_urls` 落库与终态（complete/partial/failed）
- [ ] **Sync 触发**：`POST .../sync/jobs` 创建 pending 锁并立即入队；Worker 未启动时应返回 503 并将任务置 failed，而非长期 pending — 有 Worker 时 bebcare GSC/GA4 已成功；**无 Worker** 失败路径待勾

**WIP（未提交，合入前勿标主榜通过）：**

- [ ] Identity rules 建站/保存自动种子
- [ ] Domain 主机名规范化
- [ ] `event_count` → `ga4_conversion_daily` 物化 + LPV 出榜复验

## G. 通过条件

- 本节 A–E 全部勾选 **或**
- 未勾选的真实 Google / 未完成项已写入并签字的 `manual-deferral-template.md`（字段齐全：签字人 / 原因 / 未完成 / 责任人 / 日期）
