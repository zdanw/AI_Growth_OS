# Reddit Campaign 第三期修订开发文档（评审落地）

> **Version:** v1.6（2026-12-16）——七轮：disposition **完整迁移表**（含 confirm_done→active_external）；`allow_republish` 纳入 decision；force_purge **无 FK 审计快照**；claim **截断前公平排序** + lock_timeout 回滚语义。仍为草案，§8 未齐勿开工。  
> （v1.5：disposition 强制；claim 批量边界；force_purge 六步事务。）  

> **评审状态：** **9.0/10，APPROVE_WITH_CHANGES，不冻结** — §8 全勾选前禁止开工；`main` 仍无业务实现；提交性质仍为文档。  

> **目标分支：** `AI_Growth_OS` **`main`**（Reddit Campaign / Celery 栈）  
> **基准文档：** 仓库根目录 `重构最终方案.md` →「阶段 3：投递可靠性与审计」  
> **存放说明：** 文件现位于 `SEO_Growth` 的 `docs/ai-growth-os-main/`，仅作跨分支交接；**实施须在 `main` 派生分支**（如 `fix/campaign-phase3-review-r1-r4`）。**禁止**把整个 `SEO_Growth` 合并进 `main`（产品栈不同）。  
> **非本文件范围：** Website Intelligence「Authority & GEO」三期（见 `docs/superpowers/specs/2026-12-15-phase3-authority-geo-design.md`）。

**For agentic workers:** 仅当 §8「可冻结」全部勾选后开工。按 R1→R4；TDD；禁止引入 Kafka / Temporal / Outbox / 新微服务。

---

## 0. 背景与验收分层

保留：暂缓 Outbox、数据保留、四小时滚动生成、DB 扫描补偿 + 租约/fencing/幂等。

| 层级 | 内容 | 门禁 |
| --- | --- | --- |
| **L1 可靠性与安全（必须）** | R1 人工核实（含内容同步）；R3 按动作类型的配置重校验；R4 删除/归档竞态 | 未完成 → **禁止正式验收** |
| **L2 运营与审计（核心）** | R2 Attempts 互斥统计 + 时间窗；前端 unknown | L1 通过后 |
| **L3 成本与性能（优化）** | 生成积压监控；清理索引；合规门槛 | 不阻塞 L1/L2 |

**正式验收：** L1 PASS + L2 统计夹具 PASS + 专项回归绿。  
**特别说明：** 本文是**修订规格**，不是已实现代码；`main` 上 R1–R4 代码仍待修。

---

## 1. R1 — P0：`needs_review` 禁止直接重试 + 内容同步（阻断验收）

**根因：** `_retry_one_action` 将 `failed` 与 `needs_review` 同等对待 → `pending`，破坏外部副作用未知保护。

### 1.1 决策枚举（冻结 — 七轮含 `allow_republish`）

| `decision` | Action | 关联内容（post/comment） | 后续 |
| --- | --- | --- | --- |
| `confirm_done` | `status=done`；写外部 ID / 时间 | **同事务**同步内容表 + **`publish_disposition=active_external`**（§1.1b） | 禁止再入队；对账不得改写终态 |
| `confirm_not_happened` | → `pending`（清租约） | **语义=「本次执行无外部副作用」**；见 §1.1b（**禁止**静默清空历史外部 ID）→ 通常 `republish_blocked` | 是否可再发见矩阵 |
| `still_unknown` | 保持 `needs_review` | **不改**内容发布态 / disposition | 仅追加 review 事件 |
| `allow_republish` | **不改** Action 终态要求（通常 Action 已非 needs_review，或仍 pending） | 仅当当前 disposition=`republish_blocked` → **`republish_allowed`**；须 reason + evidence | 重发门禁；见 §1.1c |

**内容字段对照（已核对 `main` 模型）：**

