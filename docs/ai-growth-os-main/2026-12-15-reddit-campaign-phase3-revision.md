# Reddit Campaign 第三期修订开发文档（评审落地）

> **Version:** v1.1（2026-12-15）——吸收二轮复审：R1 内容表同步 + 独立 review 事件表；R2 互斥统计 SQL；R3 **禁止**把 `subreddits` 当评论白名单；R4 并发删除/归档。  
> **评审状态：** **8.5/10，修改后通过** — **尚未冻结开工**；本版补齐业务语义后需再勾选 §8 冻结栏。  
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
| `confirm_done` | `status=done`；写入外部 ID / permalink / 发布时间摘要 | **同事务**标为已发布成功；写入 `reddit_post_id` / comment thing_id 等平台字段（对照现有模型列名） | **禁止**再入队；对账任务不得再改写该动作终态 |
| `confirm_not_happened` | 重置为 `pending`（清租约；按类型重置生成/内容规则） | 不得假装已发布；若内容曾误标成功须回退到可重发态（规则写入服务函数 docstring） | 可被 tick 领取 |
| `still_unknown` | 保持 `needs_review` | **不改**内容表发布态 | 仅追加 review 事件 |

### 1.2 审计模型（实施前冻结 — 二轮已定）

**采用独立追加式表 `reddit_campaign_action_review_events`（推荐名可微调，语义不可改）：**

- 字段至少：`id`, `site_id`, `campaign_id`, `action_id`, `actor_user_id`, `decision`, `reason`, `external_id`, `permalink`, `published_at`, `status_before`, `status_after`, `content_kind`, `content_id`, `content_status_before`, `content_status_after`, `created_at`
- **禁止**把核实混入执行 `attempts`（phase=execution）——核实 ≠ 外部执行尝试
- 每次核实 **INSERT only**；不更新历史行

### 1.3 并发与事务

- 核实与状态/内容变更/review 事件 **同一 DB 事务**
- Action 用条件 UPDATE：`WHERE id=? AND status='needs_review'`；`rowcount=0` → 409 冲突（另一管理员已处理）
- 旧 retry API：`needs_review` → **400** `needs_review_requires_resolve`
- 批量重试：**跳过** needs_review，`skipped` + reason

### 1.4 文件清单

| 文件 | 改动 |
| --- | --- |
| `backend/app/api/v1/reddit.py` | 拆分 retry；新增 `POST .../actions/{id}/resolve-review` |
| `backend/app/services/reddit_campaign.py` | `resolve_needs_review(...)`；内容表同步；条件 UPDATE |
| `backend/app/models/reddit.py` + Alembic | review_events 表 |
| `backend/app/schemas/reddit.py` | `NeedsReviewResolveIn/Out` |
| `frontend/src/components/RedditCampaigns.vue` | 「核实结果」三选项；无普通重试 |

### 1.5 测试（P0）

| 用例 | 预期 |
| --- | --- |
| `test_needs_review_retry_rejected` | 旧 retry 400；状态不变 |
| `test_confirm_done_syncs_post` | action=done + post 已发布字段一致 + review 事件 |
| `test_confirm_done_syncs_comment` | 同上对 comment |
| `test_confirm_not_happened_retryable` | → pending；可领取 |
| `test_still_unknown_no_content_mutate` | 内容态不变 |
| `test_concurrent_resolve_second_409` | 第二次冲突 |
| `test_batch_retry_skips_needs_review` | 跳过 |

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

### 2.2 API / 前端

