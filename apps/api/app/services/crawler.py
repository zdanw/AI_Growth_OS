"""Polite HTML crawler: robots-aware BFS limited to site allowed hosts.

Safety defaults fixed by design §14: 10s timeout, 2 concurrent fetches,
2MB response cap, 500 default / 2000 hard max URLs, DNS re-check via
``SafeHttpClient`` (SSRF hardened), http(s) only.
"""

from __future__ import annotations

import uuid
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qsl, urlencode, urldefrag, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CrawlJob, CrawlUrl, MoneyPage, Site
from app.services.safe_http import (
    RedirectLimitError,
    SSRFBlockedError,
    SafeHttpClient,
    SafeHttpError,
)

REQUEST_TIMEOUT_SECONDS = 10.0
MAX_CONCURRENCY = 2
MAX_BODY_BYTES = 2 * 1024 * 1024
DEFAULT_URL_LIMIT = 500
MAX_URL_LIMIT = 2000
MAX_QUERY_PARAMS = 50
MAX_PATH_DEPTH = 20

USER_AGENT = "WebsiteIntelligenceBot/0.1 (+https://example.invalid/bot)"

_TRACKING_PARAM_PREFIXES = ("utm_",)
_TRACKING_PARAMS = frozenset(
    {
        "fbclid",
        "gclid",
        "gbraid",
        "wbraid",
        "dclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "yclid",
        "_ga",
    }
)
_HTML_CONTENT_TYPES = ("text/html", "application/xhtml+xml")