| 类型 | 已有列 | permalink |
| --- | --- | --- |
| `RedditPost` | `reddit_post_id`, `reddit_permalink`, `published_at` | confirm_done 写入；历史值进 review snapshot |
| `RedditComment` | `reddit_comment_id`, `published_at`, `target_thing_id`, `target_post_url` | §1.7 |
| upvote | 无内容「已发布」行 | confirm_done 靠 evidence |

### 1.1b `publish_disposition`（六/七轮 P0 — 强制契约 + 完整迁移）

**`publish_disposition` 为强制数据契约**（内容表 NOT NULL 列 + DB `CHECK`；禁止「约定字段」）：

| 枚举值 | 含义 | 允许再投递？ |
| --- | --- | --- |
| `active_external` | 平台对象仍视为存在 | **否** |
| `republish_blocked` | 旧对象状态未核实完毕 | **否** |
| `republish_allowed` | 无外部对象，或已核实允许重发 | **是**（仍须过拒稿/内容 status） |

#### 完整迁移表（七轮 P0 — 必须）

| 场景 | `publish_disposition` | 同事务还须 |
| --- | --- | --- |
| 新建内容、尚无外部对象 | `republish_allowed` | — |
| **普通发布成功回调**（拿到真实 Reddit ID） | → **`active_external`** | 写外部 ID / permalink / `published_at`；内容 status→posted |
| **`confirm_done`**（核实成功） | → **`active_external`** | Action→done；写/确认外部 ID；INSERT review；内容 status 同步 |
| 执行结果未知 / `confirm_not_happened` 且曾有外部 ID | → **`republish_blocked`** | **保留**外部 ID；写 `prior_publish_snapshot`；**禁止** `NULL` 外部列 |
| `confirm_not_happened` 且无外部 ID | → `republish_allowed` | Action→pending；snapshot 可 `{}` |
| **`allow_republish`**（独立审核） | `republish_blocked` → **`republish_allowed`** | 见 §1.1c；外部 ID **仍保留只读** |
| 仍存在已确认的平台对象（运营确认「帖还在」） | 保持 / → `active_external` | 不得误标 allowed |
| `rejected` 内容 | **不因 disposition 放行** | 发布路径继续拦拒稿 |

**同事务原子性（七轮 P0）：** `confirm_done`、发布成功回调、`allow_republish`、`confirm_not_happened` 均须在**同一事务**内更新：内容 status、外部 ID（若适用）、`publish_disposition`、review/审计事件。禁止只改 Action 不改 disposition。

**历史数据迁移（七轮）：** 不得一律「有外部 ID → blocked」。迁移脚本须区分：

| 存量判定 | 迁移后 disposition |
| --- | --- |
| 有外部 ID 且内容 status=`posted`、无未结案 needs_review | → **`active_external`**（视为已确认存在） |
| 有外部 ID 且 Action 为 needs_review / reconciling，或证据不足 | → **`republish_blocked`** |
| 无外部 ID | → `republish_allowed` |

**`confirm_not_happened` 禁止毁证：** 不得 `NULL` 已有 `reddit_post_id` / `reddit_comment_id` / `reddit_permalink` / `published_at`；清除前标识写入 **`prior_publish_snapshot` JSONB**。

**全路径门禁：** 再发仅当 `publish_disposition=republish_allowed` **且** 内容 status 合法（非 `rejected`；通常为 `approved`/`draft` 等允许发态）。下列入口 **全部**检查（禁止只在 API）：单条发布、批量、重试、Worker/claim 后执行。未通过 → 400/409 + 不写 execution `request_started_at`。

| 内容当前态 + `confirm_not_happened` | 本地态 | 外部 ID | disposition |
| --- | --- | --- | --- |
| `posted` 且有平台 ID | 待再发核实 | **保留**；进 snapshot | → **`republish_blocked`** |
| `posted` 无平台 ID | → `approved` | N/A | → `republish_allowed` |
| `failed` 有残留 ID | → `approved`/`draft` | 保留+snapshot | → `republish_blocked` |
| `rejected` | **保持 rejected** | 不改 | 不改 |
| 纯 upvote | 仅 Action→pending | N/A | N/A |

