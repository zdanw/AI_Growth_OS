# Reddit Campaign 第三期修订开发文档（评审落地）

> **Version:** v1.5（2026-12-15）——六轮：`publish_disposition` **强制**数据契约；Campaign claim 批量锁/提交边界；`force_purge_audit` 原子事务六步。仍为草案，§8 未齐勿开工。  
> （v1.4：Campaign-centric claim；保留外部 ID；未结案 review 永不自动清。）  

> **评审状态：** **8.7/10，不冻结** — §8 全勾选前禁止开工；`main` 仍无业务实现；提交性质仍为文档。  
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

### 1.1 决策枚举（冻结）

| `decision` | Action | 关联内容（post/comment） | 后续 |
| --- | --- | --- | --- |
| `confirm_done` | `status=done`；写外部 ID / 时间 | **同事务**同步内容表（见下） | 禁止再入队；对账不得改写终态 |
| `confirm_not_happened` | → `pending`（清租约） | **语义=「本次执行无外部副作用」**；见 §1.1b（**禁止**静默清空历史外部 ID） | 是否可再发见矩阵 |
| `still_unknown` | 保持 `needs_review` | **不改**内容发布态 | 仅追加 review 事件 |

**内容字段对照（已核对 `main` 模型）：**

| 类型 | 已有列 | permalink |
| --- | --- | --- |
| `RedditPost` | `reddit_post_id`, `reddit_permalink`, `published_at` | confirm_done 写入；历史值进 review snapshot |
| `RedditComment` | `reddit_comment_id`, `published_at`, `target_thing_id`, `target_post_url` | §1.7 |
| upvote | 无内容「已发布」行 | confirm_done 靠 evidence |

### 1.1b `confirm_not_happened`（五轮 P0 — 禁止毁证）+ `publish_disposition`（六轮 P0 — 强制契约）

**核心含义：** 确认**当前这次**执行没有产生（或不应计为）外部副作用。  
**不是：** 抹掉历史上曾经记录过的平台对象；**不是：** 自动授权再次投递。

**禁止：** 直接 `NULL` 掉已有的 `reddit_post_id` / `reddit_comment_id` / `reddit_permalink` / `published_at`。

**必须：**

1. 将清除前的外部标识完整写入本条 review 事件的 **`prior_publish_snapshot` JSONB**（至少含 id、permalink、published_at、content_status、`publish_disposition`）。  
2. **`publish_disposition` 为强制数据契约**（内容表 NOT NULL 列 + DB `CHECK`；禁止「约定字段」或仅文档约定）：

| 枚举值 | 含义 |
| --- | --- |
| `active_external` | 平台对象仍视为存在；禁止再投递同一内容 |
| `republish_blocked` | 旧对象状态未核实完毕；**禁止**重新投递 |
| `republish_allowed` | 已完成独立核实；**允许**重新投递 |

**迁移 / 默认规则：**

- 有历史非空外部 ID 的内容：默认 / `confirm_not_happened` 后 → **`republish_blocked`**（不得静默变 `republish_allowed`）。  
- 仅 **独立审核动作**（新 review 事件，decision 另枚举或扩展为 `allow_republish`，须 reason + evidence）可将 `republish_blocked` → `republish_allowed`。  
- 无外部 ID 的误标成功：可按矩阵回 `approved`/`draft`；`publish_disposition` 保持不适用语义时仍写入显式值（实现字典定：无历史 ID 可用 `republish_allowed` 表示「无外部对象可发」）。  
- **`rejected` 内容：** Action 可回 `pending`，发布路径 **必须**继续拦拒稿；不得因 Action pending 或 disposition 绕过拒稿门禁。

**全路径门禁（六轮 P0）：** 下列入口 **全部**必须读 `publish_disposition` 并拒绝非 `republish_allowed`（及非拒稿）的再发；**禁止只在 API 层检查**：

- 单条发布 API、批量任务、重试入口、Worker / claim 后执行、任何「跳过 UI 直达执行」路径。  
- 未通过 → 400/409（契约定码）+ 不写 execution `request_started_at`。

3. 若曾存在非空外部 ID：内容 **不得**直接回到「可无脑再发」。  
4. 无外部 ID 的误标成功：可按矩阵回到 `approved`/`draft`，仍写 snapshot（可为空对象）。

