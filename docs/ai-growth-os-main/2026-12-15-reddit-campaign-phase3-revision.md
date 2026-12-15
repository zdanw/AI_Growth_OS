# Reddit Campaign 第三期修订开发文档（评审落地）

> **Version:** v1.0（2026-12-15）  
> **评审结论：** 整体方向合理，**建议修改后验收**（综合约 8/10）  
> **目标分支：** `AI_Growth_OS` **`main`**（Reddit Campaign / Celery 栈）  
> **基准文档：** 仓库根目录 `重构最终方案.md` →「阶段 3：投递可靠性与审计」  
> **非本文件范围：** `SEO_Growth` 分支上的 Website Intelligence「Authority & GEO」三期草案（外链/GEO）——两套「第三期」勿混用。

**For agentic workers:** 按 R1→R4 顺序改；每项先写失败测试再改实现；改完跑 `backend/tests/test_campaign_phase3.py` + 本文件新增用例；**禁止**为此引入 Kafka / Temporal / Outbox / 新微服务。

---

## 0. 背景与验收分层

第三方评审确认应保留：暂缓 Outbox、数据保留策略、四小时滚动生成、DB 扫描补偿 + 租约/fencing/幂等。

| 层级 | 内容 | 门禁 |
| --- | --- | --- |
| **L1 可靠性与安全（必须）** | R1 needs_review 人工核实；R4 删除保护；R3 评论社区重校验 | 未完成 → **禁止正式验收** |
| **L2 运营与审计（核心）** | R2 Attempts 统计口径；前端展示 unknown | L1 通过后 |
| **L3 成本与性能（优化）** | 生成积压监控；清理索引按 EXPLAIN；合规门槛文档 | 不阻塞 L1/L2 |

**正式验收条件：** L1 全部 PASS + L2 统计夹具 PASS + 专项回归绿。

---

## 1. 问题 → 文件 → 修改清单

### R1 — P0：`needs_review` 禁止直接重试（阻断验收）

**根因：** `_retry_one_action` 将 `failed` 与 `needs_review` 同等对待，直接 `status="pending"`，破坏「外部副作用未知不得自动重试」协议。

**方案文档依据：** `重构最终方案.md` — needs_review → 人工确认可重试（确认未发生才重置）；确认成功 → 终态；无法判断 → 保持 needs_review。

#### 1.1 后端 API / 服务

| 文件 | 改动 |
| --- | --- |
| `backend/app/api/v1/reddit.py` | 拆分：`failed` 仍走 `_retry_one_action`；`needs_review` **禁止**进入该函数。新增核实端点（见下）。 |
| `backend/app/services/reddit_campaign.py` | 新增 `resolve_needs_review(db, action, decision, *, actor_user_id, reason, external_id=None)`；条件 UPDATE 守卫 `WHERE status='needs_review'`。 |
| `backend/app/models/reddit.py`（或等价） | 若无审计字段：为 action 增加 `review_resolved_by` / `review_resolved_at` / `review_decision` / `review_reason`（或写入 attempts/audit 表，二选一在实现前冻结，推荐 **独立 review 事件表或 attempts 扩展 phase=`review`**，避免污染执行 attempts）。 |
| `backend/app/schemas/reddit.py` | 请求/响应模型：`NeedsReviewResolveIn`（decision 枚举 + reason 必填 + external_id 可选）。 |

**人工核实决策枚举（冻结）：**

| `decision` | 系统行为 |
| --- | --- |
| `confirm_done` | `status=done`；写入外部 ID/结果摘要；**不得**再入队 |
| `confirm_not_happened` | 允许重置为 `pending`（清租约、按现有 post/comment/upvote 重置规则）；可随后 tick/入队 |
| `still_unknown` | 保持 `needs_review`；仅追加核实审计（理由） |

**审计必填：** 处理人、处理时间、理由、decision、操作前 status、操作后 status、action_id、campaign_id。

**API 建议（路径可微调，语义不可软化）：**

```
POST /api/v1/reddit/automation/actions/{action_id}/resolve-review
Body: { "decision": "confirm_done"|"confirm_not_happened"|"still_unknown", "reason": "...", "external_id": null|"..." }
```

- `needs_review` + 旧「重试」→ **400**，detail 指向须先核实。  
- 批量重试 API：**跳过** `needs_review`，计入 skipped，reason=`needs_review_requires_resolve`。

#### 1.2 前端

| 文件 | 改动 |
| --- | --- |
| `frontend/src/components/RedditCampaigns.vue` | `needs_review` **不要**显示普通「重试」。改为「核实结果」对话框：三选项 + 必填理由；`confirm_done` 可填外部 ID。`failed` 保留重试。 |

#### 1.3 测试（P0）

文件：`backend/tests/test_campaign_phase3.py`（可新建 `test_campaign_needs_review.py`）