### 1.1c `allow_republish`（七轮 P0 — 正式 decision）

**纳入 DB `CHECK`：** `decision ∈ (confirm_done, confirm_not_happened, still_unknown, allow_republish)`。禁止「另约定扩展」。

| 规则 | 契约 |
| --- | --- |
| 前置 | 当前内容 `publish_disposition` **必须**为 `republish_blocked`；否则 409 `invalid_disposition_transition` |
| 权限 | 仅具备站点审核权限的用户（与 resolve-review 同级或更高） |
| 必填 | `reason` 非空；`evidence_type` +（`evidence_reference` 或 `evidence_note`） |
| 效果 | disposition → `republish_allowed`；**不**清空外部 ID；**不** UPDATE/DELETE 历史 review 行（仅 INSERT 新事件） |
| 并发 | 对内容行 `FOR UPDATE`；若已非 `republish_blocked` → **409**（不幂等静默成功，避免误以为本次放行生效） |
| 与 Action | 不要求 Action 处于 `needs_review`；可在 Action 已 pending/done 后单独放行内容再发 |

### 1.2 核实证据（冻结）

| 字段 | 说明 |
| --- | --- |
| `evidence_type` | `platform_id` / `operator_attestation` / `external_url` / `other` |
| `evidence_reference` | 可空仅当 `operator_attestation` 且 note 非空 |
| `evidence_note` | `confirm_done` / `allow_republish`：**NOT NULL**（或与 reference 二选一，字典定死一种） |

点赞：必须 `operator_attestation` + note。`allow_republish` 须可核查的旧对象处理说明。

### 1.3 `review_events` 完整字段表（四轮 P0 — 恢复并加约束）

表名：`reddit_campaign_action_review_events`。**业务 API 禁止 UPDATE/DELETE**（触发器或撤销权限）；仅 retention / 授权清除任务可删。

| 列 | 类型（建议） | NULL | 约束 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL PK | 否 | |
| `site_id` | INT FK→sites | 否 | INDEX |
| `campaign_id` | INT FK→reddit_campaigns **ON DELETE RESTRICT** | 否 | INDEX |
| `action_id` | INT FK→reddit_campaign_actions **ON DELETE RESTRICT** | 否 | INDEX |
| `actor_user_id` | INT FK→users | 否 | |
| `decision` | VARCHAR(32) | 否 | ∈ confirm_done / confirm_not_happened / still_unknown / **allow_republish** |
| `reason` | TEXT | 否 | 非空（含 allow_republish） |
| `evidence_type` | VARCHAR(32) | 是* | *confirm_done **与 allow_republish** 时否 |
| `evidence_reference` | VARCHAR(500) | 是 | 见上 |
| `evidence_note` | TEXT | 是* | *confirm_done **与 allow_republish** 时否（或 reference 二选一规则写入字典） |
| `status_before` | VARCHAR(32) | 否 | Action 状态 |
| `status_after` | VARCHAR(32) | 否 | |
| `content_kind` | VARCHAR(16) | 是 | CHECK ∈ post/comment/none |
| `content_id` | INT | 是 | **无跨表 FK**（post/comment 分表）；用 `(content_kind, content_id)` 应用层校验；可选后续 polymorphic |
| `content_status_before` / `_after` | VARCHAR(32) | 是 | |
| `prior_publish_snapshot` | JSONB | 否 | 默认 `{}`；confirm_not_happened 时含旧外部 ID 等 |
| `created_at` | TIMESTAMPTZ | 否 | DEFAULT now；INDEX |

**DB 约束补全（五轮 P1→冻结建议）：**

- `decision` / `evidence_type`：`CHECK` 枚举  
- `reason`：`CHECK (length(trim(reason)) > 0)`（禁空串）  
- `site_id` FK→sites **ON DELETE RESTRICT**（删站走受控删站流程）  
- `actor_user_id` FK→users **ON DELETE RESTRICT** 或 `SET NULL`+保留历史名快照列（二选一写入字典；推荐 RESTRICT + 禁删有核实记录的用户）  
- Append-only：触发器拒绝 UPDATE；DELETE 仅允许角色 `retention_worker` / `audit_purge_admin`

