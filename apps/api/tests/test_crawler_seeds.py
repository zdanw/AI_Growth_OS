"""Crawler priority seeds: money pages must enter the queue before BFS growth."""

from __future__ import annotations

import os
import uuid
from typing import Any

import pytest
from sqlalchemy import create_engine, orm, select, text
from sqlalchemy.orm import Session

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

ENCRYPT_KEY = "b" * 64


@pytest.fixture(scope="module")
def crawl_db_engine():
    from alembic import command
    from alembic.config import Config

    from app.config import get_settings

    os.environ["DATABASE_URL"] = DATABASE_URL
    get_settings.cache_clear()

    eng = create_engine(DATABASE_URL, pool_pre_ping=True)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS citext"))
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto"'))

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
    command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture
def db(crawl_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = orm.sessionmaker(bind=crawl_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _site(db: Session, *, domain: str | None = None):
    from app.models import Site

    domain = domain or f"seed-{uuid.uuid4().hex[:12]}.example"
    site = Site(
        id=uuid.uuid4(),
        name="crawl-seed",
        domain=domain,
        timezone="UTC",
        currency="USD",
        allowed_hosts=[domain, f"www.{domain}"],
    )
    db.add(site)
    db.flush()
    return site


@requires_postgres
def test_money_page_seed_urls_orders_by_raw_url(db: Session):
    from app.models import MoneyPage
    from app.services.crawler import money_page_seed_urls

    site = _site(db)
    base = f"https://{site.domain}"
    db.add_all(
        [
            MoneyPage(
                id=uuid.uuid4(),
                site_id=site.id,
                raw_url=f"{base}/pages/b",
                category="content",
            ),
            MoneyPage(
                id=uuid.uuid4(),
                site_id=site.id,
                raw_url=f"{base}/pages/a",
                category="content",
            ),
        ]
    )
    db.flush()
    assert money_page_seed_urls(db, site_id=site.id) == [
        f"{base}/pages/a",
        f"{base}/pages/b",
    ]


@requires_postgres
def test_crawl_site_fetches_money_page_seeds_within_small_limit(db: Session):
    """url_limit=2 still fetches money page because it is seeded before BFS growth."""
    from app.models import CrawlJob, CrawlUrl, MoneyPage
    from app.services.crawler import crawl_site

    site = _site(db)
    money = f"https://{site.domain}/pages/user-manuals"
    db.add(
        MoneyPage(
            id=uuid.uuid4(),
            site_id=site.id,
            raw_url=money,
            category="content",
        )
    )
    job = CrawlJob(
        id=uuid.uuid4(),
        site_id=site.id,
        status="pending",
        url_limit=2,
        robots_mode="ignore",
        max_redirects=3,
        stats_json={},
    )
    db.add(job)
    db.flush()

    class _FakeResp:
        def __init__(self, url: str) -> None:
            self.status_code = 200
            self.headers = {"content-type": "text/html; charset=utf-8"}
            self.content = (
                b"<html><body>"
                b'<a href="/blogs/news/1">blog</a>'
                b'<a href="/blogs/news/2">blog2</a>'
                b'<a href="/blogs/news/3">blog3</a>'
                b"</body></html>"
            )
            self.url = url
            self.text = self.content.decode("utf-8")

    class _FakeClient:
        def get(self, url: str, **_kwargs: Any) -> _FakeResp:
            return _FakeResp(url)

    result = crawl_site(db, job=job, site=site, client=_FakeClient())  # type: ignore[arg-type]
    assert result["fetched"] >= 1
    fetched = {
        row.url
        for row in db.scalars(
            select(CrawlUrl).where(CrawlUrl.job_id == job.id, CrawlUrl.status == "fetched")
        ).all()
    }
    assert money in fetched
    assert int((job.stats_json or {}).get("money_page_seeds") or 0) == 1


@requires_postgres
def test_money_page_seed_urls_empty_without_rows(db: Session):
    from app.services.crawler import money_page_seed_urls

    site = _site(db)
    assert money_page_seed_urls(db, site_id=site.id) == []
