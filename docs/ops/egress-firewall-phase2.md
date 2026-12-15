# 出站防火墙 — 二期增量（DeepSeek LLM 出口）

**状态：** **已冻结** v0.2（2026-12-09）  
**评审记录：** 2026-12-09 — 用户授权交叉审查通过（接入对齐 + 生产级收敛方案 A）；阻塞项已关闭（egress 矩阵 47、R1 快照字段名、API rate_limit fail-open、路径 `/api/v1`、诊断分级门禁）。  
**上游依据：** 实施计划 `docs/superpowers/plans/2026-12-04-phase2-ai-growth-engine.md`（v1.16）、`LLM_PROVIDER_CONTRACT.md`  
**一期关系：** 一期 `docs/ops/egress-firewall.md` **零修改**；本文件只定义二期新增出站目标与策略。

## 1. 一期既有语义（继承，不得绕过）

- 爬虫出站仅允许站点 `allowed_hosts` 的**解析后 IP**，经 `SafeHttp`（DNS 钉住 + 私有网段/元数据地址拦截）。
- **拒绝「仅域名」放行**：域名必须解析并钉住 IP 后才可连接。
- 二期不得借用爬虫通道发送 LLM 请求，也不得把 `api.deepseek.com` 加入任何站点的 `allowed_hosts`。

## 2. 二期新增出站目标

| 目标 | 用途 | 端口 |
| --- | --- | --- |
| `api.deepseek.com`（或 `DEEPSEEK_BASE_URL` 指定的官方端点） | Chat / 建议生成的 LLM 调用 | 443 only |

## 3. LLM 出口策略（冻结）

1. **独立通道**：LLM 使用**独立 HTTP 客户端与连接池**，不经过 `SafeHttp`（SafeHttp 语义面向站点爬取的 SSRF 防护与站点白名单，与固定 SaaS 端点不匹配）。
2. **base_url 不可被业务数据影响**：`DEEPSEEK_BASE_URL` 只能来自部署环境变量；**禁止**由站点配置、用户输入、crawl 内容或规则配置决定 base_url（防请求改道/数据外泄）。
3. **DNS 钉住 + 地址校验**：解析 `api.deepseek.com` → IP 集合，连接前校验全部为公网地址（拒绝私有网段、环回、链路本地、`169.254.169.254` 元数据地址、IPv6 映射私有地址）；IP 集合缓存 1 小时后重解析；**解析失败或命中非法地址 → fail-closed 拒绝调用**。
4. **TLS 强制校验**：必须开启证书与主机名校验；禁止 `verify=False`、禁止自定义 CA 关闭校验。
5. **端口与协议**：仅 HTTPS/443；禁止降级到 HTTP 或跟随重定向到非白名单主机（**禁止自动跟随跨主机重定向**）。
6. **代理**：如需出站代理，代理主机必须为部署级固定配置并同样钉住 IP；禁止从站点数据推导代理。

## 4. 部署侧放行清单

- 允许：出站 TCP 443 → `api.deepseek.com` 的**钉住 IP 集合**（与一期站点白名单规则并存，互不覆盖）。
- 禁止：通配域名放行（如 `*.deepseek.com` 之外的一切）、禁止放行任意 443 目的地。
- 变更流程：新增出站目标 = 回 M0 评审 + 更新本文件 + 更新部署放行清单。

## 5. 审计与告警

| 事件 | 处置 |
| --- | --- |
| 解析到私有/元数据地址 | 拒绝调用 + 审计 `llm.egress_blocked`（payload: host, resolved_ips）+ **告警** |
| base_url 非预期（被改写） | 拒绝调用 + 审计 + **告警** |
| TLS 校验失败 | 拒绝调用 + 审计 + 告警（可能为中间人） |
| 跨主机重定向 | 拒绝跟随 + 审计 |

## 6. 验收场景（并入可靠性矩阵 F 组）

| 编号 | 场景 | 预期结果 |
| --- | --- | --- |
| F5 | DNS 解析到私有/元数据地址 | 调用被拒绝（fail-closed），写 `llm.egress_blocked` 审计并告警 |
| F6 | base_url 被配置为非白名单主机 | **不发出初始请求**，拒绝并写 `llm.egress_blocked` 审计 |
| F8 | Provider 返回跨主机重定向 | **不跟随**：不向重定向目标发出第二个请求（初始请求已发出属正常），写审计留痕 |

审计事件名统一为 **`llm.egress_blocked`**（与 `LLM_PROVIDER_CONTRACT.md` §4.1、`DATA_DICTIONARY_PHASE2.md` §9、矩阵 F5/F6/F8 一致）。

（矩阵总数 **47**＝A7/B5/C15/D7/E5/F8；本文件覆盖 F5/F6/F8。）