索引：`(action_id, created_at DESC)`；`(campaign_id, created_at DESC)`。  
Archive **不得** CASCADE 清本表。

### 1.3b 清理 / 硬删（五轮 P0 — 未结案永不自动清 review）+ `force_purge_audit`（六轮 P1 — 原子事务）

保留期默认：review_events **365d**；attempts 180d；终态 actions 365d。

**A. `cleanup_expired_campaign_data()`：**

1. **仅当** Action 已终态（`done`/`failed`/`skipped` 等，实现列全）**且** 对应 review `created_at` 超 365d → 才可删该 review。  
2. **`needs_review` / `reconciling` / `pending` / `executing` 等未结案 Action 的 review_events：永不自动删除**（即使 created_at 很旧）。  
3. 再删到期 attempts；再删到期终态 actions（仍受 RESTRICT：有未删 review 则 skip action + metric）。  

**B. Hard Delete（无 force）：** 有任意 review → **409** `audit_retained`；不得静默删审计。  

**C. `force_purge_audit`（管理员硬删带审计清除）— 单事务，任一步失败整单回滚：**

| 步序 | 动作 | 失败时 |
| --- | --- | --- |
| 1 | 校验调用者管理员身份与站点权限 | abort |
| 2 | 校验必填清除 `reason`（非空 trim） | abort |
| 3 | **先**写入 **site 级**审计事件（见下「无 FK 快照」） | abort（此时尚未删业务行） |
| 4 | 删除该 Campaign 下指定 / 全部 `review_events` | rollback（含步骤 3） |
| 5 | 删除 Campaign（及级联允许的子行；锁序仍 Campaign→…） | rollback |
| 6 | commit | — |

**Site 级审计与 Campaign 引用（七轮 P0 — 禁止 FK 两难）：**

site 审计表 **不得**对 `reddit_campaigns.id` 使用会阻断删除或连带删审计的 FK。

| 列 | 规则 |
| --- | --- |
| `site_id` | FK→sites（可 RESTRICT） |
| `actor_user_id` | FK→users（策略同 review） |
| `event_type` | 如 `campaign_force_purge` |
| `campaign_id_snapshot` | **普通不可变 INT/BIGINT，无 FK**；写入被删 Campaign 的 id |
| `campaign_label_snapshot` | 可选：名称等只读快照 |
| `reason` / `review_deleted_count` / `created_at` | 必填审计载荷 |

可选替代：`campaign_id FK ON DELETE SET NULL` **且**同时存 `campaign_id_snapshot`（不可变）。**禁止** `ON DELETE RESTRICT`（删 Campaign 失败）与 `ON DELETE CASCADE`（审计被一并删）。

**禁止：** 先删后补审计；审计成功但清除失败却对外 200；跨连接分步无事务。测试：中途失败 → 回滚；成功后 site 审计仍在且 `campaign_id_snapshot` 可查。

### 1.4 并发与事务

- 核实 + 内容 + review INSERT 同事务；锁序见 §4.3  
- Action：`WHERE status='needs_review'`；0 行 → 409  
- 旧 retry / 批量：needs_review → 400 / skip

### 1.7 Comment permalink 派生（五轮 P1）

不新增 DB 列。`normalize_post_url(url)` **冻结行为**（夹具测真实 Reddit URL）：

1. 只接受 `http(s)://(www.)reddit.com/...` 与 `redd.it` 短链（短链先解析/展开规则写入常量；无法展开则不可完整链接）。  
2. 去掉 query/fragment。  
3. 去掉末尾多余 `/`（保留路径段）。  
4. 输出规范形如 `https://www.reddit.com/r/{sub}/comments/{post_id}/...` **不含** comment 段。  
5. 再拼 `/{reddit_comment_id}/`（comment 为裸 id 或 `t1_` 前缀时统一去前缀再拼）。  