| 内容当前态 | 允许的本地态变化 | 外部 ID 列 | `publish_disposition` |
| --- | --- | --- | --- |
| `posted` 且有平台 ID | 本地可标记待再发核实 | **保留**；进 snapshot | → **`republish_blocked`** |
| `posted` 无平台 ID | → `approved` | N/A | → `republish_allowed`（无外部对象） |
| `failed` | → `approved`/`draft` | 若有残留 ID → 保留+snapshot | 有 ID → `republish_blocked` |
| `approved` / 审核中 | 保持；Action→pending | 不改 | 不改 |
| `rejected` | **保持 rejected** | 不改 | 不改；仍受拒稿门禁 |
| 纯 upvote | 仅 Action→pending | N/A | N/A |

### 1.2 核实证据（冻结）

| 字段 | 说明 |
| --- | --- |
| `evidence_type` | `platform_id` / `operator_attestation` / `external_url` / `other` |
| `evidence_reference` | 可空仅当 `operator_attestation` 且 note 非空 |
| `evidence_note` | `confirm_done` **NOT NULL** |

点赞：必须 `operator_attestation` + note。

### 1.3 `review_events` 完整字段表（四轮 P0 — 恢复并加约束）

表名：`reddit_campaign_action_review_events`。**业务 API 禁止 UPDATE/DELETE**（触发器或撤销权限）；仅 retention / 授权清除任务可删。

| 列 | 类型（建议） | NULL | 约束 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL PK | 否 | |
| `site_id` | INT FK→sites | 否 | INDEX |
| `campaign_id` | INT FK→reddit_campaigns **ON DELETE RESTRICT** | 否 | INDEX |
| `action_id` | INT FK→reddit_campaign_actions **ON DELETE RESTRICT** | 否 | INDEX |
| `actor_user_id` | INT FK→users | 否 | |
| `decision` | VARCHAR(32) | 否 | ∈ confirm_done / confirm_not_happened / still_unknown |
| `reason` | TEXT | 否 | 非空 |
| `evidence_type` | VARCHAR(32) | 是* | *confirm_done 时否 |
| `evidence_reference` | VARCHAR(500) | 是 | 见上 |
| `evidence_note` | TEXT | 是* | *confirm_done 时否 |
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
| 3 | **先**写入 site 级审计事件（含 actor、campaign_id、reason、拟删 review 计数） | abort（此时尚未删业务行） |
| 4 | 删除该 Campaign 下指定 / 全部 `review_events` | rollback（含步骤 3） |
| 5 | 删除 Campaign（及级联允许的子行；锁序仍 Campaign→…） | rollback |
| 6 | commit | — |

**禁止：** 先删后补审计；审计成功但清除失败却对外 200；跨连接分步无事务。测试：中途注入失败 → 审计行与 review/campaign 均不残留半成品。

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
| `test_confirm_not_happened_defaults_republish_blocked` | 有外部 ID → blocked |
| `test_worker_skips_republish_blocked` | Worker/重试不发 |
| `test_only_allow_republish_review_sets_allowed` | 独立审核才放行 |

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

### 4.3 统一锁顺序 + Campaign-centric claim（五轮 P0）+ 批量边界（六轮 P1）

**全局顺序（禁止反转）：`Campaign → Action → Attempt`。**

**禁止**现行 `claim_due_actions_batch` 式：先 `SELECT ... FROM actions FOR UPDATE SKIP LOCKED` 再锁 Campaign。

**冻结：Campaign-centric claim（可编码）：**

1. **不加锁**查询候选：`SELECT DISTINCT campaign_id`（及可选 action 过滤条件）— **不得** `FOR UPDATE` Action；候选集 **硬上限** `claim_max_campaigns`（建议默认 **16**，可配置，写入运维契约）。  
2. 将 `campaign_id` **升序**排序（全 Worker 同一顺序，防死锁）。  
3. 对每个 id：`SELECT campaign WHERE id=? FOR UPDATE`；**锁等待超时** `claim_campaign_lock_timeout`（建议 **2s**；超时 → 记 skip 原因 `campaign_lock_timeout`，**继续下一个** Campaign，不失败整批）。若 `archived_at` 非空或 `accepting_new_work=false` → 跳过并记 `campaign_not_accepting`。  
4. 再 `SELECT actions ... WHERE campaign_id=? AND <due谓词> FOR UPDATE SKIP LOCKED`，本 Campaign 领取数受 `claim_max_actions_per_campaign` 约束；整批累计 Action ≤ `claim_max_actions`（建议默认 **64**）。  
5. 写 Attempt（request_pending）+ 更新 Action 租约；执行前再检 `publish_disposition`（§1.1b）。  
6. **提交边界：** 默认 **每 Campaign 一事务 commit**（释放该 Campaign 锁后再处理下一个），避免单事务长时间持有大量 Campaign 锁。若实现选择「多 Campaign 一批 commit」，则单批 Campaign 数仍 ≤ `claim_max_campaigns`，且文档/矩阵须单测证明锁持有时间可接受——**推荐默认 per-campaign commit**。

