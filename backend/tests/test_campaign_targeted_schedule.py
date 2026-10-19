"""事件驱动评论排期：候选就绪定向排期 + 启动预热（首排不等下一轮 tick）。

覆盖：定向排期复用 tick 门控（running/日期/窗口/配额）、Redis 规划短锁、
发现完成即触发定向排期、启动预热绕过窗口盲区补池、空缓存静默降级。
"""
from __future__ import annotations

import itertools
import json
from datetime import timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.tasks.reddit_campaign_tasks as rc_tasks
from app.core.database import Base
from app.core.timeutil import as_bj_naive, as_utc, now_bj
from app.models.client_site import ClientSite
from app.models.reddit import (
    RedditAccountProfile,
    RedditCampaign,
    RedditCampaignAction,
    RedditCampaignActionAttempt,
    RedditComment,
    RedditPost,
)
from app.models.social import SocialAccount
from app.services import reddit_campaign as rc

_TABLES = [
    ClientSite.__table__,
    SocialAccount.__table__,
    RedditAccountProfile.__table__,
    RedditCampaign.__table__,
    RedditCampaignAction.__table__,
    RedditCampaignActionAttempt.__table__,
    RedditPost.__table__,
    RedditComment.__table__,
]


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    session = sessionmaker(bind=engine, autoflush=False)()
    Base.metadata.create_all(engine, tables=_TABLES)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def site(db):
    row = ClientSite(owner_user_id=1, name="S", domain="example.com")
    db.add(row)
    db.commit()
    return row


class FakePipeline:
    def __init__(self, r):
        self._r = r
        self._ops = []

    def delete(self, key):
        self._ops.append(("delete", key))
        return self

    def rpush(self, key, *values):
        self._ops.append(("rpush", key, values))
        return self

    def expire(self, key, ttl):
        self._ops.append(("expire", key, ttl))
        return self

    def execute(self):
        for op in self._ops:
            if op[0] == "delete":
                self._r.delete(op[1])
            elif op[0] == "rpush":
                self._r.rpush(op[1], *op[2])
            else:
                self._r.expire(op[1], op[2])
        return True


class FakeRedis:
    """最小 Redis 桩：覆盖 set(nx)/get/delete/lpop/rpush/expire/pipeline。"""

    def __init__(self):
        self.data = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.data:
            return False
        self.data[key] = value
        return True

    def get(self, key):
        return self.data.get(key)

    def delete(self, *keys):
        count = 0
        for key in keys:
            if key in self.data:
                self.data.pop(key)
                count += 1
        return count

    def lpop(self, key):
        values = self.data.get(key)
        if not values:
            return None
        item = values.pop(0)
        if not values:
            self.data.pop(key, None)
        return item

    def rpush(self, key, *values):
        self.data.setdefault(key, []).extend(values)

    def expire(self, key, ttl):
        return key in self.data

    def pipeline(self):
        return FakePipeline(self)


@pytest.fixture()
def fake_redis(monkeypatch):
    r = FakeRedis()
    monkeypatch.setattr("app.utils.rate_limiter.get_redis", lambda: r)
    return r


def _account(db, site_id, name):
    acc = SocialAccount(
        user_id=1, site_id=site_id, platform="reddit", account_name=name, is_active=True
    )
    db.add(acc)
    db.commit()
    return acc


def _campaign(db, site_id, **kwargs):
    today = now_bj().date()
    defaults = dict(
        site_id=site_id,
        name="c1",
        status="running",
        start_date=today - timedelta(days=1),
        end_date=today + timedelta(days=1),
        daily_posts=0,
        daily_comments=0,
        daily_upvotes=0,
        self_upvote_enabled=False,
        subreddits=["test"],
        account_ids=[],
        content_mode="auto",
        config_version=1,
    )
    defaults.update(kwargs)
    row = RedditCampaign(**defaults)
    db.add(row)
    db.commit()
    return row


# dedup_key 用自增序号：避免 Windows 时钟粒度下唯一约束误撞
_dedup_seq = itertools.count()