回退：`target_thing_id` 可解析 → 模板 URL；否则 `t1_{id}` + UI「链接不完整」。禁止无父帖上下文只拼 comment_id。

### 1.5 文件清单

| 文件 | 改动 |
| --- | --- |
| `backend/app/api/v1/reddit.py` | resolve-review；禁 needs_review 直重试 |
| `backend/app/services/reddit_campaign.py` | 内容同步 + evidence |
| `backend/app/models/reddit.py` + Alembic | review_events；`publish_disposition` CHECK；ON DELETE RESTRICT |
| `backend/app/schemas/reddit.py` | evidence_*；disposition 枚举 |
| `frontend/src/components/RedditCampaigns.vue` | 核实 UI；upvote 强制 note |

### 1.6 测试（P0）

| 用例 | 预期 |
| --- | --- |
| `test_needs_review_retry_rejected` | 400 |
| `test_confirm_done_requires_evidence` | 缺 evidence → 422 |
| `test_confirm_done_syncs_post` | post + review |
| `test_confirm_done_comment_derived_permalink` | 无 permalink 列亦可 |
| `test_upvote_confirm_needs_attestation` | 422 without note |
| `test_concurrent_resolve_second_409` | 409 |
| `test_batch_retry_skips_needs_review` | skip |
| `test_publish_disposition_required_enum` | 非法/空 → 约束失败 |
| `test_confirm_done_sets_active_external` | disposition=active_external |
| `test_confirm_not_happened_defaults_republish_blocked` | 有外部 ID → blocked |
| `test_worker_skips_republish_blocked` | Worker/重试不发 |
| `test_allow_republish_requires_blocked_and_evidence` | 正式 decision；409 若非 blocked |
| `test_migration_posted_with_id_is_active_external` | 存量迁移区分 |

---

## 2. R2 — P1：Attempts 统计互斥口径

**根因：** `error_code IS NULL` 把 `request_pending` 计成成功；二轮指出 `responded + responded_at IS NULL` 仍可能虚高。

### 2.1 互斥分类（冻结）

```sql
-- succeeded
request_state = 'responded'
AND responded_at IS NOT NULL
AND error_code IS NULL

-- errored
request_state = 'responded'
AND responded_at IS NOT NULL
AND error_code IS NOT NULL

-- unknown（其余全部）
ELSE
```

约束：`succeeded + errored + unknown = total`（按 phase×attempt_no 桶内）。  
**成功率分母** = succeeded + errored（**不含** unknown）。  
**Worker 统计**必须用同一口径（不得对 worker 仍用「凡 error_code 空即成功」）。

### 2.2 时间窗（三轮冻结 — 对照模型无 `requested_at`）

Attempts 实际字段：`created_at`、`request_started_at`、`responded_at`。

| 项 | 冻结值 |
| --- | --- |
| 统计时间维度 | **`created_at`** |
| `from` | **包含** |
| `to` | **不包含** |
| 时区 | **UTC** |
| 非法区间 | `from >= to` → 422 |

Worker 统计与 breakdown **同一时间口径**。  
前端提示：Attempts 默认保留 **180 天**，统计未必覆盖 Campaign 全生命周期。

### 2.3 API / 前端

| 文件 | 改动 |
| --- | --- |
| `campaign_attempt_stats` | 三分类 + `from`/`to` on `created_at` |
| schemas / UI | `unknown`；保留期提示 |

### 2.4 测试

| 用例 | 预期 |
| --- | --- |
| `test_pending_not_success` | unknown≥1, succeeded=0 |
| `test_responded_null_timestamp_is_unknown` | unknown |
| `test_success_rate_excludes_unknown` | 分母正确 |
| `test_worker_stats_same_taxonomy` | 同口径 |
| `test_stats_time_window_half_open_utc` | from 含、to 不含、UTC |