| 用例 | 预期 |
| --- | --- |
| `test_needs_review_retry_endpoint_rejected` | 对 needs_review 调旧 retry → 400；status 仍 needs_review |
| `test_resolve_confirm_done` | → done；有审计；不再 pending |
| `test_resolve_confirm_not_happened_then_retryable` | → pending；可被 tick/领取 |
| `test_resolve_still_unknown` | 仍 needs_review；审计增加一条 |
| `test_batch_retry_skips_needs_review` | 批量中跳过，failed 可重试 |

---

### R2 — P1：Attempts 成功率统计口径

**根因：** `error_code IS NULL` 一律算成功，把 `request_state=request_pending`（崩溃残留）计成成功。

| 文件 | 改动 |
| --- | --- |
| `backend/app/api/v1/reddit.py` → `campaign_attempt_stats` | 重写聚合：见下表 |
| `backend/app/schemas/reddit.py` → `RedditAttemptBreakdown` / WorkerStat | 增加 `unknown: int`（及可选 `success_rate` 只基于 responded） |
| `frontend/src/components/RedditCampaigns.vue` | 展示成功 / 失败 / **未知**；成功率分母 = succeeded+errored（或 responded 总数），**不含** unknown |

**分类规则（冻结）：**

| 条件 | 计入 |
| --- | --- |
| `request_state=responded` 且 `error_code IS NULL` | succeeded |
| `request_state=responded` 且 `error_code IS NOT NULL` | errored |
| `request_state=request_pending`（或 responded_at IS NULL 且未终态回写） | **unknown** |
| 若存在人工核实相关 attempt/事件 | 可另计 `review` 桶（可选 P1）；至少不计入 succeeded |

伪 SQL 意图：

```sql
SUM(CASE WHEN request_state = 'responded' AND error_code IS NULL THEN 1 ELSE 0 END) AS succeeded,
SUM(CASE WHEN request_state = 'responded' AND error_code IS NOT NULL THEN 1 ELSE 0 END) AS errored,
SUM(CASE WHEN request_state = 'request_pending' OR (responded_at IS NULL AND request_state IS DISTINCT FROM 'responded') THEN 1 ELSE 0 END) AS unknown
```

（以模型真实字段名为准：`request_state` / 等价列；实现前对照 `RedditCampaignActionAttempt` 与 `r021_action_leases_attempts.py`。）

#### 测试（P0）

| 用例 | 预期 |
| --- | --- |
| `test_attempt_stats_request_pending_not_success` | 仅 pending 预写行 → succeeded=0, unknown≥1 |
| `test_attempt_stats_responded_ok_and_error` | 混合 responded → 分子分母正确 |

---

### R3 — P1：`revalidate_action_config` 覆盖评论目标

**根因：** 仅 `action_type == "post"` 检查 subreddit；comment 仍可指向已移除社区。

| 文件 | 改动 |
| --- | --- |
| `backend/app/services/reddit_campaign.py` → `revalidate_action_config` | 对 `comment` + `comment_id` 加载 `RedditComment`，社区不在列表则 `config_subreddit_removed` |
| 同上 | **冻结空列表语义：** `subreddits` 为空或 None → 视为**无合法社区（拒绝执行）**还是**不限制**？推荐：**空列表 = 无社区可发 → 返回 False, `config_subreddit_empty`**（避免「清空列表 = 放开限制」的事故）。写入函数 docstring 与 `重构最终方案` 补丁注记。 |

参考补丁意图：

```python
subreddits = campaign.subreddits or []
if not subreddits:
    return False, "config_subreddit_empty"

if action.action_type == "post" and action.post_id:
    post = db.get(RedditPost, action.post_id)
    if post is not None and post.subreddit not in subreddits:
        return False, "config_subreddit_removed"

if action.action_type == "comment" and action.comment_id:
    comment = db.get(RedditComment, action.comment_id)
    if comment is not None and comment.subreddit not in subreddits:
        return False, "config_subreddit_removed"
```

#### 测试（P1）

| 用例 | 预期 |
| --- | --- |
| `test_comment_subreddit_removed_invalidates` | 社区从 campaign 移除 → comment action 不允许执行 / skipped |
| `test_empty_subreddits_rejects` | 与冻结语义一致 |

---

### R4 — P1：删除 Campaign 不得毁掉未结案审计

**根因：** `delete_automation_campaign` → `db.delete(campaign)` 级联删 actions/attempts，绕过保留策略对 `needs_review` / `reconciling` / `executing` / `pending` 的保护。

| 文件 | 改动 |
| --- | --- |
| `backend/app/api/v1/reddit.py` → `delete_automation_campaign` | 删除前查询未结案动作；若存在 → **409/400**，列出 count by status |
| （可选）`backend/app/services/reddit_campaign.py` | `assert_campaign_deletable(db, campaign_id)` |
| `frontend/src/components/RedditCampaigns.vue` | 删除前提示；若 API 拒绝展示未结案数量；引导先暂停 + 处理核实 |