def _action(db, campaign, account, **kwargs):
    defaults = dict(
        campaign_id=campaign.id,
        site_id=campaign.site_id,
        account_id=account.id,
        action_type="upvote_related",
        status="pending",
        planned_at=as_utc(now_bj()),
        dedup_key=f"upvote:{account.id}:t3_x{next(_dedup_seq)}",
        config_version=campaign.config_version,
    )
    defaults.update(kwargs)
    row = RedditCampaignAction(**defaults)
    db.add(row)
    db.commit()
    return row


def _candidate(thing="t3_abc"):
    return {
        "url": f"https://reddit.com/r/test/comments/{thing}",
        "thing_id": thing,
        "title": "hello",
        "body": "world",
        "subreddit": "test",
        "keyword": "kw",
    }


def _patch_profile(monkeypatch):
    monkeypatch.setattr(
        rc,
        "get_or_create_profile",
        lambda db_, site_id, account_id: SimpleNamespace(
            risk_status="normal", daily_post_limit=None, daily_comment_limit=None
        ),
    )
    monkeypatch.setattr(
        rc,
        "get_account_daily_usage",
        lambda db_, account_id: {"posts": 0, "comments": 0, "upvotes": 0},
    )


# ============ 定向排期 plan_campaign_comments_for_account ============

def test_targeted_plan_creates_action_from_cached_candidate(db, site, fake_redis, monkeypatch):
    acc = _account(db, site.id, "a1")
    campaign = _campaign(db, site.id, daily_comments=2, account_ids=[acc.id])
    fake_redis.rpush(
        rc._candidate_cache_key(campaign.id, acc.id),
        json.dumps(_candidate(), ensure_ascii=False),
    )
    _patch_profile(monkeypatch)
    monkeypatch.setattr(rc, "_try_enqueue_generation", lambda action_id: True)

    result = rc.plan_campaign_comments_for_account(db, campaign.id, acc.id)

    assert result == {"planned": 1}
    row = db.query(RedditCampaignAction).filter_by(action_type="comment").one()
    assert row.account_id == acc.id
    # DB 读回为 aware(timestamptz) 或 sqlite naive(UTC 墙钟)，统一还原北京墙钟再断言日期
    planned_bj = as_bj_naive(
        row.planned_at.replace(tzinfo=timezone.utc) if row.planned_at.tzinfo is None else row.planned_at
    )
    assert planned_bj.date() == now_bj().date()
    assert row.generation_status == "queued"
    # 候选已消费、规划短锁用完即释放
    assert rc._candidate_cache_key(campaign.id, acc.id) not in fake_redis.data
    assert f"lock:reddit:campaign_plan:{campaign.id}:{acc.id}" not in fake_redis.data


def test_targeted_plan_gates_paused_campaign(db, site, fake_redis):
    acc = _account(db, site.id, "a1")
    campaign = _campaign(db, site.id, status="paused", account_ids=[acc.id])
    result = rc.plan_campaign_comments_for_account(db, campaign.id, acc.id)
    assert result == {"planned": 0, "reason": "inactive"}


def test_targeted_plan_quota_exhausted(db, site, fake_redis):
    acc = _account(db, site.id, "a1")
    campaign = _campaign(db, site.id, daily_comments=2, account_ids=[acc.id])
    _action(
        db, campaign, acc, action_type="comment",
        dedup_key=f"comment:{campaign.id}:{acc.id}:t3_a",
    )
    _action(
        db, campaign, acc, action_type="comment",
        dedup_key=f"comment:{campaign.id}:{acc.id}:t3_b",
    )
    result = rc.plan_campaign_comments_for_account(db, campaign.id, acc.id)
    assert result == {"planned": 0, "reason": "quota_exhausted"}


def test_targeted_plan_window_closed(db, site, fake_redis, monkeypatch):
    acc = _account(db, site.id, "a1")
    campaign = _campaign(db, site.id, account_ids=[acc.id])
    monkeypatch.setattr(rc, "_can_plan_today", lambda now, hs, he: False)
    result = rc.plan_campaign_comments_for_account(db, campaign.id, acc.id)
    assert result == {"planned": 0, "reason": "out_of_active_window"}


