# 正式延期单 — 真实 Google / P0 手工验收

当无法完成真实 Google OAuth / GSC / GA4 联调，或存在已知未完成项时，填写本单并人工签字。  
**禁止伪造签字。** 签字人 / 日期等字段留空，由责任人线下填写。

对照清单：`docs/qa/manual-google-checklist.md`  
规格 §17：`docs/superpowers/specs/2026-11-30-data-foundation-design.md`

---

## 延期信息

| 字段 | 填写 |
| --- | --- |
| **签字人** | |
| **原因** | |
| **未完成** | |
| **责任人** | |
| **日期** | |

---

## 未完成项明细（建议逐条列出）

在「未完成」汇总之外，可在此勾选或补充：

- [ ] 真实 Google OAuth 授权联调
- [ ] GSC Search Analytics 同步与按日 coverage 核对
- [ ] GA4 同步与转化 / 币种 / unique 语义核对
- [ ] Disconnect / Revoke 真机验证
- [ ] Crawl 触发：`POST .../crawl/jobs` 入队后核对 robots/限速/`crawl_urls` 与终态
- [ ] Sync Jobs：HTTP 触发入队与 Worker 全链路联调
- [ ] 二期 AI：真实站点「诊断 → 建议 → 审批 → 人工完成确认」闭环（对照 `docs/qa/manual-ai-checklist.md`）
- [ ] 二期 AI：Chat 反编造 / 限额 / 降级真机验证
- [ ] 其它：________________________________

---

## 范围说明

- 自动化夹具与无 Google 依赖的冒烟测试**不**因本延期单免除。
- 本单仅覆盖真实 Google 联调及上表标明的实现缺口。
- 签字后扫描或原件归档至项目 QA 记录；仓库内保持模板字段空白。