| 文件 | 改动 |
| --- | --- |
| `backend/app/api/v1/reddit.py` → `campaign_attempt_stats` | 上表三分类；可选 query：`from`/`to`（尝试 `created_at` 或 `requested_at`） |
| `backend/app/schemas/reddit.py` | `unknown: int`；文档注明保留期（Attempts 默认 180d） |
| `frontend/.../RedditCampaigns.vue` | 成功/失败/**未知**；成功率分母不含未知；无时间窗时提示「全量/受保留期影响」 |

### 2.3 测试

| 用例 | 预期 |
| --- | --- |
| `test_pending_not_success` | unknown≥1, succeeded=0 |
| `test_responded_null_timestamp_is_unknown` | responded_at NULL → unknown |
| `test_success_rate_excludes_unknown` | 分母正确 |
| `test_worker_stats_same_taxonomy` | 与 breakdown 一致 |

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

**R3-B（可并行小规格，建议同 PR 或紧随）：**

- 在 action / `generation_context` 固化 **评论发现策略快照**（允许的发现源、关键词、排除社区等——以现有发现代码真实字段为准）。  
- `revalidate` 对照快照而非 `subreddits`。  
- 无快照的历史动作：`blocked/insufficient` 式跳过原因 `config_comment_policy_unspecified`（不得静默放行高风险变更——具体与产品确认：放行 vs 跳过；**默认：账号仍有效则继续，策略字段变更且无快照则 `skipped` + 明确 reason**）。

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

## 4. R4 — P1：删除保护 + 并发 + 与 pause/archive 关系

### 4.1 未结案集合（冻结）

`pending`, `executing`, `reconciling`, `needs_review`，以及生成在途态（对照枚举：`generating` / `queued` 等——实现时列全）。

**注意：** `failed` 为终态但 UI 可重试 → 删除确认文案必须提示「失败记录删除后不可再重试」。

### 4.2 并发安全删除/归档流程（冻结）

```text
1. 用户请求删除或归档
2. 事务内：Campaign 原子迁移到 accepting_new_work=false
   （推荐新状态 archived / deleting，或 status 扩展；规划与领取必须识别并拒绝新动作）
3. 同事务或紧随：COUNT 未结案动作（对 campaign 行 FOR UPDATE）
4a. 若未结案 > 0 → 回滚删除意图 / 保持 archived 但不可物理删；返回 409 + counts
4b. 若未结案 = 0 → 允许物理删除 OR 保持软删（见 4.3）
5. tick / 规划 / 领取：跳过 archived/deleting
```

禁止：先检查「无未结案」再无锁删除（TOCTOU）。

### 4.3 物理删除 vs 软删（二轮倾向 — 本版冻结默认）

| 选项 | 决策 |
| --- | --- |
| **默认** | **软删除/归档**（`archived_at`）；保留 actions/attempts 至既有 365/180 保留任务清理 |
| 硬删除 | 仅当全部终态 **且** 用户二次确认「放弃保留期内审计」；管理员权限可另议 |

用户主动删除 ≠ 保留期清理任务。

### 4.4 pause / cancel / archive

| 操作 | 语义 |
| --- | --- |
| **pause** | 不领取新任务；在途走对账；不删数据 |
| **cancel（动作级）** | 取消未发出外部请求的动作；已发出走核实 |
| **archive** | 停止接收新任务 + 禁止硬删直至未结案清零；审计保留 |

### 4.5 文件 / 测试

| 文件 | 改动 |
| --- | --- |
| `backend/app/api/v1/reddit.py` | `delete_automation_campaign` 改为归档优先 + 未结案 409 |
| `backend/app/services/reddit_campaign.py` | `archive_campaign` / `assert_no_open_actions`；tick 跳过 |
| `frontend/...` | 文案区分归档/硬删；展示未结案计数 |

| 用例 | 预期 |
| --- | --- |
| `test_delete_blocked_open_actions` | 409 |
| `test_archive_stops_new_planning` | tick 不新建 |
| `test_concurrent_archive_vs_tick` | 不丢审计、不双写孤儿（PG 集成优先） |

---

## 5. 建议保留

- 暂缓 Outbox；保留策略 batch 清理；`CAMPAIGN_GENERATION_LEAD_MINUTES=240`；DB 扫描重投。

---

## 6. L3 / 合规（非阻塞）

- 生成积压监控；清理索引按 EXPLAIN。  
- 上线前合规：遵守平台规则；授权审核；**不以**规避检测为验收目标；attempts + review 可追溯。

---

## 7. 执行顺序

```text
0. §8 冻结勾选通过
1. main → fix/campaign-phase3-review-r1-r4
2. R1（含 review 表 + 内容同步）
3. R2（互斥 SQL + 时间窗）
4. R3-A（必修）→ R3-B（策略快照，可同 PR）
5. R4（归档 + 并发）
6. 回归 test_campaign_phase3 + 新测 + PG 集成关键项
7. 短补丁写入 重构最终方案.md「阶段3验收补丁」
```

---

## 8. 可冻结检查（二轮后 — 开工前勾选）

- [ ] R1：独立 `review_events` 表字段冻结；内容同步矩阵（post/comment）列名对照模型签字  
- [ ] R1：条件 UPDATE 冲突语义 409  
- [ ] R2：三分类互斥 SQL 与字段名对照 `RedditCampaignActionAttempt` 签字  
- [ ] R2：统计时间窗参数名与保留期提示文案  
- [ ] R3：书面确认 **不**用 `subreddits` 门控评论；R3-A/R3-B 范围写入 PR  
- [ ] R3-B：评论策略快照 JSON 键或「暂缓快照、仅账号校验」产品签字  
- [ ] R4：归档状态枚举；硬删是否开放；failed 删除确认文案  
- [ ] 仓库：实施分支基于 **main**，本文仅交接  

**未全部勾选 → 禁止交给自动开发 Agent 大规模改代码。**

---

## 9. 验收表（PR）

| ID | 项 | Pass? |
| --- | --- | --- |
| R1.1 | needs_review 旧重试拒绝 | ☐ |
| R1.2 | 三决策 + review 事件追加 | ☐ |
| R1.3 | confirm_done 同步 post/comment | ☐ |
| R1.4 | 并发核实 409 | ☐ |
| R1.5 | 前端无一键重试 needs_review | ☐ |
| R2.1 | pending / 异常 responded 入 unknown | ☐ |
| R2.2 | 成功率分母不含 unknown；worker 同口径 | ☐ |
| R3.1 | 评论不被发帖 subreddits 误杀 | ☐ |
| R3.2 | 发帖空列表/移除社区行为正确 | ☐ |
| R4.1 | 未结案不可硬删；归档停规划 | ☐ |
| R4.2 | 删除确认提示 failed 可重试风险 | ☐ |
| T | 新增测试全绿 | ☐ |

---

## 10. 评审映射

| 轮次意见 | 本版 |
| --- | --- |
| 初评 P0 needs_review 直重试 | §1 |
| 初评 P1 统计虚高 | §2 |
| 初评 P1 评论 subreddit | **§3 纠正为勿复用 subreddits** |
| 初评 P1 删除级联 | §4 |
| 复审 R1 内容同步 + 独立事件表 | §1.1–1.2 |
| 复审 R2 SQL 边界 | §2.1 |
| 复审 R3 业务模型 | §3 |
| 复审 R4 并发 / 软删 | §4.2–4.3 |
| 复审 8.5/10 暂勿冻结 | §8 |

---

## 11. 给执行 Agent 的任务卡（冻结后）

> 在 **main** 派生分支上，严格按 `docs/ai-growth-os-main/2026-12-15-reddit-campaign-phase3-revision.md` **v1.1** 实现 R1–R4。核实用独立 review 事件表并同步内容表；Attempts 三分类互斥；**禁止**用 `campaign.subreddits` 校验评论；删除改为归档优先并防 tick 竞态。TDD；PR 附 §9。