---

## 3. R3 — P1：配置重校验按动作类型（**勿复用发帖社区当评论白名单**）

**二轮关键发现（已核对 `backend/app/models/reddit.py`）：**

```text
# 发帖目标社区（不含 r/ 前缀）；评论/点赞目标自动发现
subreddits: ...
```

因此 **禁止**实施：

```python
if comment.subreddit not in campaign.subreddits:
    return False, "config_subreddit_removed"
```

否则合法自动发现评论会被误杀。

### 3.1 影响分级表（冻结目标）

| 动作类型 | 配置变更时校验什么 |
| --- | --- |
| **post** | 原计划社区是否仍在 `campaign.subreddits`；**空列表 = 无合法发帖社区 → 拒绝**（`config_subreddit_empty`） |
| **comment** | **不**对照 `subreddits`。校验：账号仍在 `account_ids`；若存在独立评论策略/发现规则快照则对照快照；否则仅账号移除类失效 + 文档化「评论社区白名单 v1 未建模」 |
| **upvote_*** | 账号仍在池内；目标仍符合点赞策略/权限快照（对照现有 risk/策略字段；缺则至少账号校验） |

### 3.2 实施策略（两步，避免假完整）

**R3-A（本修订必须）：**

1. 修正 `revalidate_action_config`：**删除**任何「comment.subreddit ∈ campaign.subreddits」逻辑（若已写入草稿/分支）。  
2. post 路径保留社区校验 + 空列表语义。  
3. comment：仅 `config_account_removed`（及已有非社区类规则）；在 `limitations`/日志标明「评论目标社区不由 subreddits 门控」。  
4. 单测：自动发现评论在 subreddits 变更后 **不得**仅因社区不在发帖列表而 skipped。

**R3-B（独立能力，勿假装 R3-A 已解决全部配置变化）：**

- 在 action / `generation_context` 固化评论发现策略快照（发现源、关键词、排除社区等——对照现有发现代码字段）。  
- `revalidate` 对照快照，**永不**对照 `campaign.subreddits`。

**产品决策（三轮 — 实施前 §8 必须勾选其一）：**

| 选项 | 无快照 + 发现相关配置已变 | 本修订默认（若未签字则阻塞 R3-B 开工，不影响 R3-A） |
| --- | --- | --- |
| **B1** | `skipped` + `config_comment_policy_unspecified` | **推荐默认** |
| **B2** | 账号仍有效则 **继续执行**（仅记 warning 审计） | 须产品书面接受风险 |

R3-A 验收 **不依赖** R3-B；文档与 PR 不得声称「评论配置变更已完整处理」除非 R3-B + 决策已交付。

### 3.3 文件 / 测试

| 文件 | 改动 |
| --- | --- |
| `backend/app/services/reddit_campaign.py` | 按 3.1/3.2 重写 `revalidate_action_config` |
| 模型/迁移 | 仅 R3-B 需要策略快照列或 JSON 键契约 |

| 用例 | 预期 |
| --- | --- |
| `test_post_subreddit_removed` | post 失效 |
| `test_comment_not_gated_by_post_subreddits` | subreddits 收缩 **不**单独取消发现评论 |
| `test_comment_account_removed` | 账号移出 → 失效 |
| `test_empty_post_subreddits_rejects_post` | 空列表拒发帖 |

---

## 4. R4 — P0：归档/删除 + 全路径锁协议（三轮）

### 4.1 未结案集合

`pending`, `executing`, `reconciling`, `needs_review`，及 `queued`/`generating` 等（实现列全）。  
`failed` 可重试 → 硬删文案必须提示。

### 4.2 API 分离

| 操作 | 行为 | HTTP |
| --- | --- | --- |
| Pause | 停领；在途对账 | 200 |
| Cancel | 未发出→skipped；已发出→核实 | 200+计数 |
| **Archive** | 永久停规划；保留历史；可仍有未结案 | **200** + `open_action_counts` |
| **Hard Delete** | 仅未结案=0 且确认放弃保留期审计 | 未结案>0 → **409** |