class _LinkExtractor(HTMLParser):
    """Collect ``<a href>`` targets plus the page's ``<base href>``."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []
        self.base_href: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k.lower(): v for k, v in attrs if v is not None}
        if tag.lower() == "a":
            href = values.get("href")
            if href:
                self.links.append(href)
        elif tag.lower() == "base" and self.base_href is None:
            href = values.get("href")
            if href:
                self.base_href = href


@dataclass(frozen=True)
class _FetchResult:
    url: str
    final_url: str
    http_status: int | None
    error: str | None
    body: str | None


def _host_of(url: str) -> str | None:
    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


def _allowed_hosts(site: Site) -> set[str]:
    hosts = {h.strip().lower().rstrip(".") for h in (site.allowed_hosts or []) if h.strip()}
    if hosts:
        return hosts
    domain = site.domain.strip().lower().rstrip(".")
    if "://" in domain:
        domain = urlsplit(domain).hostname or domain
    hosts = {domain}
    if domain and not domain.startswith("www."):
        hosts.add(f"www.{domain}")
    return hosts


def _seed_url(site: Site) -> str:
    domain = site.domain.strip()
    if "://" not in domain:
        domain = f"https://{domain}"
    parts = urlsplit(domain)
    if parts.hostname is None:
        raise ValueError(f"Site domain is not a valid URL: {site.domain!r}")
    path = parts.path or "/"
    return urlunsplit((parts.scheme or "https", parts.netloc, path, "", ""))


def money_page_seed_urls(db: Session, *, site_id: uuid.UUID) -> list[str]:
    """Priority seeds so money pages are crawled even when BFS hits url_limit."""
    rows = list(
        db.scalars(
            select(MoneyPage.raw_url)
            .where(MoneyPage.site_id == site_id)
            .order_by(MoneyPage.raw_url)
        ).all()
    )
    out: list[str] = []
    seen: set[str] = set()
    for raw in rows:
        url = (raw or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out


def _strip_tracking(query: str) -> str:
    pairs = [
        (k, v)
        for k, v in parse_qsl(query, keep_blank_values=True)
        if k.lower() not in _TRACKING_PARAMS
        and not k.lower().startswith(_TRACKING_PARAM_PREFIXES)
    ]
    return urlencode(pairs, doseq=True)


def dedupe_key(url: str) -> str:
    """Normalize for BFS dedupe: drop fragment/tracking, lowercase host, no default port."""
    clean, _fragment = urldefrag(url.strip())
    parts = urlsplit(clean)
    scheme = (parts.scheme or "https").lower()
    host = (parts.hostname or "").lower().rstrip(".")
    port = parts.port
    if port and not (
        (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    ):
        host = f"{host}:{port}"
    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    query = _strip_tracking(parts.query)
    return urlunsplit((scheme, host, path, query, ""))


def _is_infinite_param_trap(url: str) -> bool:
    parts = urlsplit(url)
    if len(parse_qsl(parts.query, keep_blank_values=True)) > MAX_QUERY_PARAMS:
        return True
    return len([seg for seg in parts.path.split("/") if seg]) > MAX_PATH_DEPTH


class _Robots:
    """Per-host robots.txt policy (allow-all on missing/unreachable)."""

    def __init__(self, client: SafeHttpClient, *, mode: str) -> None:
        self._client = client
        self._mode = mode
        self._parsers: dict[str, RobotFileParser] = {}

    def _parser_for(self, scheme: str, host: str) -> RobotFileParser:
        cached = self._parsers.get(host)
        if cached is not None:
            return cached
        parser = RobotFileParser()
        robots_url = f"{scheme}://{host}/robots.txt"
        parser.set_url(robots_url)
        try:
            response = self._client.get(robots_url)
            if response.status_code == 200:
                parser.parse(response.text.splitlines())
            else:
                parser.parse([])
        except (SafeHttpError, OSError):
            parser.parse([])
        self._parsers[host] = parser
        return parser

    def can_fetch(self, url: str) -> bool:
        if self._mode == "ignore_approved":
            return True
        parts = urlsplit(url)
        if parts.hostname is None:
            return False
        parser = self._parser_for((parts.scheme or "https").lower(), parts.hostname)
        return parser.can_fetch(USER_AGENT, url)


def _fetch(client: SafeHttpClient, url: str) -> _FetchResult:
    try:
        response = client.get(url, headers={"User-Agent": USER_AGENT})
    except RedirectLimitError:
        return _FetchResult(url, url, None, "too_many_redirects", None)
    except SSRFBlockedError:
        return _FetchResult(url, url, None, "ssrf_blocked", None)
    except SafeHttpError:
        return _FetchResult(url, url, None, "dns_error", None)
    except TimeoutError:
        return _FetchResult(url, url, None, "timeout", None)
    except OSError:
        return _FetchResult(url, url, None, "fetch_error", None)
    except Exception:  # noqa: BLE001 — one malformed hop must not kill the job
        return _FetchResult(url, url, None, "fetch_error", None)

    final_url = str(response.url)
    if len(response.content) > MAX_BODY_BYTES:
        return _FetchResult(url, final_url, response.status_code, "too_large", None)

    content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in _HTML_CONTENT_TYPES:
        return _FetchResult(
            url, final_url, response.status_code, "non_html", None
        )
    if response.status_code >= 400:
        return _FetchResult(
            url, final_url, response.status_code, f"http_{response.status_code}", None
        )
    try:
        body = response.text
    except Exception:  # noqa: BLE001 — mislabeled charset
        body = response.content.decode("utf-8", "replace")
    return _FetchResult(url, final_url, response.status_code, None, body)


def _extract_links(body: str, page_url: str, allowed: set[str]) -> list[str]:
    parser = _LinkExtractor()
    try:
        parser.feed(body)
        parser.close()
    except Exception:  # malformed HTML — keep whatever was parsed
        pass

    base = parser.base_href
    if base:
        page_url = urljoin(page_url, base)

    out: list[str] = []
    seen: set[str] = set()
    for href in parser.links:
        absolute = urljoin(page_url, href.strip())
        parts = urlsplit(absolute)
        if (parts.scheme or "").lower() not in ("http", "https"):
            continue
        host = (parts.hostname or "").lower().rstrip(".")
        if host not in allowed:
            continue
        clean, _fragment = urldefrag(absolute)
        if clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def crawl_site(
    db: Session,
    *,
    job: CrawlJob,
    site: Site,
    client: SafeHttpClient | None = None,
) -> dict[str, Any]:
    """Execute one crawl job; sizes are clamped to the safety defaults."""
    limit = min(max(int(job.url_limit), 1), MAX_URL_LIMIT)
    robots_mode = job.robots_mode or "respect"
    from app.config import get_settings

    http = client or SafeHttpClient(
        max_redirects=int(job.max_redirects),
        timeout=REQUEST_TIMEOUT_SECONDS,
        max_body_bytes=MAX_BODY_BYTES,
        # CIDR/IP allowlist for environments where a local proxy resolves
        # domains into non-global addresses (fake-ip DNS mode).
        allowlist=frozenset(get_settings().crawl_ip_allowlist_entries),
    )
    allowed = _allowed_hosts(site)
    robots = _Robots(http, mode=robots_mode)

    job.status = "running"
    job.stats_json = {
        "started_at": _now_iso(),
        "url_limit": limit,
        "url_limit_requested": int(job.url_limit),
        "robots_mode": robots_mode,
    }
    db.flush()
    db.commit()

    counts: Counter[str] = Counter()
    skip_reasons: Counter[str] = Counter()
    recorded: set[str] = set()
    seen: set[str] = set()
    queued: deque[str] = deque()

    def record(
        url: str,
        *,
        status: str,
        http_status: int | None = None,
        error: str | None = None,
    ) -> None:
        if url in recorded:
            return
        recorded.add(url)
        db.add(
            CrawlUrl(
                id=uuid.uuid4(),
                job_id=job.id,
                url=url,
                status=status,
                http_status=http_status,
                error=error,
                fetched_at=datetime.now(timezone.utc) if status == "fetched" else None,
            )
        )
        counts[status] += 1
        if error:
            skip_reasons[error] += 1

    def enqueue(url: str) -> None:
        if len(seen) >= limit:
            return
        key = dedupe_key(url)
        if key in seen:
            skip_reasons["duplicate_normalized"] += 1
            return
        if _is_infinite_param_trap(url):
            seen.add(key)
            record(url, status="skipped", error="infinite_param_trap")
            return
        host = _host_of(url)
        if host is None or host.lower().rstrip(".") not in allowed:
            seen.add(key)
            record(url, status="skipped", error="off_host")
            return
        seen.add(key)
        if (urlsplit(url).scheme or "").lower() not in ("http", "https"):
            record(url, status="skipped", error="unsupported_scheme")
            return
        if not robots.can_fetch(url):
            record(url, status="skipped", error="robots")
            return
        queued.append(url)

    try:
        # Homepage first, then money pages before BFS growth so quota covers
        # commercially important URLs (fixes R1-TECH-002 false "never crawled").
        enqueue(_seed_url(site))
        money_seeds = money_page_seed_urls(db, site_id=site.id)
        for url in money_seeds:
            enqueue(url)
        job.stats_json = {
            **dict(job.stats_json or {}),
            "money_page_seeds": len(money_seeds),
        }
        db.flush()
        db.commit()
        with ThreadPoolExecutor(max_workers=MAX_CONCURRENCY) as pool:
            while queued:
                batch: list[str] = []
                while queued and len(batch) < MAX_CONCURRENCY:
                    batch.append(queued.popleft())
                # Bounded per-batch wait: a hung fetch thread must not stall the
                # whole job; abandon it as timeout and keep crawling.
                futures = [(u, pool.submit(_fetch, http, u)) for u in batch]
                for url, fut in futures:
                    try:
                        result = fut.result(timeout=REQUEST_TIMEOUT_SECONDS * 2)
                    except FuturesTimeoutError:
                        result = _FetchResult(url, url, None, "timeout", None)
                    if result.error is not None:
                        record(
                            result.url,
                            status="failed" if result.http_status is None else "skipped",
                            http_status=result.http_status,
                            error=result.error,
                        )
                        continue
                    record(
                        result.url,
                        status="fetched",
                        http_status=result.http_status,
                    )
                    if result.body is not None:
                        page_url = result.final_url or result.url
                        for link in _extract_links(result.body, page_url, allowed):
                            enqueue(link)
                db.flush()
                db.commit()
    except Exception as exc:  # noqa: BLE001 — worker boundary records and re-raises
        job.status = "failed"
        job.stats_json = {
            **dict(job.stats_json or {}),
            "finished_at": _now_iso(),
            "error": str(exc),
            "fetched": counts["fetched"],
            "skipped": counts["skipped"],
            "failed": counts["failed"],
            "skip_reasons": dict(skip_reasons),
        }
        job.completed_at = datetime.now(timezone.utc)
        db.flush()
        db.commit()
        raise

    if counts["failed"] and not counts["fetched"]:
        status = "failed"
    elif counts["failed"]:
        status = "partial"
    else:
        status = "complete"

    job.status = status
    job.stats_json = {
        **dict(job.stats_json or {}),
        "finished_at": _now_iso(),
        "fetched": counts["fetched"],
        "skipped": counts["skipped"],
        "failed": counts["failed"],
        "skip_reasons": dict(skip_reasons),
        "discovered": len(seen),
        "truncated": len(seen) >= limit,
    }
    job.completed_at = datetime.now(timezone.utc)
    db.flush()
    db.commit()
    return {
        "status": status,
        "job_id": str(job.id),
        "fetched": counts["fetched"],
        "skipped": counts["skipped"],
        "failed": counts["failed"],
        "skip_reasons": dict(skip_reasons),
    }


__all__ = [
    "DEFAULT_URL_LIMIT",
    "MAX_BODY_BYTES",
    "MAX_CONCURRENCY",
    "MAX_URL_LIMIT",
    "REQUEST_TIMEOUT_SECONDS",
    "crawl_site",
    "dedupe_key",
    "money_page_seed_urls",
]
