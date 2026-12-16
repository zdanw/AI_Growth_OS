"""Backlink CSV import + publish transaction (Phase3 M1)."""

from __future__ import annotations

import csv
import hashlib
import io
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.backlinks import (
    BacklinkCoverage,
    BacklinkEdge,
    BacklinkImportJob,
    BacklinkImportScope,
    BacklinkPageObservation,
    BacklinkCompetitorSet,
)
from app.services.domain_norm import (
    DOMAIN_NORM_VERSION,
    GSC_AGGREGATE_SENTINEL,
    PSL_VERSION,
    DomainNormError,
    normalize_domain,
)
from app.services.scope_hash import SCOPE_HASH_ALGORITHM, extraction_scope_hash
from app.services.url_identity import IdentityResolver

MAX_CSV_BYTES = 20 * 1024 * 1024
TAU_SNAP_DAYS = 30
TAU_EDGE_DAYS = 90
R4_EXPORT_KINDS = frozenset({"gsc_linking_sites", "competitor_csv", "manual_csv"})


class BacklinkImportError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def file_fingerprint(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _comp_key(raw: str | None) -> str:
    return (raw or "").strip()


def _row_hash(*parts: str) -> str:
    payload = "\0".join(parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _parse_csv(content: bytes) -> list[dict[str, str]]:
    if len(content) > MAX_CSV_BYTES:
        raise BacklinkImportError("validation_error", "CSV exceeds 20MB")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BacklinkImportError("validation_error", "CSV must be UTF-8") from exc
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise BacklinkImportError("validation_error", "CSV missing header")
    rows: list[dict[str, str]] = []
    for raw in reader:
        rows.append({(k or "").strip(): (v or "").strip() for k, v in raw.items() if k})
    return rows


def _col(row: dict[str, str], *names: str) -> str:
    lower = {k.lower(): v for k, v in row.items()}
    for n in names:
        if n.lower() in lower and lower[n.lower()]:
            return lower[n.lower()]
    return ""


def compute_freshness(
    *,
    import_mode: str,
    source_snapshot_date: date | None,
    last_seen_at_source: datetime | None,
    site_today: date,
) -> str:
    """D31/D36 freshness assignment."""
    if import_mode == "full_snapshot":
        if source_snapshot_date is None:
            return "unknown"
        delta = (site_today - source_snapshot_date).days
        if delta < 0 or delta > 40000:
            return "unknown"
        return "fresh" if delta <= TAU_SNAP_DAYS else "stale"

    # incremental: prefer last_seen_at_source, else job snapshot
    anchor: date | None = None
    if last_seen_at_source is not None:
        anchor = last_seen_at_source.date()
    elif source_snapshot_date is not None:
        anchor = source_snapshot_date
    if anchor is None:
        return "unknown"
    delta = (site_today - anchor).days
    if delta < -1:
        return "unknown"
    return "fresh" if delta <= TAU_EDGE_DAYS else "stale"


def find_idempotent_job(
    db: Session,
    *,
    site_id: uuid.UUID,
    source_provider: str,
    extraction_scope_hash: str,
    competitor_key: str,
    fingerprint: str,
) -> BacklinkImportJob | None:
    return db.scalar(
        select(BacklinkImportJob).where(
            BacklinkImportJob.site_id == site_id,
            BacklinkImportJob.source_provider == source_provider,
            BacklinkImportJob.extraction_scope_hash == extraction_scope_hash,
            BacklinkImportJob.competitor_key == competitor_key,
            BacklinkImportJob.file_fingerprint == fingerprint,
            BacklinkImportJob.status == "published",
            BacklinkImportJob.force_reimport.is_(False),
        )
    )


def import_and_publish(
    db: Session,
    *,
    site_id: uuid.UUID,
    content: bytes,
    source_provider: str,
    export_kind: str,
    import_mode: str,
    extraction_scope: dict[str, Any],
    competitor_key: str | None = None,
    force_reimport: bool = False,
    source_snapshot_date: date | None = None,
    is_sampled: bool = True,
    site_today: date | None = None,
) -> tuple[BacklinkImportJob, bool]:
    """Parse CSV and publish in one transaction. Returns (job, deduped)."""
    if "export_kind" not in extraction_scope:
        extraction_scope = {**extraction_scope, "export_kind": export_kind}
    elif extraction_scope.get("export_kind") != export_kind:
        raise BacklinkImportError(
            "validation_error", "extraction_scope.export_kind mismatch"
        )

    scope_hash = extraction_scope_hash(extraction_scope)
    ck = _comp_key(competitor_key)
    if source_provider == "competitor_csv" and not ck:
        raise BacklinkImportError("validation_error", "competitor_key required")

    fp = file_fingerprint(content)
    if not force_reimport:
        existing = find_idempotent_job(
            db,
            site_id=site_id,
            source_provider=source_provider,
            extraction_scope_hash=scope_hash,
            competitor_key=ck,
            fingerprint=fp,
        )
        if existing is not None:
            return existing, True

    rows = _parse_csv(content)
    if export_kind == "gsc_linking_sites":
        parsed = _parse_linking_sites(rows)
    elif export_kind == "gsc_top_linked_pages":
        parsed = _parse_top_linked(rows)
    elif export_kind in {"competitor_csv", "manual_csv"}:
        parsed = _parse_competitor_or_manual(rows)
    else:
        raise BacklinkImportError("validation_error", f"unknown export_kind {export_kind}")

    today = site_today or datetime.now(timezone.utc).date()
    job = BacklinkImportJob(
        site_id=site_id,
        source_provider=source_provider,
        export_kind=export_kind,
        import_mode=import_mode,
        extraction_scope=extraction_scope,
        extraction_scope_hash=scope_hash,
        scope_hash_algorithm=SCOPE_HASH_ALGORITHM,
        competitor_key=ck,
        is_sampled=is_sampled,
        source_snapshot_date=source_snapshot_date,
        file_fingerprint=fp,
        force_reimport=force_reimport,
        status="running",
    )
    db.add(job)
    db.flush()

    # Scope lock + generation
    scope = db.scalar(
        select(BacklinkImportScope)
        .where(
            BacklinkImportScope.site_id == site_id,
            BacklinkImportScope.source_provider == source_provider,
            BacklinkImportScope.extraction_scope_hash == scope_hash,
            BacklinkImportScope.competitor_key == ck,
        )
        .with_for_update()
    )
    if scope is None:
        scope = BacklinkImportScope(
            site_id=site_id,
            source_provider=source_provider,
            extraction_scope_hash=scope_hash,
            competitor_key=ck,
            next_generation=1,
        )
        db.add(scope)
        db.flush()
        scope = db.scalar(
            select(BacklinkImportScope)
            .where(BacklinkImportScope.id == scope.id)
            .with_for_update()
        )
        assert scope is not None

    gen = int(scope.next_generation)
    scope.next_generation = gen + 1
    scope.updated_at = datetime.now(timezone.utc)

    resolver = IdentityResolver(db, site_id=site_id)
    now = datetime.now(timezone.utc)
    edge_rows: list[BacklinkEdge] = []
    domains_by_page: dict[uuid.UUID, set[str]] = defaultdict(set)

    for item in parsed:
        raw_domain = item["from_domain_raw"]
        to_url = item["to_url"]
        try:
            from_domain = normalize_domain(raw_domain)
        except DomainNormError as exc:
            raise BacklinkImportError(
                "validation_error", f"invalid from_domain: {raw_domain}"
            ) from exc

        if export_kind == "gsc_top_linked_pages":
            from_domain = GSC_AGGREGATE_SENTINEL

        if (
            export_kind in R4_EXPORT_KINDS
            and from_domain == GSC_AGGREGATE_SENTINEL
            and export_kind != "gsc_top_linked_pages"
        ):
            raise BacklinkImportError(
                "validation_error", "sentinel domain not allowed for R4 export"
            )

        identity_id = None
        identity_ver = resolver.identity_rules_version
        try:
            identity_id = resolver.resolve(to_url)
        except Exception:
            identity_id = None

        freshness = compute_freshness(
            import_mode=import_mode,
            source_snapshot_date=source_snapshot_date,
            last_seen_at_source=item.get("last_seen_at_source"),
            site_today=today,
        )
        rh = _row_hash(
            from_domain,
            to_url,
            export_kind,
            str(item.get("from_url") or ""),
        )
        edge = BacklinkEdge(
            site_id=site_id,
            import_job_id=job.id,
            source_provider=source_provider,
            extraction_scope_hash=scope_hash,
            competitor_key=ck,
            generation=gen,
            export_kind=export_kind,
            from_domain_raw=raw_domain,
            from_domain=from_domain,
            domain_norm_version=DOMAIN_NORM_VERSION,
            psl_version=PSL_VERSION,
            to_url=to_url,
            to_url_identity_id=identity_id,
            identity_rules_version=identity_ver if identity_id else None,
            freshness_status=freshness,
            last_seen_at_source=item.get("last_seen_at_source"),
            last_observed_at=now,
            raw_row_hash=rh,
        )
        db.add(edge)
        edge_rows.append(edge)
        if (
            identity_id is not None
            and from_domain != GSC_AGGREGATE_SENTINEL
            and export_kind in R4_EXPORT_KINDS
            and freshness == "fresh"
        ):
            domains_by_page[identity_id].add(from_domain)

    obs_count = 0
    # Observations for pages with edges
    for uid, domains in domains_by_page.items():
        db.add(
            BacklinkPageObservation(
                site_id=site_id,
                import_job_id=job.id,
                source_provider=source_provider,
                extraction_scope_hash=scope_hash,
                competitor_key=ck,
                generation=gen,
                url_identity_id=uid,
                page_observation_status="observed_with_links",
                has_linking_sites_sample=True,
                referring_domain_count=len(domains),
            )
        )
        obs_count += 1

    # not_in_sample for target_pages in scope without edges (best-effort resolve)
    for page in extraction_scope.get("target_pages") or []:
        if not isinstance(page, str):
            continue
        try:
            ident_id = resolver.resolve(page)
        except Exception:
            continue
        if ident_id is None or ident_id in domains_by_page:
            continue
        db.add(
            BacklinkPageObservation(
                site_id=site_id,
                import_job_id=job.id,
                source_provider=source_provider,
                extraction_scope_hash=scope_hash,
                competitor_key=ck,
                generation=gen,
                url_identity_id=ident_id,
                page_observation_status="not_in_sample",
                has_linking_sites_sample=False,
                referring_domain_count=None,
            )
        )
        obs_count += 1

    # Flip coverage current
    old_cov = db.scalars(
        select(BacklinkCoverage).where(
            BacklinkCoverage.site_id == site_id,
            BacklinkCoverage.source_provider == source_provider,
            BacklinkCoverage.extraction_scope_hash == scope_hash,
            BacklinkCoverage.competitor_key == ck,
            BacklinkCoverage.is_current.is_(True),
        )
    ).all()
    for c in old_cov:
        c.is_current = False

    cov = BacklinkCoverage(
        site_id=site_id,
        import_job_id=job.id,
        source_provider=source_provider,
        extraction_scope_hash=scope_hash,
        competitor_key=ck,
        generation=gen,
        export_kind=export_kind,
        is_current=True,
        is_sampled=is_sampled,
        source_snapshot_date=source_snapshot_date,
        edge_count=len(edge_rows),
        page_observation_count=obs_count,
        published_at=now,
    )
    db.add(cov)

    if source_provider == "competitor_csv":
        fresh_domains = {
            e.from_domain
            for e in edge_rows
            if e.freshness_status == "fresh" and e.from_domain != GSC_AGGREGATE_SENTINEL
        }
        for old in db.scalars(
            select(BacklinkCompetitorSet).where(
                BacklinkCompetitorSet.site_id == site_id,
                BacklinkCompetitorSet.competitor_key == ck,
                BacklinkCompetitorSet.extraction_scope_hash == scope_hash,
                BacklinkCompetitorSet.is_current.is_(True),
            )
        ).all():
            old.is_current = False
        db.add(
            BacklinkCompetitorSet(
                site_id=site_id,
                competitor_key=ck,
                source_provider=source_provider,
                extraction_scope_hash=scope_hash,
                import_job_id=job.id,
                generation=gen,
                domain_count=len(fresh_domains),
                is_current=True,
            )
        )

    job.status = "published"
    job.generation = gen
    job.row_count = len(edge_rows)
    job.published_at = now
    scope.current_generation = gen
    db.flush()
    return job, False


def _parse_optional_datetime(raw: str) -> datetime | None:
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        try:
            return datetime.strptime(raw.strip()[:10], "%Y-%m-%d").replace(
                tzinfo=timezone.utc
            )
        except ValueError as exc:
            raise BacklinkImportError(
                "validation_error", f"invalid last_seen_at_source: {raw}"
            ) from exc


def _parse_linking_sites(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        to_url = _col(row, "to_url", "网页", "page", "target")
        from_domain = _col(row, "from_domain", "网站", "site", "source", "linking site")
        if not to_url or not from_domain:
            raise BacklinkImportError(
                "validation_error", "gsc_linking_sites requires to_url and from_domain"
            )
        out.append(
            {
                "to_url": to_url,
                "from_domain_raw": from_domain,
                "from_url": _col(row, "from_url"),
                "last_seen_at_source": _parse_optional_datetime(
                    _col(row, "last_seen_at_source", "last_seen")
                ),
            }
        )
    return out


def _parse_top_linked(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        to_url = _col(row, "to_url", "网页", "page", "url")
        if not to_url:
            raise BacklinkImportError(
                "validation_error", "gsc_top_linked_pages requires to_url"
            )
        out.append(
            {
                "to_url": to_url,
                "from_domain_raw": GSC_AGGREGATE_SENTINEL,
                "external_link_count": _col(row, "external_link_count", "外部链接数"),
            }
        )
    return out


def _parse_competitor_or_manual(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        to_url = _col(row, "to_url")
        from_domain = _col(row, "from_domain")
        if not to_url or not from_domain:
            raise BacklinkImportError(
                "validation_error", "competitor/manual CSV requires from_domain,to_url"
            )
        out.append(
            {
                "to_url": to_url,
                "from_domain_raw": from_domain,
                "from_url": _col(row, "from_url"),
                "last_seen_at_source": _parse_optional_datetime(
                    _col(row, "last_seen_at_source", "last_seen")
                ),
            }
        )
    return out


def load_backlink_snapshot_block(db: Session, *, site_id: uuid.UUID) -> dict[str, Any]:
    """Current published heads for evidence snapshot."""
    coverages = db.scalars(
        select(BacklinkCoverage).where(
            BacklinkCoverage.site_id == site_id,
            BacklinkCoverage.is_current.is_(True),
        )
    ).all()
    heads: list[dict[str, Any]] = []
    for cov in coverages:
        obs = db.scalars(
            select(BacklinkPageObservation).where(
                BacklinkPageObservation.site_id == site_id,
                BacklinkPageObservation.source_provider == cov.source_provider,
                BacklinkPageObservation.extraction_scope_hash
                == cov.extraction_scope_hash,
                BacklinkPageObservation.competitor_key == cov.competitor_key,
                BacklinkPageObservation.generation == cov.generation,
            )
        ).all()
        edges = db.scalars(
            select(BacklinkEdge).where(
                BacklinkEdge.site_id == site_id,
                BacklinkEdge.source_provider == cov.source_provider,
                BacklinkEdge.extraction_scope_hash == cov.extraction_scope_hash,
                BacklinkEdge.competitor_key == cov.competitor_key,
                BacklinkEdge.generation == cov.generation,
            )
        ).all()
        heads.append(
            {
                "source_provider": cov.source_provider,
                "extraction_scope_hash": cov.extraction_scope_hash,
                "competitor_key": cov.competitor_key,
                "generation": cov.generation,
                "export_kind": cov.export_kind,
                "is_sampled": cov.is_sampled,
                "source_snapshot_date": (
                    cov.source_snapshot_date.isoformat()
                    if cov.source_snapshot_date
                    else None
                ),
                "observations": [
                    {
                        "url_identity_id": str(o.url_identity_id),
                        "page_observation_status": o.page_observation_status,
                        "has_linking_sites_sample": o.has_linking_sites_sample,
                        "referring_domain_count": o.referring_domain_count,
                    }
                    for o in obs
                ],
                "edges": [
                    {
                        "from_domain": e.from_domain,
                        "to_url": e.to_url,
                        "to_url_identity_id": (
                            str(e.to_url_identity_id) if e.to_url_identity_id else None
                        ),
                        "export_kind": e.export_kind,
                        "freshness_status": e.freshness_status,
                    }
                    for e in edges
                ],
            }
        )
    return {"current_heads": heads}
