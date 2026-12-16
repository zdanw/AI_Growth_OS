"""Evidence Builder: assemble immutable evidence_snapshot_json from phase-1 tables.

Task 2 — reads only phase-1 sources (LPV / GSC / GA4 / crawl / coverage /
``url_relation_versions``). Never reads runtime ``url_relations``. Does not
perform rule judgments (that is the diagnosis engine).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    BusinessProfile,
    CrawlJob,
    CrawlUrl,
    Ga4ConversionDaily,
    GscPageDaily,
    GscQueryDaily,
    GscQueryPageDaily,
    IdentityRuleVersion,
    MoneyPage,
    PageValueRow,
    PageValueSnapshot,
    Site,
    SiteValueHead,
    SourceDateCoverage,
    UrlRelationVersion,
)
from app.services.backlink_import import load_backlink_snapshot_block
from app.services.coverage import (
    DATASET_GA4_LANDING_EVENT,
    DATASET_GSC_PAGE,
    DATASET_GSC_QUERY,
    DATASET_GSC_QUERY_PAGE,
)
from app.services.url_identity import UnknownAlgorithmVersion, normalize_url

SNAPSHOT_MAX_BYTES = 2 * 1024 * 1024
PRIMARY_WINDOW_DAYS = 28
BASELINE_WINDOW_DAYS = 84  # R2-CTR-001 default baseline_window_days
DEFAULT_CHANNEL = "organic"

# Successful crawl job terminal statuses (phase-1 crawl_jobs.status).
_CRAWL_SUCCESS_STATUSES = frozenset({"complete", "partial"})

# R3-LINK inbound filter.
# Phase-1 ``url_relations`` / ``url_relation_versions`` persist open ``relation_type``
# text; the codebase's known built-ins are ``canonical`` / ``redirect``
# (``TRAVERSABLE_TYPES`` in url_relations.py) used for identity graph traversal —
# NOT hyperlink inbound degree. Crawler BFS extracts ``<a href>`` but does not
# write link edges into ``url_relations``. R3-LINK therefore counts only
# ``relation_type == "link"`` edges when present; canonical/redirect are excluded.
# When a pinned graph has no link edges, inbound counts are empty and a
# ``limitations`` entry records that phase-1 does not persist hyperlink graphs.
INBOUND_RELATION_TYPES = frozenset({"link"})

_GSC_DATASETS = (DATASET_GSC_PAGE, DATASET_GSC_QUERY, DATASET_GSC_QUERY_PAGE)

_CONTENT_METRICS_LIMITATION = (
    "R3-CONTENT cannot be recomputed from this freeze alone: phase-1 "
    "crawl_urls does not persist content_text/word_count/h2_count "
    "(availability.content_metrics.reason=crawl_content_not_persisted_phase1)."
)

_LINK_GRAPH_LIMITATION = (
    "R3-LINK inbound counts only relation_type=link edges from the pinned "
    "url_relation_versions graph; phase-1 typically stores canonical/redirect "
    "identity edges only (no hyperlink inbound graph)."
)


class EvidenceBuildError(Exception):
    """Evidence assembly failure (e.g. snapshot exceeds size cap)."""

    def __init__(self, reason: str, message: str = "") -> None:
        self.reason = reason
        super().__init__(message or reason)


def _canonicalize(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _canonicalize(value[k]) for k in sorted(value, key=str)}
    if isinstance(value, (list, tuple)):
        return [_canonicalize(v) for v in value]
    if isinstance(value, (uuid.UUID, date, datetime)):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    return value


def fingerprint_payload(payload: Any) -> str:
    """Stable SHA-256 over canonical JSON (matches phase-1 fingerprint style)."""
    body = json.dumps(
        _canonicalize(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def snapshot_json_size(snapshot: dict[str, Any]) -> int:
    return len(
        json.dumps(
            _canonicalize(snapshot),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    )


def window_dates(*, end: date, window_days: int) -> list[date]:
    if window_days < 1:
        raise EvidenceBuildError("invalid_window", "window_days must be >= 1")
    return [end - timedelta(days=i) for i in range(window_days - 1, -1, -1)]


def baseline_window_dates(
    *,
    data_through_date: date,
    primary_window_days: int = PRIMARY_WINDOW_DAYS,
    baseline_window_days: int = BASELINE_WINDOW_DAYS,
) -> list[date]:
    """Baseline window ending the day before the primary window starts.

    Primary = [data_through - (primary_days-1) .. data_through].
    Baseline end = data_through - primary_days (no overlap with primary).
    """
    baseline_end = data_through_date - timedelta(days=primary_window_days)
    return window_dates(end=baseline_end, window_days=baseline_window_days)


def inbound_counts_from_graph(graph_json: dict[str, Any] | None) -> dict[str, int]:
    """Compute R3-LINK inbound degree from pinned ``url_relation_versions.graph_json``.

    Counts only ``relation_type`` in ``INBOUND_RELATION_TYPES`` (``link``) with
    non-``conflict`` status. Does not consult runtime ``url_relations``.
    See module comment on why canonical/redirect are excluded.
    """
    counts: dict[str, int] = {}
    for edge in (graph_json or {}).get("edges") or []:
        if edge.get("status") == "conflict":
            continue
        if edge.get("relation_type") not in INBOUND_RELATION_TYPES:
            continue
        to_id = edge.get("to_identity_id")
        if not to_id:
            continue
        key = str(to_id)
        counts[key] = counts.get(key, 0) + 1
    return counts


def _iso(d: date | datetime | None) -> str | None:
    if d is None:
        return None
    if isinstance(d, datetime):
        return d.isoformat()
    return d.isoformat()


def _dec(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(value)


def _coverage_block(
    db: Session,
    *,
    site_id: uuid.UUID,
    source: str,
    dataset: str,
    days: list[date],
) -> dict[str, Any]:
    rows = db.scalars(
        select(SourceDateCoverage).where(
            SourceDateCoverage.site_id == site_id,
            SourceDateCoverage.source == source,
            SourceDateCoverage.dataset == dataset,
            SourceDateCoverage.date.in_(days),
        )
    ).all()
    by_date = {r.date: r for r in rows}
    day_entries: list[dict[str, Any]] = []
    missing_dates: list[str] = []
    generations: dict[str, int] = {}
    for day in days:
        key = day.isoformat()
        row = by_date.get(day)
        if row is None:
            missing_dates.append(key)
            continue
        generations[key] = int(row.coverage_generation)
        day_entries.append(
            {
                "date": key,
                "status": row.status,  # pass-through; missing ≠ invent complete/0
                "coverage_generation": int(row.coverage_generation),
                "content_fingerprint": row.content_fingerprint,
            }
        )
    max_gen = max(generations.values()) if generations else None
    return {
        "dataset": dataset,
        "source": source,
        "days": day_entries,
        "missing_dates": missing_dates,
        "generations": generations,
        "max_generation": max_gen,
    }


def _dataset_availability(coverage: dict[str, Any]) -> dict[str, Any]:
    missing = coverage.get("missing_dates") or []
    available = len(missing) == 0 and bool(coverage.get("days")) and all(
        d.get("status") == "complete" for d in coverage.get("days") or []
    )
    return {
        "available": available,
        "reason": None if available else "gsc_coverage",
        "missing_dates": list(missing),
    }


def _gsc_multi_availability(
    coverages: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    datasets = {name: _dataset_availability(cov) for name, cov in coverages.items()}
    available = all(d["available"] for d in datasets.values()) if datasets else False
    missing_any: list[str] = []
    for name, d in datasets.items():
        for day in d.get("missing_dates") or []:
            missing_any.append(f"{name}:{day}")
    return {
        "available": available,
        "reason": None if available else "gsc_coverage",
        "datasets": datasets,
        "missing_dates": missing_any,
    }


def _rankable_rows_from_snapshot(
    db: Session, *, snapshot_id: uuid.UUID
) -> tuple[list[dict[str, Any]], int, int]:
    all_rows = list(
        db.scalars(select(PageValueRow).where(PageValueRow.snapshot_id == snapshot_id)).all()
    )
    excluded_partial = 0
    excluded_unknown = 0
    rankable: list[PageValueRow] = []
    for row in all_rows:
        status = row.landing_page_realized_value_status
        if status == "partial":
            excluded_partial += 1
            continue
        if status == "unknown":
            excluded_unknown += 1
            continue
        if not row.is_rankable or status != "known":
            continue
        rankable.append(row)

    rankable.sort(
        key=lambda r: (
            -(r.landing_page_realized_value or Decimal("0")),
            str(r.url_identity_id),
        )
    )
    ranked_rows = [
        {
            "url_identity_id": str(r.url_identity_id),
            "value": _dec(r.landing_page_realized_value),
            "rank": idx,
            "status": r.landing_page_realized_value_status,
        }
        for idx, r in enumerate(rankable, start=1)
    ]
    return ranked_rows, excluded_partial, excluded_unknown


def _load_prev_lpv(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str,
    window_days: int,
    current: PageValueSnapshot | None,
) -> dict[str, Any]:
    if current is None:
        return {
            "prev_page_value_snapshot_id": None,
            "prev_identity_rules_version": None,
            "prev_rows": [],
            "prev_excluded_partial_count": 0,
            "prev_excluded_unknown_count": 0,
        }

    prev = db.scalar(
        select(PageValueSnapshot)
        .where(
            PageValueSnapshot.site_id == site_id,
            PageValueSnapshot.channel == channel,
            PageValueSnapshot.window_days == window_days,
            PageValueSnapshot.id != current.id,
            PageValueSnapshot.created_at < current.created_at,
        )
        .order_by(PageValueSnapshot.created_at.desc())
        .limit(1)
    )
    if prev is None:
        return {
            "prev_page_value_snapshot_id": None,
            "prev_identity_rules_version": None,
            "prev_rows": [],
            "prev_excluded_partial_count": 0,
            "prev_excluded_unknown_count": 0,
        }

    rows, excl_p, excl_u = _rankable_rows_from_snapshot(db, snapshot_id=prev.id)
    return {
        "prev_page_value_snapshot_id": str(prev.id),
        # 相邻快照身份规则版本——R3-DROP-001 版本迁移门禁（identity_rules_changed）
        "prev_identity_rules_version": prev.identity_rules_version,
        "prev_rows": rows,
        "prev_excluded_partial_count": excl_p,
        "prev_excluded_unknown_count": excl_u,
    }


def _load_lpv(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str,
    window_days: int,
) -> tuple[SiteValueHead | None, PageValueSnapshot | None, dict[str, Any]]:
    head = db.get(SiteValueHead, (site_id, channel, window_days))
    empty_prev = {
        "prev_page_value_snapshot_id": None,
        "prev_identity_rules_version": None,
        "prev_rows": [],
        "prev_excluded_partial_count": 0,
        "prev_excluded_unknown_count": 0,
    }
    if head is None or head.current_snapshot_id is None:
        return head, None, {
            "available": False,
            "reason": "lpv_missing",
            "rows": [],
            "excluded_partial_count": 0,
            "excluded_unknown_count": 0,
            **empty_prev,
        }

    snapshot = db.get(PageValueSnapshot, head.current_snapshot_id)
    if snapshot is None:
        return head, None, {
            "available": False,
            "reason": "lpv_snapshot_missing",
            "rows": [],
            "excluded_partial_count": 0,
            "excluded_unknown_count": 0,
            **empty_prev,
        }

    ranked_rows, excluded_partial, excluded_unknown = _rankable_rows_from_snapshot(
        db, snapshot_id=snapshot.id
    )
    prev_block = _load_prev_lpv(
        db,
        site_id=site_id,
        channel=channel,
        window_days=window_days,
        current=snapshot,
    )

    lpv_available = not bool(head.is_stale)
    reason = "lpv_stale" if head.is_stale else None
    return head, snapshot, {
        "available": lpv_available,
        "reason": reason,
        "rows": ranked_rows,
        "excluded_partial_count": excluded_partial,
        "excluded_unknown_count": excluded_unknown,
        "is_stale": bool(head.is_stale),
        "stale_reason": head.stale_reason,
        **prev_block,
    }


def _candidate_identity_ids(
    db: Session,
    *,
    site_id: uuid.UUID,
    lpv_rows: list[dict[str, Any]],
) -> set[uuid.UUID]:
    ids: set[uuid.UUID] = set()
    for row in lpv_rows:
        ids.add(uuid.UUID(row["url_identity_id"]))
    money = db.scalars(select(MoneyPage).where(MoneyPage.site_id == site_id)).all()
    for mp in money:
        if mp.url_identity_id is not None:
            ids.add(mp.url_identity_id)
    return ids


def _aggregate_gsc_pages(
    db: Session,
    *,
    site_id: uuid.UUID,
    days: list[date],
    candidate_ids: set[uuid.UUID],
) -> list[dict[str, Any]]:
    if not candidate_ids:
        return []
    rows = db.scalars(
        select(GscPageDaily).where(
            GscPageDaily.site_id == site_id,
            GscPageDaily.date.in_(days),
            GscPageDaily.url_identity_id.in_(list(candidate_ids)),
        )
    ).all()
    by_id: dict[uuid.UUID, dict[date, GscPageDaily]] = {}
    for row in rows:
        if row.url_identity_id is None:
            continue
        by_id.setdefault(row.url_identity_id, {})[row.date] = row

    out: list[dict[str, Any]] = []
    for uid in sorted(candidate_ids, key=str):
        day_map = by_id.get(uid, {})
        daily: list[dict[str, Any]] = []
        missing_row_dates: list[str] = []
        clicks = 0
        impressions = 0
        for day in days:
            key = day.isoformat()
            row = day_map.get(day)
            if row is None:
                missing_row_dates.append(key)
                # 缺行 ≠ 0：不写入 impressions=0
                continue
            clicks += int(row.clicks)
            impressions += int(row.impressions)
            daily.append(
                {
                    "date": key,
                    "clicks": int(row.clicks),
                    "impressions": int(row.impressions),
                    "ctr": _dec(row.ctr),
                    "position": _dec(row.position),
                }
            )
        if not daily and not missing_row_dates:
            continue
        if not daily and missing_row_dates == [d.isoformat() for d in days]:
            out.append(
                {
                    "url_identity_id": str(uid),
                    "clicks": None,
                    "impressions": None,
                    "missing_row_dates": missing_row_dates,
                    "daily": daily,
                    "absent_entire_window": True,
                }
            )
            continue
        out.append(
            {
                "url_identity_id": str(uid),
                "clicks": clicks,
                "impressions": impressions,
                "missing_row_dates": missing_row_dates,
                "daily": daily,
            }
        )
    return out


def _aggregate_gsc_query_pages(
    db: Session,
    *,
    site_id: uuid.UUID,
    days: list[date],
    candidate_ids: set[uuid.UUID],
) -> list[dict[str, Any]]:
    if not candidate_ids:
        return []
    rows = db.scalars(
        select(GscQueryPageDaily).where(
            GscQueryPageDaily.site_id == site_id,
            GscQueryPageDaily.date.in_(days),
            GscQueryPageDaily.url_identity_id.in_(list(candidate_ids)),
        )
    ).all()
    buckets: dict[tuple[str, uuid.UUID], dict[str, Any]] = {}
    for row in rows:
        if row.url_identity_id is None:
            continue
        key = (row.query, row.url_identity_id)
        bucket = buckets.get(key)
        if bucket is None:
            bucket = {
                "query": row.query,
                "url_identity_id": str(row.url_identity_id),
                "clicks": 0,
                "impressions": 0,
                "position_weight": Decimal("0"),
                "days_present": 0,
            }
            buckets[key] = bucket
        bucket["clicks"] += int(row.clicks)
        bucket["impressions"] += int(row.impressions)
        if row.position is not None:
            bucket["position_weight"] += Decimal(row.position) * int(row.impressions)
        bucket["days_present"] += 1

    out: list[dict[str, Any]] = []
    for bucket in buckets.values():
        imps = int(bucket["impressions"])
        avg_pos = None
        if imps > 0 and bucket["position_weight"] is not None:
            avg_pos = str(bucket["position_weight"] / Decimal(imps))
        out.append(
            {
                "query": bucket["query"],
                "url_identity_id": bucket["url_identity_id"],
                "clicks": int(bucket["clicks"]),
                "impressions": imps,
                "avg_position": avg_pos,
                "days_present": int(bucket["days_present"]),
            }
        )
    out.sort(key=lambda r: (r["query"], r["url_identity_id"]))
    return out


def _aggregate_gsc_queries(
    db: Session,
    *,
    site_id: uuid.UUID,
    days: list[date],
    candidate_queries: set[str],
) -> list[dict[str, Any]]:
    if not candidate_queries:
        return []
    rows = db.scalars(
        select(GscQueryDaily).where(
            GscQueryDaily.site_id == site_id,
            GscQueryDaily.date.in_(days),
            GscQueryDaily.query.in_(list(candidate_queries)),
        )
    ).all()
    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        bucket = buckets.get(row.query)
        if bucket is None:
            bucket = {
                "query": row.query,
                "clicks": 0,
                "impressions": 0,
                "position_weight": Decimal("0"),
            }
            buckets[row.query] = bucket
        bucket["clicks"] += int(row.clicks)
        bucket["impressions"] += int(row.impressions)
        if row.position is not None:
            bucket["position_weight"] += Decimal(row.position) * int(row.impressions)
    out: list[dict[str, Any]] = []
    for bucket in buckets.values():
        imps = int(bucket["impressions"])
        avg_pos = None
        if imps > 0:
            avg_pos = str(bucket["position_weight"] / Decimal(imps))
        out.append(
            {
                "query": bucket["query"],
                "clicks": int(bucket["clicks"]),
                "impressions": imps,
                "avg_position": avg_pos,
            }
        )
    out.sort(key=lambda r: r["query"])
    return out


def _assemble_gsc_window(
    db: Session,
    *,
    site_id: uuid.UUID,
    days: list[date],
    candidate_ids: set[uuid.UUID],
) -> dict[str, Any]:
    page_aggregates = _aggregate_gsc_pages(
        db, site_id=site_id, days=days, candidate_ids=candidate_ids
    )
    query_page_aggregates = _aggregate_gsc_query_pages(
        db, site_id=site_id, days=days, candidate_ids=candidate_ids
    )
    candidate_queries = {r["query"] for r in query_page_aggregates}
    query_aggregates = _aggregate_gsc_queries(
        db, site_id=site_id, days=days, candidate_queries=candidate_queries
    )
    return {
        "page_aggregates": page_aggregates,
        "query_aggregates": query_aggregates,
        "query_page_aggregates": query_page_aggregates,
        "window": {
            "start": days[0].isoformat() if days else None,
            "end": days[-1].isoformat() if days else None,
            "days": len(days),
        },
    }


def _load_ga4_conversions(
    db: Session,
    *,
    site_id: uuid.UUID,
    days: list[date],
    candidate_ids: set[uuid.UUID],
) -> list[dict[str, Any]]:
    """GA4 conversions as aggregates (AI_DIAGNOSIS_RULES §10: 快照只存规则所需
    聚合结果，不复制原始 landing-path 行；url_identity 维度当前无规则消费).
    """
    stmt = select(Ga4ConversionDaily).where(
        Ga4ConversionDaily.site_id == site_id,
        Ga4ConversionDaily.date.in_(days),
    )
    if candidate_ids:
        stmt = stmt.where(
            (Ga4ConversionDaily.url_identity_id.in_(list(candidate_ids)))
            | (Ga4ConversionDaily.url_identity_id.is_(None))
        )
    rows = db.scalars(stmt).all()

    # 聚合键含 status/currency，避免跨状态/币种混淆求和
    totals: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        key = (
            row.date,
            row.event_name,
            str(row.conversion_definition_id),
            row.source_currency,
            row.row_result_status,
        )
        bucket = totals.setdefault(
            key,
            {
                "date": row.date.isoformat(),
                "event_name": row.event_name,
                "conversion_definition_id": str(row.conversion_definition_id),
                "source_currency": row.source_currency,
                "row_result_status": row.row_result_status,
                "event_count": 0,
                "realized_value_component": Decimal(0),
            },
        )
        bucket["event_count"] += int(row.event_count)
        if row.realized_value_component is not None:
            bucket["realized_value_component"] += row.realized_value_component

    out: list[dict[str, Any]] = []
    for key in sorted(totals):
        bucket = dict(totals[key])
        bucket["realized_value_component"] = _dec(bucket["realized_value_component"])
        out.append(bucket)
    return out


def _normalize_key(
    url: str,
    *,
    rules: dict[str, Any] | None,
    algorithm_version: str | None,
) -> str:
    """Best-effort identity normalize; fall back to stripped raw URL."""
    if rules and algorithm_version:
        try:
            return normalize_url(url, rules, algorithm_version)
        except (UnknownAlgorithmVersion, ValueError, TypeError):
            pass
    return url.strip()


def _load_crawl(
    db: Session,
    *,
    site_id: uuid.UUID,
    identity_rules_version: int | None,
    normalization_algorithm_version: str | None,
) -> dict[str, Any]:
    money_pages = list(
        db.scalars(select(MoneyPage).where(MoneyPage.site_id == site_id)).all()
    )
    money_count = len(money_pages)

    rules_json: dict[str, Any] | None = None
    algo = normalization_algorithm_version
    if identity_rules_version is not None:
        ir = db.scalar(
            select(IdentityRuleVersion).where(
                IdentityRuleVersion.site_id == site_id,
                IdentityRuleVersion.version == identity_rules_version,
            )
        )
        if ir is not None:
            rules_json = dict(ir.rules_json or {})
            algo = algo or ir.normalization_algorithm_version

    # CrawlUrl has no url_identity_id — match via normalized URL key when helpers exist.
    money_by_norm: dict[str, MoneyPage] = {}
    for mp in money_pages:
        key = _normalize_key(mp.raw_url, rules=rules_json, algorithm_version=algo)
        money_by_norm[key] = mp

    job = db.scalar(
        select(CrawlJob)
        .where(
            CrawlJob.site_id == site_id,
            CrawlJob.status.in_(list(_CRAWL_SUCCESS_STATUSES)),
        )
        .order_by(CrawlJob.completed_at.desc().nullslast(), CrawlJob.created_at.desc())
        .limit(1)
    )
    if job is None:
        return {
            "available": False,
            "reason": "crawl_no_data",
            "job_id": None,
            "job_status": None,
            "pages": [],
            "coverage_ratio": 0.0,
            "crawl_data_version": None,
            "crawl_fingerprint": fingerprint_payload({"pages": []}),
            "match_mode": "normalized_url",
        }

    crawl_rows = list(
        db.scalars(select(CrawlUrl).where(CrawlUrl.job_id == job.id)).all()
    )
    pages: list[dict[str, Any]] = []
    covered_ids: set[uuid.UUID] = set()
    for row in crawl_rows:
        key = _normalize_key(row.url, rules=rules_json, algorithm_version=algo)
        mp = money_by_norm.get(key)
        if mp is None:
            continue
        if mp.url_identity_id is not None:
            covered_ids.add(mp.url_identity_id)
        pages.append(
            {
                "id": str(row.id),
                "crawl_url_id": str(row.id),
                "url": row.url,
                "url_identity_id": str(mp.url_identity_id) if mp.url_identity_id else None,
                "status": row.status,
                "error": row.error,
                "http_status": row.http_status,
                # Phase-1 crawl_urls has no word_count/h2_count — null + explicit unavailability.
                "word_count": None,
                "h2_count": None,
                "fetched_at": _iso(row.fetched_at),
            }
        )
    pages.sort(key=lambda p: p["url"])
    covered = len(covered_ids) if any(mp.url_identity_id for mp in money_pages) else len(pages)
    ratio = (covered / money_count) if money_count else 0.0
    available = money_count == 0 or ratio >= 0.5
    crawl_fp = fingerprint_payload({"job_id": str(job.id), "pages": pages})
    return {
        "available": available,
        "reason": None if available else "crawl_no_data",
        "job_id": str(job.id),
        "job_status": job.status,
        "pages": pages,
        "coverage_ratio": ratio,
        "crawl_data_version": str(job.id),
        "crawl_fingerprint": crawl_fp,
        "match_mode": "normalized_url",
    }


def _load_relations(
    db: Session,
    *,
    site_id: uuid.UUID,
    url_relation_version: int | None,
) -> dict[str, Any]:
    if url_relation_version is None:
        pinned = db.scalar(
            select(UrlRelationVersion)
            .where(UrlRelationVersion.site_id == site_id)
            .order_by(UrlRelationVersion.version.desc())
            .limit(1)
        )
    else:
        pinned = db.scalar(
            select(UrlRelationVersion).where(
                UrlRelationVersion.site_id == site_id,
                UrlRelationVersion.version == url_relation_version,
            )
        )
    if pinned is None:
        return {
            "available": False,
            "reason": "url_relation_version_missing",
            "url_relation_version": url_relation_version,
            "url_relation_version_id": None,
            "inbound": [],
            "inbound_relation_types": sorted(INBOUND_RELATION_TYPES),
            "graph_hash": None,
            "has_link_edges": False,
        }

    graph = dict(pinned.graph_json or {})
    counts = inbound_counts_from_graph(graph)
    has_link = any(
        e.get("relation_type") in INBOUND_RELATION_TYPES
        for e in (graph.get("edges") or [])
    )
    inbound = [
        {"url_identity_id": uid, "inbound_count": counts[uid]}
        for uid in sorted(counts.keys())
    ]
    return {
        "available": True,
        "reason": None,
        "url_relation_version": pinned.version,
        "url_relation_version_id": str(pinned.id),
        "inbound": inbound,
        "inbound_relation_types": sorted(INBOUND_RELATION_TYPES),
        "graph_hash": pinned.graph_hash,
        "has_link_edges": has_link,
    }


def _load_brand(db: Session, *, site_id: uuid.UUID) -> dict[str, Any]:
    profile = db.scalar(
        select(BusinessProfile).where(BusinessProfile.site_id == site_id)
    )
    profile_json = dict(profile.profile_json) if profile and profile.profile_json else {}
    brand_name = profile_json.get("brand_name")
    if isinstance(brand_name, str):
        brand_name_norm = brand_name.strip() or None
    else:
        brand_name_norm = None
    # Raw list available for rules to union with config brand_terms_extra later.
    brand_terms: list[str] = []
    if brand_name_norm:
        brand_terms.append(brand_name_norm)
    return {
        "brand_name": brand_name_norm,
        "brand_terms": brand_terms,
        "profile_updated_at": _iso(profile.updated_at) if profile else None,
    }


def _load_money_pages(db: Session, *, site_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(MoneyPage)
        .where(MoneyPage.site_id == site_id)
        .order_by(MoneyPage.raw_url)
    ).all()
    return [
        {
            "url_identity_id": str(r.url_identity_id) if r.url_identity_id else None,
            "category": r.category,
            "raw_url": r.raw_url,
        }
        for r in rows
    ]


def build_evidence_snapshot(
    db: Session,
    *,
    site_id: uuid.UUID,
    data_through_date: date,
    diagnosed_at: datetime,
    ruleset_version: str,
    diagnosis_rule_config_version: int | str,
    channel: str = DEFAULT_CHANNEL,
    window_days: int = PRIMARY_WINDOW_DAYS,
    baseline_window_days: int = BASELINE_WINDOW_DAYS,
) -> dict[str, Any]:
    """Assemble a frozen evidence snapshot for one diagnosis run.

    Returns the snapshot dict. Raises ``EvidenceBuildError`` with
    ``reason='snapshot_too_large'`` when serialized size exceeds 2MB
    (no truncation / forging).
    """
    site = db.get(Site, site_id)
    if site is None:
        raise EvidenceBuildError("site_not_found", f"site {site_id} not found")

    days = window_dates(end=data_through_date, window_days=window_days)
    baseline_days = baseline_window_dates(
        data_through_date=data_through_date,
        primary_window_days=window_days,
        baseline_window_days=baseline_window_days,
    )

    _head, snapshot, lpv_block = _load_lpv(
        db, site_id=site_id, channel=channel, window_days=window_days
    )

    if snapshot is not None:
        config_version = snapshot.config_version
        identity_rules_version = snapshot.identity_rules_version
        normalization_algorithm_version = snapshot.normalization_algorithm_version
        url_relation_version = snapshot.url_relation_version
        calculation_version = snapshot.calculation_version
        page_value_snapshot_id = str(snapshot.id)
        lpv_input_fingerprint = snapshot.input_fingerprint
    else:
        config_version = None
        identity_rules_version = None
        normalization_algorithm_version = None
        url_relation_version = None
        calculation_version = None
        page_value_snapshot_id = None
        lpv_input_fingerprint = None

    candidate_ids = _candidate_identity_ids(
        db, site_id=site_id, lpv_rows=list(lpv_block.get("rows") or [])
    )
    # Also include previous rankable pages so drop/baseline candidates stay complete.
    for row in lpv_block.get("prev_rows") or []:
        candidate_ids.add(uuid.UUID(row["url_identity_id"]))

    gsc_page_cov = _coverage_block(
        db, site_id=site_id, source="gsc", dataset=DATASET_GSC_PAGE, days=days
    )
    gsc_query_cov = _coverage_block(
        db, site_id=site_id, source="gsc", dataset=DATASET_GSC_QUERY, days=days
    )
    gsc_qp_cov = _coverage_block(
        db, site_id=site_id, source="gsc", dataset=DATASET_GSC_QUERY_PAGE, days=days
    )
    ga4_cov = _coverage_block(
        db,
        site_id=site_id,
        source="ga4",
        dataset=DATASET_GA4_LANDING_EVENT,
        days=days,
    )

    base_page_cov = _coverage_block(
        db,
        site_id=site_id,
        source="gsc",
        dataset=DATASET_GSC_PAGE,
        days=baseline_days,
    )
    base_query_cov = _coverage_block(
        db,
        site_id=site_id,
        source="gsc",
        dataset=DATASET_GSC_QUERY,
        days=baseline_days,
    )
    base_qp_cov = _coverage_block(
        db,
        site_id=site_id,
        source="gsc",
        dataset=DATASET_GSC_QUERY_PAGE,
        days=baseline_days,
    )

    primary_gsc = _assemble_gsc_window(
        db, site_id=site_id, days=days, candidate_ids=candidate_ids
    )
    baseline_gsc = _assemble_gsc_window(
        db, site_id=site_id, days=baseline_days, candidate_ids=candidate_ids
    )

    ga4_conversions = _load_ga4_conversions(
        db, site_id=site_id, days=days, candidate_ids=candidate_ids
    )
    crawl_block = _load_crawl(
        db,
        site_id=site_id,
        identity_rules_version=identity_rules_version,
        normalization_algorithm_version=normalization_algorithm_version,
    )
    relations_block = _load_relations(
        db, site_id=site_id, url_relation_version=url_relation_version
    )
    brand_block = _load_brand(db, site_id=site_id)
    money_pages = _load_money_pages(db, site_id=site_id)
    backlinks_block = load_backlink_snapshot_block(db, site_id=site_id)

    gsc_avail = _gsc_multi_availability(
        {
            DATASET_GSC_PAGE: gsc_page_cov,
            DATASET_GSC_QUERY: gsc_query_cov,
            DATASET_GSC_QUERY_PAGE: gsc_qp_cov,
        }
    )
    baseline_avail = _gsc_multi_availability(
        {
            DATASET_GSC_PAGE: base_page_cov,
            DATASET_GSC_QUERY: base_query_cov,
            DATASET_GSC_QUERY_PAGE: base_qp_cov,
        }
    )
    ga4_avail = {
        "available": len(ga4_cov["missing_dates"]) == 0
        and bool(ga4_cov["days"])
        and all(d.get("status") == "complete" for d in ga4_cov["days"]),
        "reason": None,
    }
    if not ga4_avail["available"]:
        ga4_avail["reason"] = "ga4_coverage"

    content_metrics_avail = {
        "available": False,
        "reason": "crawl_content_not_persisted_phase1",
    }

    availability = {
        "lpv": {
            "available": bool(lpv_block.get("available")),
            "reason": lpv_block.get("reason"),
        },
        "gsc": gsc_avail,
        "baseline": baseline_avail,
        "ga4": ga4_avail,
        "crawl": {
            "available": bool(crawl_block.get("available")),
            "reason": crawl_block.get("reason"),
        },
        "relations": {
            "available": bool(relations_block.get("available")),
            "reason": relations_block.get("reason"),
        },
        "content_metrics": content_metrics_avail,
        "backlinks": {
            "available": bool(backlinks_block.get("current_heads")),
            "reason": None
            if backlinks_block.get("current_heads")
            else "backlinks_missing",
        },
    }

    limitations: list[str] = [_CONTENT_METRICS_LIMITATION]
    if not relations_block.get("has_link_edges"):
        limitations.append(_LINK_GRAPH_LIMITATION)
    limitations.append(
        "CrawlUrl has no url_identity_id; money-page matching uses phase-1 "
        "normalize_url when identity rules are pinned (match_mode=normalized_url)."
    )

    # Trimmed input_manifest: versions / generations / hashes / window pins only.
    # Content lives once under top-level evidence keys; content_fingerprints keep
    # the assembly fingerprint sensitive to source mutations.
    content_fingerprints = {
        "lpv_rows": fingerprint_payload(lpv_block.get("rows")),
        "lpv_prev_rows": fingerprint_payload(lpv_block.get("prev_rows")),
        "gsc_primary": fingerprint_payload(primary_gsc),
        "gsc_baseline": fingerprint_payload(baseline_gsc),
        "ga4_conversions": fingerprint_payload(ga4_conversions),
        "crawl_pages": crawl_block.get("crawl_fingerprint"),
        "inbound": fingerprint_payload(relations_block.get("inbound")),
        "brand": fingerprint_payload(brand_block),
        "money_pages": fingerprint_payload(money_pages),
        "backlinks": fingerprint_payload(backlinks_block),
        "coverage_primary": fingerprint_payload(
            {
                "gsc_page": gsc_page_cov,
                "gsc_query": gsc_query_cov,
                "gsc_query_page": gsc_qp_cov,
                "ga4": ga4_cov,
            }
        ),
        "coverage_baseline": fingerprint_payload(
            {
                "gsc_page": base_page_cov,
                "gsc_query": base_query_cov,
                "gsc_query_page": base_qp_cov,
            }
        ),
    }

    input_manifest: dict[str, Any] = {
        "site_id": str(site_id),
        "channel": channel,
        "window_days": window_days,
        "baseline_window_days": baseline_window_days,
        "data_through_date": data_through_date.isoformat(),
        "page_value_snapshot_id": page_value_snapshot_id,
        "prev_page_value_snapshot_id": lpv_block.get("prev_page_value_snapshot_id"),
        "lpv_input_fingerprint": lpv_input_fingerprint,
        "config_version": config_version,
        "identity_rules_version": identity_rules_version,
        "normalization_algorithm_version": normalization_algorithm_version,
        "url_relation_version": relations_block.get("url_relation_version"),
        "url_relation_version_id": relations_block.get("url_relation_version_id"),
        "url_relation_graph_hash": relations_block.get("graph_hash"),
        "calculation_version": calculation_version,
        "diagnosis_rule_config_version": diagnosis_rule_config_version,
        "ruleset_version": ruleset_version,
        "gsc_coverage_generation": {
            "gsc_page": gsc_page_cov.get("generations"),
            "gsc_query": gsc_query_cov.get("generations"),
            "gsc_query_page": gsc_qp_cov.get("generations"),
        },
        "gsc_baseline_coverage_generation": {
            "gsc_page": base_page_cov.get("generations"),
            "gsc_query": base_query_cov.get("generations"),
            "gsc_query_page": base_qp_cov.get("generations"),
        },
        "ga4_coverage_generation": ga4_cov.get("generations"),
        "crawl_data_version": crawl_block.get("crawl_data_version"),
        "crawl_fingerprint": crawl_block.get("crawl_fingerprint"),
        "brand_name": brand_block.get("brand_name"),
        "content_fingerprints": content_fingerprints,
    }
    input_fingerprint = fingerprint_payload(input_manifest)

    snapshot_out: dict[str, Any] = {
        # --- version pin checklist (verbatim keys) ---
        "site_id": str(site_id),
        "page_value_snapshot_id": page_value_snapshot_id,
        "input_manifest": input_manifest,
        "input_fingerprint": input_fingerprint,
        "gsc_coverage_generation": {
            "gsc_page": gsc_page_cov.get("max_generation"),
            "gsc_query": gsc_query_cov.get("max_generation"),
            "gsc_query_page": gsc_qp_cov.get("max_generation"),
            "by_dataset": {
                "gsc_page": gsc_page_cov.get("generations"),
                "gsc_query": gsc_query_cov.get("generations"),
                "gsc_query_page": gsc_qp_cov.get("generations"),
            },
            "baseline": {
                "gsc_page": base_page_cov.get("max_generation"),
                "gsc_query": base_query_cov.get("max_generation"),
                "gsc_query_page": base_qp_cov.get("max_generation"),
                "by_dataset": {
                    "gsc_page": base_page_cov.get("generations"),
                    "gsc_query": base_query_cov.get("generations"),
                    "gsc_query_page": base_qp_cov.get("generations"),
                },
            },
        },
        "ga4_coverage_generation": {
            "ga4_landing_event": ga4_cov.get("max_generation"),
            "by_dataset": {"ga4_landing_event": ga4_cov.get("generations")},
        },
        "crawl_data_version": crawl_block.get("crawl_data_version"),
        "crawl_fingerprint": crawl_block.get("crawl_fingerprint"),
        "config_version": config_version,
        "identity_rules_version": identity_rules_version,
        "normalization_algorithm_version": normalization_algorithm_version,
        "url_relation_version": relations_block.get("url_relation_version"),
        "calculation_version": calculation_version,
        "diagnosis_rule_config_version": diagnosis_rule_config_version,
        "ruleset_version": ruleset_version,
        "diagnosed_at": diagnosed_at.isoformat(),
        "data_through_date": data_through_date.isoformat(),
        # --- assembled evidence (trimmed per §10; content once) ---
        "timezone": site.timezone,
        "channel": channel,
        "window_days": window_days,
        "baseline_window_days": baseline_window_days,
        "availability": availability,
        "limitations": limitations,
        "lpv": lpv_block,
        "gsc": {
            **primary_gsc,
            "baseline": baseline_gsc,
        },
        "ga4": {"conversions": ga4_conversions},
        "crawl": crawl_block,
        "relations": relations_block,
        "brand": brand_block,
        "money_pages": money_pages,
        "backlinks": backlinks_block,
        "coverage": {
            "gsc_page": gsc_page_cov,
            "gsc_query": gsc_query_cov,
            "gsc_query_page": gsc_qp_cov,
            "ga4_landing_event": ga4_cov,
            "baseline": {
                "gsc_page": base_page_cov,
                "gsc_query": base_query_cov,
                "gsc_query_page": base_qp_cov,
            },
        },
    }

    size = snapshot_json_size(snapshot_out)
    if size > SNAPSHOT_MAX_BYTES:
        raise EvidenceBuildError(
            "snapshot_too_large",
            f"evidence snapshot is {size} bytes (cap {SNAPSHOT_MAX_BYTES})",
        )
    return snapshot_out


__all__ = [
    "SNAPSHOT_MAX_BYTES",
    "PRIMARY_WINDOW_DAYS",
    "BASELINE_WINDOW_DAYS",
    "DEFAULT_CHANNEL",
    "INBOUND_RELATION_TYPES",
    "EvidenceBuildError",
    "baseline_window_dates",
    "build_evidence_snapshot",
    "fingerprint_payload",
    "inbound_counts_from_graph",
    "snapshot_json_size",
    "window_dates",
]