**失败隔离：** 单个 Campaign 领取/写入失败（超时、约束、瞬时错误）→ 回滚**该** Campaign 事务；**不影响**已成功 commit 的其他 Campaign；记 metric / `claim_skip_reason`。

**长时间无法领取：** 连续 N 次（建议 5）因锁超时或 not_accepting 被跳过的 Campaign → 写可观测事件（日志+metric 标签 `campaign_id`/`reason`）；不自动改 Campaign 状态。

| 其他路径 | 协议 |
| --- | --- |
| 创建 Action | 先 `FOR UPDATE` Campaign → INSERT Action |
| `_claim_generate` / `_claim_execute` | 先锁所属 Campaign → 再条件 UPDATE Action |
| Archive / Hard delete | 先锁 Campaign；Hard delete / force_purge 见 §1.3b |

**PG 并发套件（六轮必含）：**

- 两 Worker 查到**相同** Campaign 集合、锁顺序相同；一方已持部分 Campaign 锁时另一方超时跳过 / 不双领同一 Action。  
- claim × claim；claim × archive；证明无「先锁 Action 再锁 Campaign」。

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

含：`test_lock_order_claim_locks_campaign_first` · `test_claim_batch_limits_and_per_campaign_commit` · `test_claim_lock_timeout_skips_other_campaigns` · `test_dual_worker_same_campaign_set` · `test_publish_disposition_blocks_worker_and_retry` · `test_force_purge_audit_atomic_rollback` · `test_cancel_unsent_ignores_generation_only_requests` · `test_late_generation_after_archive_no_execute` · PG 并发套件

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

## 8. 可冻结检查（六轮 — 开工前）

- [ ] R1：字段表 + CHECK/append-only/prior_publish_snapshot  
- [ ] R1：§1.1b **不清除**外部 ID  
- [ ] R1：§1.1b **`publish_disposition` 强制枚举 + 全路径门禁**（API/批量/重试/Worker）  
- [ ] R1：§1.3b **未结案永不自动清 review**  
- [ ] R1：§1.3b **`force_purge_audit` 六步原子事务**  
- [ ] R2 / R3  
- [ ] R4：Campaign-centric claim + **批量上限 / 锁超时 / per-campaign commit / 失败隔离**  
- [ ] R4：request_started_at = execution only  
- [ ] PG 并发矩阵（含双 Worker 同 Campaign 集、部分持锁）  
- [ ] 分支基于 **main**  

**未全勾选 → 禁止大规模自动开发。v1.5 仍非冻结版。**

## 9. 验收表（PR）

| ID | 项 |
| --- | --- |
| R1 | 字段表/disposition 契约/清理事务/证据/矩阵/permalink |
| R2 | 统计口径+时间窗 |
| R3 | 评论不被误杀 |
| R4 | 锁序+claim 边界+cancel unsent+PG 并发 |
| T | 全绿 |

## 10. 评审映射

| 轮次 | 要点 | 本节 |
| --- | --- | --- |
| 五轮 | claim 先锁 Action | §4.3 Campaign-centric |
| 五轮 | 清外部 ID 毁证 | §1.1b |
| 五轮 | 未结案 review 被清 | §1.3b |
| 六轮 | disposition 仅建议字段 | §1.1b 强制契约 |
| 六轮 | claim 批量无上限 | §4.3 边界 |
| 六轮 | force_purge 无原子保证 | §1.3b C |
| 六轮 | 8.85/10 勿冻 | §8 |

## 11. 任务卡（§8 全勾后）

> **main** 按 **v1.5**：`publish_disposition` 强制；Campaign-centric claim + 批量边界；confirm_not_happened 保留外部 ID；force_purge 原子；未结案 review 不自动清。TDD+PG。与 GEO 分任务。