### 4.3 统一锁顺序 + Campaign-centric claim（五轮 P0）+ 批量边界（六轮）+ 公平调度（七轮 P1）

**全局顺序（禁止反转）：`Campaign → Action → Attempt`。**

**禁止**现行 `claim_due_actions_batch` 式：先 `SELECT ... FROM actions FOR UPDATE SKIP LOCKED` 再锁 Campaign。

**冻结：Campaign-centric claim（可编码）：**

1. **不加锁**查询候选 Campaign — **不得** `FOR UPDATE` Action。  
2. **公平性（七轮）：排序与截断顺序固定为「先公平排序，再 LIMIT」**，禁止先随意截断再按 id 排序（否则小 id 长期饥饿）。推荐 SQL 意图：

```text
SELECT campaign_id
FROM due_actions_view   -- 或等价 JOIN
GROUP BY campaign_id
ORDER BY
  MIN(due_at) ASC,                          -- 最早到期优先
  COALESCE(MAX(last_successful_claim_at), '-infinity') ASC,  -- 最久未领优先
  campaign_id ASC                           -- 死锁：最终全 Worker 同序
LIMIT :claim_max_campaigns   -- 默认 16
```

可选：站点级轮转游标 `claim_cursor_campaign_id`（claim 成功后推进），与上式组合时仍须在 LIMIT 前排序。  
3. 对排序后的每个 id：**开启独立事务**；`SET LOCAL lock_timeout = '2s'`（或等价）；`SELECT campaign WHERE id=? FOR UPDATE`。  
4. **`lock_timeout` 语义（七轮）：** PG 超时会使**当前事务失败**。必须：`ROLLBACK`（或等价结束失败事务）→ 记 `campaign_lock_timeout` → **再 `BEGIN` 处理下一个 Campaign**。**禁止**在已失败事务中继续发 SQL。  
5. 若 `archived_at` 非空或 `accepting_new_work=false` → 跳过并记 `campaign_not_accepting`（本事务可空 commit/rollback）。  
6. 再 `SELECT actions ... WHERE campaign_id=? AND <due谓词> FOR UPDATE SKIP LOCKED`；本 Campaign ≤ `claim_max_actions_per_campaign`；整批累计 ≤ `claim_max_actions`（默认 **64**）。  
7. 写 Attempt + 租约；执行前检 `publish_disposition` **与** 合法内容 status（§1.1b）。  
8. **每 Campaign 一事务 commit**（推荐默认）；再处理下一个。

**失败隔离：** 单 Campaign 失败只回滚该事务；不影响已 commit 的其他 Campaign。

**长时间饥饿：** 连续 N 次被跳过 → metric；另加测试 `test_claim_fairness_no_starvation`（大 id Campaign 在持续 due 下终被领到）。

| 其他路径 | 协议 |
| --- | --- |
| 创建 Action | 先 `FOR UPDATE` Campaign → INSERT Action |
| `_claim_generate` / `_claim_execute` | 先锁所属 Campaign → 再条件 UPDATE Action |
| Archive / Hard delete | 先锁 Campaign；Hard delete / force_purge 见 §1.3b |

**PG 并发套件：** 双 Worker 同序；部分持锁 + timeout 回滚再开事务；claim×archive；无先锁 Action；公平性/饥饿。

### 4.4 `request_started_at` 判定对象（四轮 P0）

字段在 **`RedditCampaignActionAttempt`**，**不在** Action。

**Cancel unsent / 「未发出可安全 skipped」当且仅当：**

1. 取该 Action 下 `phase='execution'` 的 attempts；  
2. **不存在**任一 execution attempt 满足 `request_started_at IS NOT NULL`；  
3. generation 阶段的 AI 请求 **不算**「已发往 Reddit」——有 `phase='generation'` 且 in-flight 时：允许 generation **完成落库**，但 **禁止**进入 execution；归档后迟到的 generation worker：提交前再读 Campaign，若已 archive → 结果可落内容/generation_status，**不得**把 Action 领去执行或清掉 needs_review。

