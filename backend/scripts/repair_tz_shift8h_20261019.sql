-- =====================================================================
-- 时区一次性修复（2026-10-19，方案 A 配套）
-- 背景：r024 之前全部写入方把 naive 北京墙钟按"当时会话时区"写入 timestamptz。
-- 外部库（Supabase）默认 UTC 会话 → 存储瞬间比真实时刻晚 8 小时；
-- 10-19 上午容器池新旧代码混跑期间出现同表混合钟面。
-- r024 起代码全链路写 aware UTC（真实瞬间），本脚本修复历史行。
--
-- 已于 2026-10-19 13:55 CST 在生产执行（结果见各语句行数注释）。
-- 规则依据（实测验证）：
--   * pending 行 planned_at：13 行逐一核实为旧约定（晚 8h）→ 平移；
--   * executed_at/updated_at/last_tick_at/published_at/scheduled_at：
--     "声称未来"的瞬间物理不可能（除 scheduled_at 可合法未来）→ 旧约定 → 平移；
--   * done 行 planned_at：与 executed_at 相差 4~20h 的旧约定特征 → 平移 6 行；
--   * created_at：各写入方约定混杂且纯审计列，功能零影响 → 不动。
-- 重新部署完成后如发现修复~部署窗口内旧进程写入的零星行，可重跑下方
-- "Phase 2 防御性清扫"（shift-iff-future 对正确数据永不误伤）。
-- =====================================================================

-- Phase 1（已于 2026-10-19 执行）
BEGIN;

UPDATE reddit_campaign_actions
SET planned_at = planned_at - interval '8 hours'
WHERE status IN ('pending', 'executing', 'reconciling') AND planned_at IS NOT NULL;  -- 13 rows

UPDATE reddit_campaign_actions
SET executed_at = executed_at - interval '8 hours',
    updated_at = CASE WHEN updated_at = executed_at
                      THEN executed_at - interval '8 hours' ELSE updated_at END
WHERE executed_at > now();  -- 1 row

UPDATE reddit_campaigns SET updated_at = updated_at - interval '8 hours' WHERE updated_at > now();      -- 2 rows
UPDATE reddit_campaigns SET last_tick_at = last_tick_at - interval '8 hours' WHERE last_tick_at > now(); -- 2 rows

UPDATE reddit_posts    SET scheduled_at = scheduled_at - interval '8 hours' WHERE scheduled_at > now(); -- 0 rows
UPDATE reddit_comments SET scheduled_at = scheduled_at - interval '8 hours' WHERE scheduled_at > now(); -- 3 rows

UPDATE reddit_posts    SET published_at = published_at - interval '8 hours' WHERE published_at > now(); -- 0 rows
UPDATE reddit_comments SET published_at = published_at - interval '8 hours' WHERE published_at > now(); -- 0 rows

UPDATE reddit_campaign_actions
SET planned_at = planned_at - interval '8 hours'
WHERE status = 'done' AND planned_at IS NOT NULL AND executed_at IS NOT NULL
  AND (planned_at - executed_at) > interval '4 hours'
  AND (planned_at - executed_at) < interval '20 hours';  -- 6 rows

-- campaign 内容的 scheduled_at 与（已修正的）planned_at 重新对齐
UPDATE reddit_posts p SET scheduled_at = a.planned_at
FROM reddit_campaign_actions a
WHERE a.post_id = p.id AND a.planned_at IS NOT NULL
  AND p.published_at IS NULL AND p.scheduled_at IS NOT NULL;    -- 0 rows

UPDATE reddit_comments cm SET scheduled_at = a.planned_at
FROM reddit_campaign_actions a
WHERE a.comment_id = cm.id AND a.planned_at IS NOT NULL
  AND cm.published_at IS NULL AND cm.scheduled_at IS NOT NULL;  -- 4 rows

COMMIT;

-- ---------------------------------------------------------------------
-- Phase 2（重新部署完成后可选的防御性清扫，可重复执行、对正确数据无副作用）
-- ---------------------------------------------------------------------
-- UPDATE reddit_campaign_actions
-- SET executed_at = executed_at - interval '8 hours',
--     updated_at = CASE WHEN updated_at = executed_at
--                       THEN executed_at - interval '8 hours' ELSE updated_at END
-- WHERE executed_at > now();
--
-- UPDATE reddit_campaigns SET updated_at    = updated_at    - interval '8 hours' WHERE updated_at    > now();
-- UPDATE reddit_campaigns SET last_tick_at  = last_tick_at  - interval '8 hours' WHERE last_tick_at  > now();
-- UPDATE reddit_posts     SET published_at  = published_at  - interval '8 hours' WHERE published_at  > now();
-- UPDATE reddit_comments  SET published_at  = published_at  - interval '8 hours' WHERE published_at  > now();
