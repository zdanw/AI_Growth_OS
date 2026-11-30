# 出站防火墙（第二道防线）

**状态：** 设计冻结稿

SafeHttpClient 三层校验为 **第一道**；本文件为部署层补充。

## 允许

- 至 Google APIs（OAuth、GSC、GA4）的 HTTPS 443。  
- 至站点 `allowed_hosts` 解析后的校验合法公网 IP（爬虫），仍须经 SafeHttp。  

## 拒绝

- 链路本地、私有、保留、元数据地址段（与 SafeHttp 拒绝列表一致）。  
- 非 443/80 的任意出站（除非显式审批）。  
- 未钉 IP 的「仅域名」放行。  

## 部署

- Compose/生产网络策略文档化；变更需评审。  
- 防火墙失效 **不**构成 SafeHttp 可省略的理由。
