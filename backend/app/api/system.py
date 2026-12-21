from __future__ import annotations

import os
import platform
import time
from datetime import timedelta
from typing import Any

import psutil
from fastapi import APIRouter, Body, HTTPException
from sqlalchemy import func, select

from app import scheduler
from app.api.common import clean
from app.config import get_settings
from app.db import ping, session_scope
from app.models import Candle, ErrorEvent, NewsItem, UserSetting
from app.reliability import as_utc, health, utcnow

router = APIRouter(tags=["system"])
START = time.time()
ALLOWED_SETTINGS = {"theme", "timezone", "panels", "default_asset", "refresh_seconds", "news_filters", "watch_crypto",
                    "layout"}


@router.get("/health")
def liveness() -> dict[str, Any]:
    """Cheap liveness/readiness probe for load balancers."""
    try:
        db_ok = ping()
    except Exception:  # noqa: BLE001
        db_ok = False
    return {"status": "ok" if db_ok else "degraded", "db": db_ok, "time": utcnow().isoformat()}


@router.get("/system")
def system_status() -> dict[str, Any]:
    try:
        db_ok = ping()
        health.success("database", kind="service")
    except Exception as e:  # noqa: BLE001
        db_ok = False
        health.failure("database", e, kind="service")
    proc = psutil.Process(os.getpid())
    with session_scope() as s:
        n_err_24h = s.scalar(select(func.count(ErrorEvent.id)).where(ErrorEvent.ts >= utcnow() - timedelta(hours=24)))
        n_news = s.scalar(select(func.count(NewsItem.id)))
        n_candles = s.scalar(select(func.count(Candle.id)))
        last_news = s.scalar(select(func.max(NewsItem.retrieved_at)))
    comps = health.snapshot()
    worst = "ok"
    for c in comps:
        if c["status"] == "down" and c["kind"] in ("feed", "service"):
            worst = "down"
        elif c["status"] in ("down", "degraded") and worst == "ok":
            worst = "degraded"
    cfg = get_settings()
    return clean({
        "status": worst if db_ok else "down", "time": utcnow().isoformat(), "uptime_s": time.time() - START,
        "environment": cfg.env, "database": {"ok": db_ok, "dialect": "sqlite" if cfg.is_sqlite else "postgresql",
                                            "candles": n_candles, "news_items": n_news},
        "last_news_retrieval": as_utc(last_news).isoformat() if last_news else None,  # type: ignore[union-attr]
        "errors_24h": n_err_24h,
        "resources": {"cpu_percent": psutil.cpu_percent(interval=None), "process_rss_mb": proc.memory_info().rss / 2**20,
                      "system_memory_percent": psutil.virtual_memory().percent, "python": platform.python_version()},
        "components": comps, "jobs": scheduler.job_state,
        "breakers": {k: {"state": b.state, "failures": b.failures} for k, b in health.breakers.items()},
        "integrations": {
            "finnhub": bool(cfg.finnhub_api_key), "anthropic_llm": bool(cfg.anthropic_api_key),
            "sec_user_agent_configured": bool(cfg.sec_user_agent), "yahoo_enabled": cfg.enable_yahoo,
            "kalshi_enabled": cfg.enable_kalshi, "scheduler_enabled": cfg.scheduler_enabled,
        },
        "recent_errors": list(health.recent_errors)[:30],
    })


@router.get("/errors")
def errors(limit: int = 100) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 500))
    with session_scope() as s:
        rows = s.scalars(select(ErrorEvent).order_by(ErrorEvent.ts.desc()).limit(limit)).all()
        return [{"id": r.id, "ts": as_utc(r.ts).isoformat(), "component": r.component, "error_type": r.error_type,  # type: ignore[union-attr]
                 "message": r.message} for r in rows]


@router.get("/settings")
def get_user_settings() -> dict[str, Any]:
    with session_scope() as s:
        return {r.key: r.value for r in s.scalars(select(UserSetting)).all()}


@router.put("/settings")
def put_settings(values: dict[str, Any] = Body(...)) -> dict[str, Any]:
    bad = set(values) - ALLOWED_SETTINGS
    if bad:
        raise HTTPException(400, f"unknown settings: {sorted(bad)}")
    import json

    if len(json.dumps(values)) > 20_000:
        raise HTTPException(400, "settings payload too large")
    with session_scope() as s:
        for k, v in values.items():
            row = s.get(UserSetting, k)
            if row is None:
                s.add(UserSetting(key=k, value=v))
            else:
                row.value = v
    return get_user_settings()
