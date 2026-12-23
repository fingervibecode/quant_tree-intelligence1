"""Append-only storage for research results (IntelSnapshot). Old rows are kept so earlier analyses stay accessible."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.db import session_scope
from app.models import IntelSnapshot
from app.reliability import as_utc, utcnow
from app.services.strategies import jsonable


def save(kind: str, payload: dict[str, Any], key: str = "", version: str = "1.0") -> int:
    with session_scope() as s:
        row = IntelSnapshot(kind=kind, key=key, payload=jsonable(payload), engine_version=version)
        s.add(row)
        s.flush()
        return int(row.id)


def latest(kind: str, key: str = "", max_age_s: float | None = None) -> dict[str, Any] | None:
    with session_scope() as s:
        row = s.scalars(select(IntelSnapshot).where(IntelSnapshot.kind == kind, IntelSnapshot.key == key)
                        .order_by(IntelSnapshot.created_at.desc()).limit(1)).first()
        if row is None:
            return None
        created = as_utc(row.created_at)
        if max_age_s is not None and created is not None and utcnow() - created > timedelta(seconds=max_age_s):
            return None
        return {**row.payload, "_snapshot": {"id": row.id, "created_at": created.isoformat() if created else None,
                                             "engine_version": row.engine_version}}


def history(kind: str, key: str = "", limit: int = 30) -> list[dict[str, Any]]:
    with session_scope() as s:
        rows = s.scalars(select(IntelSnapshot).where(IntelSnapshot.kind == kind, IntelSnapshot.key == key)
                         .order_by(IntelSnapshot.created_at.desc()).limit(limit)).all()
        return [{"id": r.id, "created_at": (as_utc(r.created_at) or r.created_at).isoformat(),
                 "engine_version": r.engine_version, "payload": r.payload} for r in rows]


def latest_per_key(kind: str, limit: int = 2000) -> list[dict[str, Any]]:
    """Newest payload for every key of a kind (newest first). Older rows stay stored."""
    with session_scope() as s:
        rows = s.scalars(select(IntelSnapshot).where(IntelSnapshot.kind == kind)
                         .order_by(IntelSnapshot.created_at.desc()).limit(limit)).all()
        seen: set[str] = set()
        out = []
        for r in rows:
            if r.key in seen:
                continue
            seen.add(r.key)
            out.append(dict(r.payload))
        return out
