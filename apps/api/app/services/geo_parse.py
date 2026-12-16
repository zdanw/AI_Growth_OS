"""GEO parse job: metrics snapshot + geo_findings (Phase3 M2)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.geo import (
    GeoCollectionSlot,
    GeoFinding,
    GeoMetricSnapshot,
    GeoParseJob,
    GeoRawAnswer,
    GeoRun,
)
from app.services.geo_common import (
    GEO_PARSER_VERSION,
    GEO_RULESET_VERSION,
    MIN_CITE,
    MIN_N,
    TAU_ANSWER,
    TAU_CITE,
    TAU_PARSE,
    TAU_PLAT,
    GeoError,
)
from app.services.geo_runs import brand_name, get_run


def _identity_hash(*, site_id: uuid.UUID, rule_id: str, run_id: uuid.UUID) -> str:
    payload = f"{site_id}:{rule_id}:{run_id}:geo"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _mentions(text: str, brand: str | None) -> bool:
    if not brand:
        return False
    return brand.casefold() in (text or "").casefold()


def compute_metrics(
    db: Session,
    *,
    site_id: uuid.UUID,
    run: GeoRun,
) -> dict[str, Any]:
    slots = list(
        db.scalars(
            select(GeoCollectionSlot).where(
                GeoCollectionSlot.site_id == site_id,
                GeoCollectionSlot.run_id == run.id,
            )
        ).all()
    )
    answers = {
        a.slot_id: a
        for a in db.scalars(
            select(GeoRawAnswer).where(GeoRawAnswer.site_id == site_id)
        ).all()
        if a.slot_id in {s.id for s in slots}
    }
    brand = brand_name(db, site_id=site_id)
    e = run.expected_slots or len(slots)
    # Answer coverage: captured / E (pending excluded from numerator; still in E)
    captured = [s for s in slots if s.slot_status == "captured"]
    terminal = [s for s in slots if s.slot_status != "pending"]
    a_count = len(captured)
    answer_cov = (a_count / e) if e else 0.0

    parsed_ok = 0
    for s in captured:
        ans = answers.get(s.id)
        if ans is not None and ans.parse_status in {"ok", "pending"}:
            # mark pending as ok during this parse pass
            parsed_ok += 1
    parse_cov = (parsed_ok / a_count) if a_count else 0.0

    # Per-platform coverages
    platforms = list(run.platforms or [])
    plat_ok = True
    plat_coverages: dict[str, dict[str, float]] = {}
    for plat in platforms:
        p_slots = [s for s in slots if s.platform == plat]
        p_e = len(p_slots) or 1
        p_cap = [s for s in p_slots if s.slot_status == "captured"]
        p_ans = len(p_cap) / p_e
        p_parse = 1.0 if p_cap else 0.0
        plat_coverages[plat] = {"answer": p_ans, "parse": p_parse}
        if p_ans < TAU_PLAT or p_parse < TAU_PLAT:
            plat_ok = False

    # Mention / citation counts over captured answers
    m = 0
    c = 0
    nc = 0
    cm = 0
    mc = 0
    k = 0  # competitor placeholder: unanswered without brand config → 0
    for s in captured:
        ans = answers.get(s.id)
        if ans is None:
            continue
        mentioned = _mentions(ans.answer_text, brand)
        if mentioned:
            m += 1
        if ans.citation_status == "confirmed_site":
            c += 1
            nc += 1
            if mentioned:
                cm += 1
                mc += 1
        elif ans.citation_status == "confirmed_none":
            nc += 1
            if mentioned:
                mc += 1
        # unresolved does not enter Nc

    n = e if run.completion_status == "complete" else e
    # For partial, N still expected_slots per contract (denominator E)
    mention_rate = (m / n) if n else 0.0
    cite_cov = (nc / n) if n else 0.0
    visibility = (c / nc) if nc else 0.0
    conversion = (cm / mc) if mc else 0.0
    comp_rate = (k / n) if n else 0.0

    complete = run.completion_status == "complete"
    base_official = (
        complete
        and answer_cov >= TAU_ANSWER
        and parse_cov >= TAU_PARSE
        and plat_ok
        and n >= MIN_N
    )
    cite_official = base_official and cite_cov >= TAU_CITE and nc >= MIN_CITE
    conv_official = base_official and cite_cov >= TAU_CITE and mc >= MIN_CITE

    def grade(ok: bool) -> str:
        if not complete:
            return "observational"
        return "official" if ok else "observational"

    coverages = {
        "answer_coverage": answer_cov,
        "parse_coverage": parse_cov,
        "citation_evidence_coverage": cite_cov,
        "per_platform": plat_coverages,
        "terminal_slots": len(terminal),
        "pending_slots": sum(1 for s in slots if s.slot_status == "pending"),
    }

    return {
        "mention_rate": {
            "value": mention_rate,
            "grade": grade(base_official),
            "N": n,
            "M": m,
            "coverages": coverages,
        },
        "citation_evidence_coverage": {
            "value": cite_cov,
            "grade": grade(base_official and cite_cov >= TAU_CITE),
            "N": n,
            "Nc": nc,
            "coverages": coverages,
        },
        "citation_visibility": {
            "value": visibility,
            "grade": grade(cite_official),
            "C": c,
            "Nc": nc,
            "coverages": coverages,
        },
        "citation_conversion": {
            "value": conversion,
            "grade": grade(conv_official),
            "Cm": cm,
            "Mc": mc,
            "M": m,
            "coverages": coverages,
        },
        "competitor_mention_rate": {
            "value": comp_rate,
            "grade": grade(base_official),
            "K": k,
            "N": n,
            "coverages": coverages,
        },
    }


def _emit_findings(
    db: Session,
    *,
    site_id: uuid.UUID,
    run: GeoRun,
    metrics: dict[str, Any],
) -> list[GeoFinding]:
    out: list[GeoFinding] = []

    def add(
        *,
        rule_id: str,
        title: str,
        detail: str,
        severity: str,
        status: str,
        blocked_reason: str | None,
        grade: str,
        evidence: dict[str, Any],
    ) -> None:
        out.append(
            GeoFinding(
                site_id=site_id,
                run_id=run.id,
                finding_identity_hash=_identity_hash(
                    site_id=site_id, rule_id=rule_id, run_id=run.id
                ),
                rule_id=rule_id,
                severity=severity,
                title=title,
                detail=detail,
                evidence=evidence,
                status=status,
                blocked_reason=blocked_reason,
                metric_grade_at_open=grade if grade in {"official", "observational"} else "observational",
                ruleset_version=GEO_RULESET_VERSION,
            )
        )

    # GEO-MENTION-001
    mr = metrics["mention_rate"]
    if mr["grade"] != "official":
        add(
            rule_id="GEO-MENTION-001",
            title="GEO 提及率：非 official",
            detail="Mention Rate 未达 official 门槛，不输出低提及结论。",
            severity="low",
            status="blocked",
            blocked_reason="geo_metric_not_official",
            grade=mr["grade"],
            evidence={
                "geo_run_id": str(run.id),
                "mention_rate": mr["value"],
                "N": mr["N"],
                "M": mr["M"],
                "metric_grade": mr["grade"],
                "coverages": mr.get("coverages"),
            },
        )
    elif mr["N"] < MIN_N:
        add(
            rule_id="GEO-MENTION-001",
            title="GEO 提及率：样本不足",
            detail=f"N={mr['N']} < min_n={MIN_N}",
            severity="low",
            status="insufficient_data",
            blocked_reason=None,
            grade=mr["grade"],
            evidence={"geo_run_id": str(run.id), "N": mr["N"]},
        )
    elif mr["value"] < 0.3:
        sev = "high" if mr["value"] < 0.15 else "medium"
        add(
            rule_id="GEO-MENTION-001",
            title="风险信号：AI 品牌提及率偏低",
            detail=(
                f"Run {run.id} 品牌提及率 {mr['value']:.3f}（N={mr['N']}）。"
                "请对照问题库补充可被引用的官方说明。"
            ),
            severity=sev,
            status="open",
            blocked_reason=None,
            grade=mr["grade"],
            evidence={
                "geo_run_id": str(run.id),
                "mention_rate": mr["value"],
                "N": mr["N"],
                "M": mr["M"],
                "metric_grade": mr["grade"],
                "coverages": mr.get("coverages"),
            },
        )

    # GEO-CITE-VIS-001
    vis = metrics["citation_visibility"]
    if vis["grade"] != "official":
        add(
            rule_id="GEO-CITE-VIS-001",
            title="GEO 引用可见度：非 official",
            detail="Citation Visibility 未达 official 门槛。",
            severity="low",
            status="blocked",
            blocked_reason="geo_metric_not_official",
            grade=vis["grade"],
            evidence={
                "geo_run_id": str(run.id),
                "C": vis["C"],
                "Nc": vis["Nc"],
                "visibility": vis["value"],
                "metric_grade": vis["grade"],
            },
        )
    elif vis["Nc"] < MIN_CITE:
        add(
            rule_id="GEO-CITE-VIS-001",
            title="GEO 引用可见度：样本不足",
            detail=f"Nc={vis['Nc']} < min_cite={MIN_CITE}",
            severity="low",
            status="insufficient_data",
            blocked_reason=None,
            grade=vis["grade"],
            evidence={"geo_run_id": str(run.id), "Nc": vis["Nc"]},
        )
    elif vis["value"] < 0.2:
        add(
            rule_id="GEO-CITE-VIS-001",
            title="风险信号：引用可见度偏低",
            detail=(
                f"本站可见引用率 {vis['value']:.3f}（C={vis['C']}, Nc={vis['Nc']}）。"
                "请增加可验证引用。"
            ),
            severity="medium",
            status="open",
            blocked_reason=None,
            grade=vis["grade"],
            evidence={
                "geo_run_id": str(run.id),
                "C": vis["C"],
                "Nc": vis["Nc"],
                "visibility": vis["value"],
                "evidence_coverage": metrics["citation_evidence_coverage"]["value"],
            },
        )

    # GEO-CITE-CONV-001
    conv = metrics["citation_conversion"]
    if conv["Mc"] == 0:
        add(
            rule_id="GEO-CITE-CONV-001",
            title="GEO 引用转化：样本不足",
            detail="Mc=0",
            severity="low",
            status="insufficient_data",
            blocked_reason=None,
            grade=conv["grade"],
            evidence={"geo_run_id": str(run.id), "Mc": 0},
        )
    elif conv["grade"] != "official":
        add(
            rule_id="GEO-CITE-CONV-001",
            title="GEO 引用转化：非 official",
            detail="Citation Conversion 未达 official 门槛。",
            severity="low",
            status="blocked",
            blocked_reason="geo_metric_not_official",
            grade=conv["grade"],
            evidence={
                "geo_run_id": str(run.id),
                "Cm": conv["Cm"],
                "Mc": conv["Mc"],
                "conversion": conv["value"],
            },
        )
    elif conv["Mc"] < MIN_CITE:
        add(
            rule_id="GEO-CITE-CONV-001",
            title="GEO 引用转化：样本不足",
            detail=f"Mc={conv['Mc']} < 5",
            severity="low",
            status="insufficient_data",
            blocked_reason=None,
            grade=conv["grade"],
            evidence={"geo_run_id": str(run.id), "Mc": conv["Mc"]},
        )
    elif conv["value"] < 0.4:
        add(
            rule_id="GEO-CITE-CONV-001",
            title="风险信号：引用转化率偏低",
            detail=(
                f"提及且引用已确认时的本站引用转化率 {conv['value']:.3f}"
                f"（Cm={conv['Cm']}, Mc={conv['Mc']}）。"
            ),
            severity="medium",
            status="open",
            blocked_reason=None,
            grade=conv["grade"],
            evidence={
                "geo_run_id": str(run.id),
                "Cm": conv["Cm"],
                "Mc": conv["Mc"],
                "conversion": conv["value"],
                "M": conv["M"],
            },
        )

    # GEO-COMP-MENTION-001
    comp = metrics["competitor_mention_rate"]
    if comp["grade"] != "official":
        add(
            rule_id="GEO-COMP-MENTION-001",
            title="GEO 竞品提及：非 official",
            detail="Competitor Mention Rate 未达 official 门槛。",
            severity="low",
            status="blocked",
            blocked_reason="geo_metric_not_official",
            grade=comp["grade"],
            evidence={
                "geo_run_id": str(run.id),
                "K": comp["K"],
                "N": comp["N"],
                "competitor_mention_rate": comp["value"],
            },
        )
    elif comp["N"] < MIN_N:
        add(
            rule_id="GEO-COMP-MENTION-001",
            title="GEO 竞品提及：样本不足",
            detail=f"N={comp['N']} < min_n={MIN_N}",
            severity="low",
            status="insufficient_data",
            blocked_reason=None,
            grade=comp["grade"],
            evidence={"geo_run_id": str(run.id), "N": comp["N"]},
        )
    elif comp["value"] > 0.5:
        add(
            rule_id="GEO-COMP-MENTION-001",
            title="风险信号：竞品提及率偏高",
            detail=(
                f"竞品提及率 {comp['value']:.3f}（K={comp['K']}, N={comp['N']}）；非 SOV。"
            ),
            severity="medium",
            status="open",
            blocked_reason=None,
            grade=comp["grade"],
            evidence={
                "geo_run_id": str(run.id),
                "K": comp["K"],
                "N": comp["N"],
                "competitor_mention_rate": comp["value"],
            },
        )

    return out


def run_parse_job(
    db: Session,
    *,
    site_id: uuid.UUID,
    parse_job_id: uuid.UUID,
    worker: str = "inline",
) -> GeoParseJob:
    job = db.scalar(
        select(GeoParseJob)
        .where(GeoParseJob.site_id == site_id, GeoParseJob.id == parse_job_id)
        .with_for_update()
    )
    if job is None:
        raise GeoError("not_found", "Parse job not found", 404)
    if job.status == "succeeded":
        return job
    if job.status == "failed":
        raise GeoError("validation_error", "Parse job already failed")

    now = datetime.now(timezone.utc)
    job.status = "running"
    job.attempt_count = int(job.attempt_count or 0) + 1
    job.lease_owner = worker
    job.lease_token = uuid.uuid4()
    job.lease_until = now
    db.flush()

    try:
        run = get_run(db, site_id=site_id, run_id=job.run_id)
        # Mark captured answers parse_status=ok
        slots = list(
            db.scalars(
                select(GeoCollectionSlot).where(
                    GeoCollectionSlot.site_id == site_id,
                    GeoCollectionSlot.run_id == run.id,
                    GeoCollectionSlot.slot_status == "captured",
                )
            ).all()
        )
        for s in slots:
            ans = db.scalar(select(GeoRawAnswer).where(GeoRawAnswer.slot_id == s.id))
            if ans is not None:
                ans.parse_status = "ok"
                ans.parser_version = GEO_PARSER_VERSION

        existing = db.scalar(
            select(GeoMetricSnapshot).where(
                GeoMetricSnapshot.site_id == site_id,
                GeoMetricSnapshot.run_id == run.id,
            )
        )
        if existing is not None:
            raise GeoError("write_once", "Metric snapshot already exists")

        metrics = compute_metrics(db, site_id=site_id, run=run)
        db.add(
            GeoMetricSnapshot(
                site_id=site_id,
                run_id=run.id,
                metrics=metrics,
                parser_version=GEO_PARSER_VERSION,
            )
        )
        for finding in _emit_findings(db, site_id=site_id, run=run, metrics=metrics):
            db.add(finding)

        job.status = "succeeded"
        job.completed_at = datetime.now(timezone.utc)
        job.last_error = None
        db.flush()
        return job
    except Exception as exc:
        if job.attempt_count < job.max_attempts:
            job.status = "queued"
            job.next_attempt_at = datetime.now(timezone.utc)
            job.last_error = str(exc)
        else:
            job.status = "failed"
            job.completed_at = datetime.now(timezone.utc)
            job.last_error = str(exc)
        db.flush()
        raise


def process_queued_parse_jobs(
    db: Session, *, site_id: uuid.UUID | None = None, limit: int = 10
) -> int:
    """Inline drain for tests / sync API helper."""
    q = select(GeoParseJob).where(GeoParseJob.status == "queued")
    if site_id is not None:
        q = q.where(GeoParseJob.site_id == site_id)
    jobs = list(db.scalars(q.order_by(GeoParseJob.created_at).limit(limit)).all())
    done = 0
    for job in jobs:
        run_parse_job(db, site_id=job.site_id, parse_job_id=job.id)
        done += 1
    return done


__all__ = [
    "compute_metrics",
    "process_queued_parse_jobs",
    "run_parse_job",
]
