# Reddit Campaign 第三期修订开发文档（评审落地）

> **Version:** v1.3（2026-12-15）——四轮：恢复 review_events **完整字段表**；RESTRICT↔清理/硬删生命周期；锁序 **Campaign→Action→Attempt**；`request_started_at` 按 execution attempt 定义；permalink / confirm_not_happened 矩阵。  
> **评审状态：** **8.6/10，仍需补充后冻结** — §8 全勾选前 **禁止**开工；`main` 仍无业务实现。  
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
| `confirm_not_happened` | → `pending`（清租约） | 不得假装已发布；误标成功须回退 | 可被 tick 领取 |
| `still_unknown` | 保持 `needs_review` | **不改**内容发布态 | 仅追加 review 事件 |

**内容字段对照（已核对 `main` 模型，实现勿臆造）：**

| 类型 | 已有列 | 本修订对 permalink |
| --- | --- | --- |
| `RedditPost` | `reddit_post_id`, `reddit_permalink`, `published_at` | 直接写入 |
| `RedditComment` | `reddit_comment_id`, `published_at`, `target_thing_id`, `target_post_url`；**无** permalink 列 | 见 §1.7 派生规则（须可测） |
| upvote | 无对称「已发布」内容行 | `confirm_done` 必须 evidence；不得凭目标帖存在推断 |

### 1.1b `confirm_not_happened` 内容状态矩阵（四轮 P1→P0 建议）

同事务内按内容当前状态迁移（实现对照真实枚举微调，但不得留「须回退」空话）：

| 内容当前状态（示意） | 动作 | 结果内容状态 |
| --- | --- | --- |
| `posted` / 已标成功 | 清除平台 ID/permalink/`published_at`（置空） | → `approved`（可再发）或站点既有「待发布」等价态 |
| `failed` | 保持失败诊断可查 | → `approved` 或 `draft`（允许重新入队生成/发布） |
| `approved` / `pending_review` | 不伪造成功 | 保持；Action→pending |
| `rejected` | 不自动复活 | 保持 rejected；Action 可 pending 但发布前仍受拒稿门禁 |
| 无关联内容（纯 upvote） | N/A | 仅 Action→pending |

矩阵终值写入服务常量测试夹具；与 `confirm_done` 对称测。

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
| `content_kind` | VARCHAR(16) | 是 | `post`/`comment`/`none` |
| `content_id` | INT | 是 | |
| `content_status_before` | VARCHAR(32) | 是 | |
| `content_status_after` | VARCHAR(32) | 是 | |
| `created_at` | TIMESTAMPTZ | 否 | DEFAULT now；INDEX |

索引：`(action_id, created_at DESC)`；`(campaign_id, created_at DESC)`。  
Archive **不得** CASCADE 清本表。

### 1.3b RESTRICT ↔ 清理 / 硬删生命周期（四轮 P0 — 可执行顺序）

保留期默认：**review_events = 365d**；**attempts = 180d**；**终态 actions = 365d**（与现有清理对齐处写入常量）。

**A. `cleanup_expired_campaign_data()` 顺序（冻结）：**

1. 删除 **已到期** 的 `review_events`（`created_at < now-365d`）。  
2. 删除已到期 attempts。  
3. 删除已到期终态 actions（此时无未到期 review 挡住 RESTRICT）。  
4. **若** action 仍有未到期 review → **跳过该 action**（记 metrics `cleanup_skipped_audit_retained`），不得报错整批失败。

**B. Hard Delete Campaign：**

1. 未结案 > 0 → 409 `open_actions`。  
2. 存在 **任意** review_events（无论是否到期）→ **默认 409 `audit_retained`**，body 含 count + 最早/最晚 `created_at`。  
3. **例外：** 显式二次确认 API `force_purge_audit=true` + 管理员角色 + 再写一条 **site 级** 审计「授权清除核实记录」后，**先删**该 campaign 下全部 review_events，再删 campaign（仍 RESTRICT 语义：清除是显式步骤，不是 CASCADE）。

**C. 人工提前清除审计：** 仅管理员；独立端点；必填 reason；只删指定 campaign/action 的 review_events；留 site 审计。

### 1.4 并发与事务

- 核实 + 内容 + review INSERT 同事务；锁序见 §4.3  
- Action：`WHERE status='needs_review'`；0 行 → 409  
- 旧 retry / 批量：needs_review → 400 / skip

### 1.7 Comment permalink 派生（四轮 P1）

不新增 DB 列。展示/写入 review `evidence_reference` 时：

