# Reddit Campaign 第三期修订开发文档（评审落地）

> **Version:** v1.2（2026-12-15）——三轮：R1 核实证据字段 + 审计 FK/保留；R2 时间窗冻结 `created_at`；R3-B 产品决策栏；R4 **全路径** Campaign 行锁协议 + Archive/Hard-delete API 分离。  
> **评审状态：** **9.0/10，补充后冻结** — 勾选 §8 全部项后方可在 `main` 派生分支开工。  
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
| `RedditComment` | `reddit_comment_id`, `published_at`；**无** `reddit_permalink` | **冻结默认：** 不新增列；permalink 由 `reddit_comment_id` **派生展示**（规则写入服务常量）；若产品要持久化 permalink → 另开迁移（须 §8 勾选） |
| upvote | 无内容表「已发布」对称字段 | `confirm_done` **必须**填 evidence（见下）；不得凭目标帖存在推断成功 |

### 1.2 核实证据（三轮 P0 — 冻结）

`confirm_done` 请求体与 review 事件 **必填**：

| 字段 | 说明 |
| --- | --- |
| `evidence_type` | 枚举：`platform_id`（有 reddit_*_id）/ `operator_attestation`（人工目视，**upvote 常用**）/ `external_url` / `other` |
| `evidence_reference` | ID、URL 或短引用；可空仅当 type=`operator_attestation` 且 note 非空 |
| `evidence_note` | 操作人判断依据；`confirm_done` **必填非空** |

点赞：无权威「本账号是否已赞」查询 → 禁止静默 `confirm_done`；必须 `operator_attestation` + note。

### 1.3 审计模型（独立表 + 保留/FK）

表：`reddit_campaign_action_review_events`（追加式）。

- 字段：§1.1 状态字段 + `evidence_*` + `decision` + `reason` + actor/timestamps  
- **禁止**业务 API UPDATE/DELETE 历史行（DB 角色或触发器拒绝；仅 retention job 可按策略删）  
- **禁止**把核实混入 execution attempts  
- FK：`action_id` / `campaign_id` → **`ON DELETE RESTRICT`**（归档/清理不得静默抹掉核实）；删站级联策略在运维文档与 attempts **分别**定义保留期（建议 review_events ≥ attempts，默认 365d 或随 actions）  
- Campaign **archive 不得 CASCADE 清除** review_events  

### 1.4 并发与事务

- 核实 + 内容同步 + review INSERT **同事务**  
- Action：`UPDATE ... WHERE status='needs_review'`；0 行 → 409  
- 旧 retry / 批量：needs_review → 400 / skip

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

### 4.3 锁协议（P0）

**仅 archive 接口 FOR UPDATE 不够。** 凡创建 Action / 领取 generation|execution / tick 规划：须先锁同一 Campaign 行，或 `UPDATE ... WHERE accepting_new_work IS TRUE AND archived_at IS NULL` 校验 rowcount。归档后禁止新建/领取。

Hard delete：`FOR UPDATE` → COUNT open=0 否则 409；注意 review_events **RESTRICT**。

必测 TOCTOU：tick 与 hard-delete 双事务（**PostgreSQL 集成**）。

### 4.4 归档后清零路径

- Cancel unsent：无 `request_started_at` → `skipped(campaign_archived)`  
- 已发出 / reconciling / needs_review：人工核实，禁止自动假失败  
- 否则 Hard Delete 可能长期不可用（刻意）

### 4.5 测试

`test_archive_200_with_open_counts` · `test_hard_delete_409` · `test_tick_blocked_after_archive` · `test_cancel_unsent_after_archive` · `test_concurrent_archive_vs_tick_pg`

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

## 8. 可冻结检查（三轮 — 开工前）

- [ ] R1：review_events + evidence_* + RESTRICT/保留期  
- [ ] R1：post/comment 列对照；comment permalink 派生策略签字  
- [ ] R1：upvote confirm 必须 attestation  
- [ ] R2：互斥 SQL + **created_at 半开区间 UTC**  
- [ ] R3-A：不用 subreddits 门控评论  
- [ ] R3-B：勾选 **B1 或 B2**（或不做 R3-B）  
- [ ] R4：Archive/Hard-delete API 分离  
- [ ] R4：创建/领取/tick **全路径**锁协议 + PG 并发测计划  
- [ ] R4：归档后 cancel unsent 流程  
- [ ] 实施分支基于 **main**  

**未全勾选 → 禁止大规模自动开发。**

## 9. 验收表（PR）

| ID | 项 | ☐ |
| --- | --- | --- |
| R1.1–R1.6 | 拒重试/证据/内容同步/409/upvote/派生 permalink | |
| R2.1–R2.3 | unknown/分母/时间窗 | |
| R3.1–R3.2 | 评论不被误杀；发帖社区规则 | |
| R4.1–R4.4 | archive 200；hard-delete 409；tick 阻断；PG 并发 | |
| T | 新测全绿 | |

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
| 复审 R4 并发 / 软删 | §4 |
| 三轮 R1 evidence + RESTRICT | §1.2–1.3 |
| 三轮 R2 created_at 时间窗 | §2.2 |
| 三轮 R3-B B1/B2 | §3.2 |
| 三轮 R4 全路径锁 + API 分离 | §4.2–4.3 |
| 三轮 9.0/10 补充后冻结 | §8 |

---

## 11. 给执行 Agent 的任务卡（§8 全勾后）

> 在 **main** 派生分支按本文件 **v1.2** 实现 R1–R4。核实须 evidence + review_events（RESTRICT）；统计用 created_at 半开 UTC；评论不用 subreddits；Archive/Hard-delete 分离且 tick/领取与归档同锁协议；PG 并发测必做。TDD；PR 附 §9。与 Authority/GEO 分任务。
