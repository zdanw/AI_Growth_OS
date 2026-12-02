"""URL relations: conflict detection + immutable relation graph versions (Task 6)."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Site, UrlRelation, UrlRelationVersion

STATUS_ACTIVE = "active"
STATUS_CONFLICT = "conflict"

TRAVERSABLE_TYPES = frozenset({"canonical", "redirect"})


@dataclass(frozen=True)
class RelationEdge:
    from_id: uuid.UUID
    to_id: uuid.UUID
    relation_type: str
    edge_id: uuid.UUID | None = None


@dataclass(frozen=True)
class RelationConflict:
    code: str
    edge_ids: tuple[uuid.UUID, ...] = ()
    identity_ids: tuple[uuid.UUID, ...] = ()
    details: dict[str, Any] | None = None


def detect_conflicts(edges: list[RelationEdge]) -> list[RelationConflict]:
    """Pure conflict detection over an in-memory edge list.

    Rules (design §5.1): keep original edges; self-ref uninformative;
    do not blindly collapse chains; canonical≠redirect target or cycle
    → relation_conflict.
    """
    conflicts: list[RelationConflict] = []

    for e in edges:
        if e.from_id == e.to_id:
            conflicts.append(
                RelationConflict(
                    code="self_reference",
                    edge_ids=(e.edge_id,) if e.edge_id else (),
                    identity_ids=(e.from_id,),
                )
            )

    by_from: dict[uuid.UUID, list[RelationEdge]] = defaultdict(list)
    for e in edges:
        by_from[e.from_id].append(e)

    for from_id, group in by_from.items():
        canonical_targets = {e.to_id for e in group if e.relation_type == "canonical"}
        redirect_targets = {e.to_id for e in group if e.relation_type == "redirect"}
        if canonical_targets and redirect_targets and canonical_targets != redirect_targets:
            involved = tuple(
                e.edge_id
                for e in group
                if e.relation_type in TRAVERSABLE_TYPES and e.edge_id is not None
            )
            conflicts.append(
                RelationConflict(
                    code="canonical_redirect_mismatch",
                    edge_ids=involved,
                    identity_ids=(from_id,),
                    details={
                        "canonical_targets": [str(t) for t in sorted(canonical_targets, key=str)],
                        "redirect_targets": [str(t) for t in sorted(redirect_targets, key=str)],
                    },
                )
            )

    # Cycle detection on directed graph of traversable relation types
    adj: dict[uuid.UUID, list[tuple[uuid.UUID, uuid.UUID | None]]] = defaultdict(list)
    nodes: set[uuid.UUID] = set()
    for e in edges:
        if e.relation_type not in TRAVERSABLE_TYPES:
            continue
        if e.from_id == e.to_id:
            continue
        adj[e.from_id].append((e.to_id, e.edge_id))
        nodes.add(e.from_id)
        nodes.add(e.to_id)

    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[uuid.UUID, int] = {n: WHITE for n in nodes}
    parent_edge: dict[uuid.UUID, uuid.UUID | None] = {}
    cycle_found_edges: set[uuid.UUID] = set()
    cycle_found_nodes: set[uuid.UUID] = set()

    def dfs(u: uuid.UUID, stack: list[uuid.UUID]) -> None:
        color[u] = GRAY
        stack.append(u)
        for v, eid in adj.get(u, []):
            if color.get(v, WHITE) == WHITE:
                parent_edge[v] = eid
                dfs(v, stack)
            elif color.get(v) == GRAY:
                # back-edge → cycle
                cycle_found_nodes.add(v)
                cycle_found_nodes.add(u)
                if eid is not None:
                    cycle_found_edges.add(eid)
                # collect edges along stack from v to u
                if v in stack:
                    idx = stack.index(v)
                    for node in stack[idx:]:
                        cycle_found_nodes.add(node)
                        pe = parent_edge.get(node)
                        if pe is not None:
                            cycle_found_edges.add(pe)
        stack.pop()
        color[u] = BLACK

    for n in list(nodes):
        if color[n] == WHITE:
            dfs(n, [])

    if cycle_found_nodes:
        conflicts.append(
            RelationConflict(
                code="cycle",
                edge_ids=tuple(cycle_found_edges),
                identity_ids=tuple(cycle_found_nodes),
            )
        )

    return conflicts


def graph_hash(graph_json: dict[str, Any]) -> str:
    payload = json.dumps(graph_json, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _snapshot_current_graph(db: Session, site_id: uuid.UUID) -> dict[str, Any]:
    rows = db.scalars(
        select(UrlRelation)
        .where(UrlRelation.site_id == site_id)
        .order_by(UrlRelation.from_identity_id, UrlRelation.relation_type, UrlRelation.to_identity_id)
    ).all()
    return {
        "edges": [
            {
                "id": str(r.id),
                "from_identity_id": str(r.from_identity_id),
                "to_identity_id": str(r.to_identity_id),
                "relation_type": r.relation_type,
                "status": r.status,
            }
            for r in rows
        ]
    }


def upsert_relation(
    db: Session,
    *,
    site_id: uuid.UUID,
    from_identity_id: uuid.UUID,
    to_identity_id: uuid.UUID,
    relation_type: str,
    status: str = STATUS_ACTIVE,
) -> UrlRelation:
    """Upsert a current-graph edge. Does not write url_relation_versions."""
    now = datetime.now(timezone.utc)
    new_id = uuid.uuid4()
    stmt = (
        insert(UrlRelation)
        .values(
            id=new_id,
            site_id=site_id,
            from_identity_id=from_identity_id,
            to_identity_id=to_identity_id,
            relation_type=relation_type,
            status=status,
            updated_at=now,
        )
        .on_conflict_do_update(
            constraint="uq_url_relations_edge",
            set_={"status": status, "updated_at": now},
        )
        .returning(UrlRelation.id)
    )
    row_id = db.execute(stmt).scalar_one()
    db.flush()
    row = db.get(UrlRelation, row_id)
    assert row is not None
    return row


def recompute_conflicts(db: Session, *, site_id: uuid.UUID) -> list[RelationConflict]:
    """Re-evaluate conflicts on the current url_relations graph and update statuses."""
    rows = db.scalars(select(UrlRelation).where(UrlRelation.site_id == site_id)).all()
    edges = [
        RelationEdge(
            from_id=r.from_identity_id,
            to_id=r.to_identity_id,
            relation_type=r.relation_type,
            edge_id=r.id,
        )
        for r in rows
    ]
    conflicts = detect_conflicts(edges)

    conflicted_ids: set[uuid.UUID] = set()
    for c in conflicts:
        conflicted_ids.update(eid for eid in c.edge_ids if eid is not None)

        if c.code == "canonical_redirect_mismatch":
            for r in rows:
                if r.from_identity_id in c.identity_ids and r.relation_type in TRAVERSABLE_TYPES:
                    conflicted_ids.add(r.id)
        elif c.code == "self_reference":
            for r in rows:
                if r.from_identity_id == r.to_identity_id and r.from_identity_id in c.identity_ids:
                    conflicted_ids.add(r.id)
        elif c.code == "cycle":
            for r in rows:
                if (
                    r.relation_type in TRAVERSABLE_TYPES
                    and r.from_identity_id in c.identity_ids
                    and r.to_identity_id in c.identity_ids
                ):
                    conflicted_ids.add(r.id)

    now = datetime.now(timezone.utc)
    for r in rows:
        new_status = STATUS_CONFLICT if r.id in conflicted_ids else STATUS_ACTIVE
        if r.status != new_status:
            r.status = new_status
            r.updated_at = now
    db.flush()
    return conflicts


def _lock_site(db: Session, site_id: uuid.UUID) -> None:
    row = db.scalar(select(Site).where(Site.id == site_id).with_for_update())
    if row is None:
        raise ValueError(f"Site {site_id} not found")


def commit_relation_version(db: Session, *, site_id: uuid.UUID) -> UrlRelationVersion:
    """Snapshot current url_relations into an immutable url_relation_versions row.

    Concurrent-safe via site row FOR UPDATE (serializes version allocation per site).
    """
    _lock_site(db, site_id)
    graph = _snapshot_current_graph(db, site_id)
    gh = graph_hash(graph)

    current_max = db.scalar(
        select(func.coalesce(func.max(UrlRelationVersion.version), 0)).where(
            UrlRelationVersion.site_id == site_id
        )
    )
    next_version = int(current_max or 0) + 1
    row = UrlRelationVersion(
        id=uuid.uuid4(),
        site_id=site_id,
        version=next_version,
        graph_json=graph,
        graph_hash=gh,
    )
    db.add(row)
    db.flush()
    return row


def ensure_relation_version(
    db: Session, *, site_id: uuid.UUID
) -> UrlRelationVersion:
    """Return the latest relation version, creating an empty v1 if none exists.

    Called from site/config initialization so the LPV read path never writes.
    """
    existing = db.scalar(
        select(UrlRelationVersion)
        .where(UrlRelationVersion.site_id == site_id)
        .order_by(UrlRelationVersion.version.desc())
        .limit(1)
    )
    if existing is not None:
        return existing
    return commit_relation_version(db, site_id=site_id)


def load_relation_version(
    db: Session, *, site_id: uuid.UUID, version: int
) -> dict[str, Any]:
    """Load a pinned historical graph; never falls back to the current graph."""
    row = db.scalar(
        select(UrlRelationVersion).where(
            UrlRelationVersion.site_id == site_id,
            UrlRelationVersion.version == version,
        )
    )
    if row is None:
        raise LookupError(
            f"Pinned url_relation_version unavailable: site={site_id} version={version}"
        )
    return dict(row.graph_json)