```text
优先：若 target_post_url 非空 → f"{normalize_post_url(target_post_url)}/{reddit_comment_id}/"
否则：若 target_thing_id 可解析为帖 → 官方 reddit 评论 URL 模板（常量）+ comment_id
否则：仅存 `t1_{reddit_comment_id}` 形式引用，UI 标「链接不完整」
```

单测覆盖三种输入；禁止「只拼 comment_id」无父帖上下文。

### 1.5 文件清单

| 文件 | 改动 |
| --- | --- |
| `backend/app/api/v1/reddit.py` | resolve-review；禁 needs_review 直重试 |
| `backend/app/services/reddit_campaign.py` | 内容同步 + evidence |
| `backend/app/models/reddit.py` + Alembic | review_events；ON DELETE RESTRICT |
| `backend/app/schemas/reddit.py` | evidence_* |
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

### 4.3 统一锁顺序（四轮 P0 — 可编码）

**全局顺序（禁止反转）：`Campaign 行 → Action 行 → Attempt 行`。**

对照现状缺口（`main`）：`_create_campaign_post/comment` 未先锁 Campaign；`claim_due_actions_batch` 先 `FOR UPDATE SKIP LOCKED` Action；`_claim_generate/_claim_execute` 只改 Action —— 实施必须改齐。

| 路径 | 协议 |
| --- | --- |
| 创建 Action（post/comment/upvote 骨架） | `SELECT campaign FOR UPDATE` → 校验 `archived_at IS NULL` 且 accepting → INSERT action |
| Tick / 规划 | 同上；或 `UPDATE campaign SET … WHERE id=? AND archived_at IS NULL` 影响行校验后再规划 |
| **批量领取** `claim_due_actions_batch` | **先**按待领 action 所属 `campaign_id` **去重后逐个** `FOR UPDATE` Campaign（archived 则跳过该批 campaign 的 actions）→ 再对该 campaign 下 actions `FOR UPDATE SKIP LOCKED` |
| `_claim_generate` / `_claim_execute` | 事务内：锁 Campaign（同序）→ 校验未归档 → 再条件 UPDATE Action 租约 |
| Archive / Hard delete | `FOR UPDATE` Campaign → …；Hard delete 另见 §1.3b |

禁止：Worker 先锁 Action 再锁 Campaign（死锁风险）。

Hard delete：open=0；无未清 audit → 409 `audit_retained`（§1.3b）。  
PG 双事务测：tick vs archive；tick vs hard-delete；claim vs archive。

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

含：`test_lock_order_claim_locks_campaign_first` · `test_cancel_unsent_ignores_generation_only_requests` · `test_late_generation_after_archive_no_execute` · PG 并发套件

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

## 8. 可冻结检查（四轮 — 开工前）

- [ ] R1：§1.3 **完整字段表** + 类型/NULL/FK/索引写入迁移草案或字典  
- [ ] R1：§1.3b 清理顺序 + hard delete `audit_retained` + 授权清除  
- [ ] R1：§1.1b confirm_not_happened 矩阵 + §1.7 permalink  
- [ ] R2：created_at 半开 UTC  
- [ ] R3-A / R3-B B1|B2  
- [ ] R4：API 分离  
- [ ] R4：锁序 Campaign→Action→Attempt；batch claim 先锁 campaign  
- [ ] R4：§4.4 `request_started_at` 仅 execution phase  
- [ ] PG 并发测计划列入 PR  
- [ ] 分支基于 **main**；不与 SEO_Growth 整树合并  

**未全勾选 → 禁止大规模自动开发。v1.3 仍非冻结版。**

## 9. 验收表（PR）

| ID | 项 |
| --- | --- |
| R1 | 字段表/清理生命周期/证据/矩阵/permalink |
| R2 | 统计口径+时间窗 |
| R3 | 评论不被误杀 |
| R4 | 锁序+cancel unsent+PG 并发 |
| T | 全绿 |

## 10. 评审映射

| 轮次 | 要点 | 本节 |
| --- | --- | --- |
| 四轮 | 字段表退化 | §1.3 |
| 四轮 | RESTRICT vs cleanup | §1.3b |
| 四轮 | 锁序反转 | §4.3 |
| 四轮 | request_started_at | §4.4 |
| 四轮 | 8.6/10 勿冻 | §8 |

## 11. 任务卡（§8 全勾后）

> **main** 分支按 **v1.3** 实现 R1–R4。完整 review_events 迁移；清理先 review 再 action；Hard delete 遇审计 409；锁序 Campaign→Action→Attempt；cancel 仅看 execution.`request_started_at`。TDD+PG。与 Authority/GEO 分任务。