伪代码意图：

```text
def is_execution_unsent(action):
    return not exists(
      attempts where action_id=action.id
      and phase='execution'
      and request_started_at is not null
    )
```

### 4.5 归档后清零

- `is_execution_unsent` → `skipped(campaign_archived)`  
- 已有 execution `request_started_at` / reconciling / needs_review → 人工核实  
- Hard delete 可能长期 409（刻意）

### 4.6 测试

含：`test_lock_order_claim_locks_campaign_first` · `test_claim_batch_limits_and_per_campaign_commit` · `test_claim_lock_timeout_rolls_back_then_next` · `test_claim_fairness_no_starvation` · `test_dual_worker_same_campaign_set` · `test_confirm_done_sets_active_external` · `test_publish_success_sets_active_external` · `test_allow_republish_decision_enum` · `test_publish_disposition_blocks_worker_and_retry` · `test_force_purge_audit_keeps_site_audit_snapshot` · `test_cancel_unsent_ignores_generation_only_requests` · `test_late_generation_after_archive_no_execute` · PG 并发套件

---

## 5. 建议保留

暂缓 Outbox；保留策略；滚动生成 240；DB 扫描重投。

## 6. L3 / 合规

积压监控；索引 EXPLAIN；平台合规门槛；不以规避检测为验收目标。

## 7. 执行顺序

```text
0. §8 全勾选
1. main → fix/campaign-phase3-review-r1-r4
2. R1 → R2 → R3-A → R4（含 PG 并发）→ R3-B（若 B1/B2 已签）
3. 回归 + 重构最终方案短补丁
```

**项目隔离：** 本文件 = 项目 A（Reddit Reliability）。Authority & GEO = 项目 B，另任务。

## 8. 可冻结检查（七轮 — 开工前）

- [ ] R1：字段表 + CHECK/append-only/prior_publish_snapshot  
- [ ] R1：§1.1b **disposition 完整迁移**（含 confirm_done / 发布成功 → `active_external`）  
- [ ] R1：§1.1c **`allow_republish` 在 decision CHECK 内**  
- [ ] R1：§1.3b **未结案永不自动清 review**  
- [ ] R1：§1.3b **force_purge：`campaign_id_snapshot` 无阻断/级联 FK**  
- [ ] R2 / R3  
- [ ] R4：claim **LIMIT 前公平排序** + lock_timeout **先 ROLLBACK 再下一事务**  
- [ ] R4：request_started_at = execution only  
- [ ] PG 并发矩阵（含公平性/饥饿）  
- [ ] 分支基于 **main**  

**未全勾选 → 禁止大规模自动开发。v1.6 仍非冻结版。**

## 9. 验收表（PR）

| ID | 项 |
| --- | --- |
| R1 | disposition 迁移/allow_republish/force_purge 快照审计/证据/permalink |
| R2 | 统计口径+时间窗 |
| R3 | 评论不被误杀 |
| R4 | 锁序+公平 claim+cancel unsent+PG 并发 |
| T | 全绿 |

## 10. 评审映射

| 轮次 | 要点 | 本节 |
| --- | --- | --- |
| 六轮 | disposition 强制 | §1.1b |
| 七轮 | confirm_done 未改 disposition | §1.1b 迁移表 |
| 七轮 | allow_republish 未进 CHECK | §1.1 / §1.1c |
| 七轮 | force_purge FK 两难 | §1.3b C 快照 |
| 七轮 | claim 截断后排序不公 | §4.3 公平 |
| 七轮 | 9.0/10 勿冻 | §8 |

## 11. 任务卡（§8 全勾后）

> **main** 按 **v1.6**：disposition 完整迁移；`allow_republish`；claim 公平+timeout 回滚；force_purge 无 FK 快照；未结案 review 不自动清。TDD+PG。与 GEO 分任务。
