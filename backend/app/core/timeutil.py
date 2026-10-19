"""统一时间语义：全链路写库用 aware UTC（真实瞬间），展示用北京墙钟。

约定（r024 起）：
- 所有写库时间戳（ORM default/赋值、SQL bind）一律 `now_utc()`（带 tzinfo 的 UTC），
  timestamptz 列存储真实瞬间，不再依赖会话时区、进程 TZ 环境等隐含约定。
- SQL 比较 bind 同样用 aware UTC：Postgres 对 timestamptz 列做瞬间比较，天然正确。
- Python 内比较 DB 读回值：timestamptz 读回是 aware（时区标签随会话，瞬间正确），
  统一过 `as_utc()` 归一到 UTC 后再比。
- 日期/小时窗口语义（"北京时间的今天/上午"）保留北京墙钟：
  `as_bj_naive(dt).date()` 与 `now_bj().date()`。
- API 展示层可继续用 as_bj_naive 输出北京墙钟 naive（前端按本地=北京渲染）；
  或直接透传 aware 值（pydantic 带 offset 序列化，前端按瞬间渲染）——两者皆正确。

历史：r024 之前全链路写 naive 北京墙钟，依赖"会话时区 = Asia/Shanghai"的隐含
约定；外部库（Supabase）默认 UTC 会话把所有瞬间平移 8 小时，且多进程（API/worker）
会话状态不一致时出现同表混合钟面。aware UTC 写入对本类问题免疫。
"""
from datetime import datetime, timedelta, timezone

_BJ = timezone(timedelta(hours=8), "Asia/Shanghai")


def now_utc() -> datetime:
    """当前真实瞬间（aware UTC）。写库与 SQL 比较的唯一"现在"。"""
    return datetime.now(timezone.utc)


def now_bj() -> datetime:
    """当前北京时间墙钟（naive，无 tzinfo）。仅用于日期窗口/日志展示。"""
    return datetime.now(_BJ).replace(tzinfo=None)


def from_epoch_bj(ts: float) -> datetime:
    """Unix epoch → 北京时间墙钟（naive）。"""
    return datetime.fromtimestamp(ts, _BJ).replace(tzinfo=None)


def as_utc(dt: datetime) -> datetime:
    """任意 datetime → aware UTC，统一可与 now_utc() 比较。

    - aware（如 Postgres timestamptz 读回，时区标签随会话）：换算到 UTC
    - naive：按北京墙钟解释（历史代码的 naive 语义），补 +08 后换算
    """
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc)
    return dt.replace(tzinfo=_BJ).astimezone(timezone.utc)


def as_bj_naive(dt: datetime) -> datetime:
    """任意 datetime → 北京时间墙钟（naive），统一可与 now_bj() 比较。

    - aware（如 Postgres timestamptz 读回 +08）：换算到北京墙钟后剥掉 tzinfo
    - naive：视为北京墙钟原样返回（与写入语义一致）
    """
    if dt.tzinfo is not None:
        return dt.astimezone(_BJ).replace(tzinfo=None)
    return dt
