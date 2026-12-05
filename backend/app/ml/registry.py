"""Model versioning: persist bundles, controlled promotion (validation-gated), rollback, live-quality tracking."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import joblib
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import ModelVersion
from app.reliability import as_utc

_cache: dict[str, Any] = {}
_lock = threading.Lock()

PROMOTION_RULES: dict[str, Any] = {
    "min_shared_holdout": 300,
    "min_brier_improvement": 0.0005,
    "max_ece": 0.05,
    "description": (
        "A candidate is promoted only if, on data neither model was trained on, it beats the active model's "
        "Brier score by at least 0.0005 with >= 300 shared out-of-sample observations and has ECE <= 0.05. "
        "Promotion of an existing family always requires an explicit approval call; only the very first "
        "version of a family is activated automatically so the system has a model at all."
    ),
}


def model_dir() -> Path:
    d = Path(get_settings().model_dir)
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_bundle(version: str, bundle: dict[str, Any]) -> str:
    path = model_dir() / f"{version}.joblib"
    joblib.dump(bundle, path, compress=3)
    return str(path)


def load_bundle(version: str) -> dict[str, Any]:
    with _lock:
        if version not in _cache:
            with session_scope() as s:
                mv = s.scalar(select(ModelVersion).where(ModelVersion.version == version))
                if mv is None:
                    raise KeyError(version)
                path = mv.path
            _cache[version] = joblib.load(path)  # noqa: S301 - only loads bundles this app wrote itself
        return dict(_cache[version])


def version_dict(mv: ModelVersion) -> dict[str, Any]:
    return {
        "family": mv.family, "version": mv.version, "status": mv.status,
        "created_at": as_utc(mv.created_at).isoformat() if mv.created_at else None,  # type: ignore[union-attr]
        "n_samples": mv.n_samples,
        "data_start": as_utc(mv.data_start).isoformat(),  # type: ignore[union-attr]
        "data_end": as_utc(mv.data_end).isoformat(),  # type: ignore[union-attr]
        "metrics": mv.metrics, "weights": mv.weights, "features": mv.features, "notes": mv.notes,
    }


def active(family: str) -> dict[str, Any] | None:
    with session_scope() as s:
        mv = s.scalar(select(ModelVersion).where(ModelVersion.family == family, ModelVersion.status == "active"))
        return version_dict(mv) if mv else None


def list_versions(family: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(ModelVersion).order_by(ModelVersion.created_at.desc())
        if family:
            q = q.where(ModelVersion.family == family)
        return [version_dict(m) for m in s.scalars(q).all()]


def register(family: str, version: str, path: str, n: int, start: datetime, end: datetime,
             metrics: dict[str, Any], weights: dict[str, Any], features: list[str], notes: str = "") -> dict[str, Any]:
    with session_scope() as s:
        has_active = s.scalar(select(ModelVersion).where(ModelVersion.family == family, ModelVersion.status == "active"))
        mv = ModelVersion(family=family, version=version, path=path, n_samples=n, data_start=start, data_end=end,
                          metrics=metrics, weights=weights, features=features, notes=notes,
                          status="candidate" if has_active else "active")
        s.add(mv)
        s.flush()
        return version_dict(mv)


def set_active(family: str, version: str, reason: str) -> dict[str, Any]:
    """Activate `version` (promotion or rollback). Previous active becomes 'retired' and stays available."""
    with session_scope() as s:
        target = s.scalar(select(ModelVersion).where(ModelVersion.version == version, ModelVersion.family == family))
        if target is None:
            raise KeyError(version)
        for mv in s.scalars(select(ModelVersion).where(ModelVersion.family == family, ModelVersion.status == "active")):
            mv.status = "retired"
        target.status = "active"
        target.notes = (target.notes + f"\nactivated: {reason}").strip()
        s.flush()
        return version_dict(target)


def reject(version: str, reason: str) -> None:
    with session_scope() as s:
        mv = s.scalar(select(ModelVersion).where(ModelVersion.version == version))
        if mv and mv.status == "candidate":
            mv.status = "rejected"
            mv.notes = (mv.notes + f"\nrejected: {reason}").strip()