def test_targeted_plan_lock_contention(db, site, fake_redis):
    acc = _account(db, site.id, "a1")
    campaign = _campaign(db, site.id, account_ids=[acc.id])
    # tick 正持锁规划同一账号：定向排期让位，留给 tick 兜底
    fake_redis.data[f"lock:reddit:campaign_plan:{campaign.id}:{acc.id}"] = "1"
    result = rc.plan_campaign_comments_for_account(db, campaign.id, acc.id)
    assert result == {"planned": 0, "reason": "planning_locked"}


def test_targeted_plan_empty_cache_degrades(db, site, fake_redis, monkeypatch):
    acc = _account(db, site.id, "a1")
    campaign = _campaign(db, site.id, daily_comments=2, account_ids=[acc.id])
    _patch_profile(monkeypatch)
    monkeypatch.setattr(rc, "_enqueue_comment_discovery", lambda cid, aid: True)
    result = rc.plan_campaign_comments_for_account(db, campaign.id, acc.id)
    assert result == {"planned": 0}


# ============ 发现完成触发定向排期 ============

def test_discovery_completion_triggers_targeted_schedule(db, site, fake_redis, monkeypatch):
    acc = _account(db, site.id, "a1")
    campaign = _campaign(db, site.id, account_ids=[acc.id])
    monkeypatch.setattr(
        rc, "_comment_candidates", lambda db_, c, a, limit=4, **kw: [_candidate()]
    )
    calls = []
    monkeypatch.setattr(
        rc_tasks.schedule_campaign_comments,
        "apply_async",
        lambda args=None, **kw: calls.append(args) or MagicMock(),
    )

    result = rc.run_comment_discovery(db, campaign.id, acc.id)

    assert result == {"queued": 1}
    assert calls == [[campaign.id, acc.id]]
    # 候选已写入缓存，定向任务可立即消费
    assert rc._candidate_cache_key(campaign.id, acc.id) in fake_redis.data


def test_discovery_enqueue_failure_degrades_silently(db, site, fake_redis, monkeypatch):
    """broker 不可用时定向排期入队失败静默：候选已在缓存，tick 兜底。"""
    acc = _account(db, site.id, "a1")
    campaign = _campaign(db, site.id, account_ids=[acc.id])
    monkeypatch.setattr(
        rc, "_comment_candidates", lambda db_, c, a, limit=4, **kw: [_candidate()]
    )
    monkeypatch.setattr(
        rc_tasks.schedule_campaign_comments,
        "apply_async",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("broker down")),
    )

    result = rc.run_comment_discovery(db, campaign.id, acc.id)

    assert result == {"queued": 1}
    assert rc._candidate_cache_key(campaign.id, acc.id) in fake_redis.data


# ============ 启动预热 warmup_comment_discovery ============

def test_warmup_enqueues_discovery_for_pool(db, site, monkeypatch):
    acc = _account(db, site.id, "a1")
    campaign = _campaign(db, site.id, account_ids=[acc.id])
    monkeypatch.setattr(
        rc, "get_or_create_profile",
        lambda db_, site_id, account_id: SimpleNamespace(risk_status="normal"),
    )
    calls = []
    monkeypatch.setattr(
        rc, "_enqueue_comment_discovery", lambda cid, aid: calls.append((cid, aid)) or True
    )

    queued = rc.warmup_comment_discovery(db, campaign)

    assert queued == 1
    assert calls == [(campaign.id, acc.id)]


def test_warmup_empty_pool_is_noop(db, site, monkeypatch):
    campaign = _campaign(db, site.id, account_ids=[999])
    calls = []
    monkeypatch.setattr(
        rc, "_enqueue_comment_discovery", lambda cid, aid: calls.append((cid, aid)) or True
    )
    assert rc.warmup_comment_discovery(db, campaign) == 0
    assert calls == []