**未结案状态集合（冻结）：**  
`pending`, `executing`, `reconciling`, `needs_review`（及若存在的 `generating` 等生成在途态——对照模型枚举补全）。

**策略：**

1. 有未结案 → **禁止物理删除**。  
2. 用户须先 pause，处理完 needs_review / 取消在途。  
3. 全部终态后允许删除；或提供 **archive**（软删，`archived_at`）作为 P1.1（若本迭代不做 archive，文档写明「仅阻止删除」）。  
4. 保留期清理任务逻辑不变；**用户删除 ≠ 清理任务**。

#### 测试（P1）

| 用例 | 预期 |
| --- | --- |
| `test_delete_campaign_blocked_when_needs_review` | 409/400；行仍在 |
| `test_delete_campaign_allowed_when_all_terminal` | 仅 done/failed/skipped 时可删 |

---

## 2. 建议保留（不要改坏）

| 项 | 说明 |
| --- | --- |
| 暂缓 Outbox | 无「DB 成功但投递丢失」证据前不引入 |
| 保留策略 | 终态 Actions 365d / Attempts 180d；未结案保留；batch 5000；先 attempts 后 actions |
| `CAMPAIGN_GENERATION_LEAD_MINUTES=240` | 保留；L3 再加积压监控 |
| DB 扫描 `requeue_stale_*` + tick | 保持 at-least-once 补偿 |

---

## 3. L3 / 非阻塞后续

1. **生成积压监控：** AI 队列深度 vs `planned_at - now`；逼近发布窗口告警。  
2. **索引：** 对清理 SQL 做 PostgreSQL `EXPLAIN`；按需给 `attempts(created_at)`、actions 终态+时间部分索引。  
3. **合规门槛（上线前检查清单，写入运维/手册）：**  
   - 外部互动符合平台当期 API/社区规则  
   - 发帖/评论/点赞有授权与审核策略  
   - **不以**模拟真人/规避自动化检测为验收目标  
   - 自动化行为可追溯（attempts + 核实审计）

---

## 4. 执行顺序（给开发 Agent）

```text
1. 在 main 开分支：fix/campaign-phase3-review-r1-r4
2. R1 测试红 → API/服务/前端核实流 → 绿
3. R2 测试红 → stats SQL/schema/前端 → 绿
4. R3 测试红 → revalidate_action_config → 绿
5. R4 测试红 → delete 守卫 → 绿
6. 跑 test_campaign_phase3.py + 新文件 + 关键 PG 集成（若有）
7. 更新 重构最终方案.md 阶段 3「验收补丁」短节（链到本文）
8. PR 描述粘贴本文件 §5 验收表
```

**禁止：** 借机引入 Outbox/Kafka/Temporal；扩大到矩阵账号策略大重构；把 `SEO_Growth` GEO 文档当成本任务输入。

---

## 5. 验收表（PR 勾选）

| ID | 项 | Pass? |
| --- | --- | --- |
| R1.1 | needs_review 旧重试 API 拒绝 | ☐ |
| R1.2 | 三决策核实 API + 审计字段完整 | ☐ |
| R1.3 | 前端无「needs_review 一键重试」 | ☐ |
| R1.4 | 批量重试跳过 needs_review | ☐ |
| R2.1 | request_pending ∉ succeeded | ☐ |
| R2.2 | API/UI 暴露 unknown | ☐ |
| R3.1 | comment 社区移除失效 | ☐ |
| R3.2 | 空 subreddits 语义与测试一致 | ☐ |
| R4.1 | 未结案禁止删 Campaign | ☐ |
| R4.2 | 全终态可删 | ☐ |
| T | 新增 P0/P1 测试全绿 | ☐ |
| Doc | 合规门槛清单已挂手册或 PR | ☐ |

---

## 6. 评审意见原文映射

| 评审条目 | 本文件 |
| --- | --- |
| P0 needs_review 直接重试 | R1 |
| P1 Attempts 统计虚高 | R2 |
| P1 评论目标未重校验 | R3 |
| P1 删除绕过审计保留 | R4 |
| 保留 Outbox 暂缓 / 清理 / 滚动生成 | §2 |
| 测试缺口表 | 各节「测试」+ §5 |
| 合规非技术门槛 | §3.3 |
| 三层交付 | §0 |

---

## 7. 给执行 Agent 的一句话任务卡

> 在 `zdanw/AI_Growth_OS` 的 **main** 上，按 `docs/ai-growth-os-main/2026-12-15-reddit-campaign-phase3-revision.md` 顺序实现 R1–R4：禁止 needs_review 直接重试并改为三路人工核实；Attempts 统计把 request_pending 计为 unknown；revalidate 覆盖 comment 社区且明确空列表语义；有未结案动作时禁止删除 Campaign。保持 Outbox 不引入。TDD，PR 附 §5 验收表。
