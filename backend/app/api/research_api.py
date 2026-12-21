"""Research system endpoints: performance forensics, decision-engine study, market regime, company research,
reversals, high-conviction / long-term / day-trading rankings, events, alerts, prediction accuracy, learning and
benchmarks. Read-only research: nothing here places orders; everything trade-related is simulated."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.api.common import clean, guarded
from app.providers.stocks import normalize_symbol
from app.services import (
    alerts,
    benchmark,
    company_research,
    confidence,
    conviction,
    daytrading,
    events,
    forensics,
    intel_store,
    lessons,
    market_regime,
    reversal,
)

router = APIRouter(prefix="/research", tags=["research"])


def _sym(s: str) -> str:
    try:
        return normalize_symbol(s)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/forensics")
async def get_forensics(refresh: bool = False) -> dict[str, Any]:
    if not refresh:
        hit = intel_store.latest("forensics", max_age_s=24 * 3600)
        if hit:
            return clean(hit)
    return clean(await guarded(forensics.investigate))


@router.get("/engine-backtest")
async def engine_backtest(force: bool = False) -> dict[str, Any]:
    return clean(await guarded(lambda: forensics.engine_backtest(force)))


@router.get("/regime")
async def regime(force: bool = False) -> dict[str, Any]:
    return clean(await guarded(lambda: market_regime.detect(force)))


@router.get("/company/{symbol}")
async def company(symbol: str, refresh: bool = False) -> dict[str, Any]:
    s = _sym(symbol)
    return clean(await guarded(lambda: company_research.research(s, refresh)))


@router.get("/reversal/{symbol}")
async def reversal_one(symbol: str) -> dict[str, Any]:
    s = _sym(symbol)
    return clean(await guarded(lambda: reversal.analyze(s)))


@router.get("/reversals")
async def reversals(force: bool = False) -> dict[str, Any]:
    return clean(await guarded(lambda: reversal.scan(force=force)))


@router.get("/conviction")
async def conviction_rank(horizon: str = Query("swing", pattern="^(swing|long_term)$"), force: bool = False) -> dict[str, Any]:
    return clean(await guarded(lambda: conviction.rank(horizon, force=force)))


@router.get("/conviction/{symbol}")
async def conviction_one(symbol: str, horizon: str = Query("swing", pattern="^(swing|long_term)$"),
                         refresh: bool = False) -> dict[str, Any]:
    s = _sym(symbol)
    return clean(await guarded(lambda: conviction.evaluate(s, horizon, refresh=refresh)))


@router.get("/daytrading")
async def day_trading(force: bool = False) -> dict[str, Any]:
    return clean(await guarded(lambda: daytrading.scan(force=force)))


@router.get("/events")
async def calendar_events(days: int = Query(30, ge=1, le=90)) -> dict[str, Any]:
    syms = daytrading.universe(extra=0) + [x for x in conviction._candidates(20) if x not in daytrading.CORE]
    syms = [s for s in syms if s not in ("SPY", "QQQ")]
    return clean(await guarded(lambda: events.calendar(syms[:30], days)))


@router.get("/events/{symbol}")
async def company_events(symbol: str) -> dict[str, Any]:
    s = _sym(symbol)
    return clean(await guarded(lambda: events.company_events(s)))


@router.get("/alerts")
def list_alerts(active_only: bool = True, limit: int = Query(200, ge=1, le=1000)) -> dict[str, Any]:
    return clean(alerts.list_alerts(active_only, limit))


@router.get("/accuracy")
async def accuracy() -> dict[str, Any]:
    return clean(await asyncio.to_thread(confidence.accuracy))


@router.post("/predictions/resolve")
async def resolve_predictions() -> dict[str, Any]:
    return clean(await asyncio.to_thread(confidence.resolve_due))


@router.get("/probability/engine")
def engine_probability() -> dict[str, Any]:
    return clean(confidence.from_engine_backtest(intel_store.latest(forensics.BACKTEST_KIND)))


@router.get("/lessons")
async def get_lessons(build: bool = False) -> dict[str, Any]:
    if build:
        await guarded(lessons.build)
    return clean(await asyncio.to_thread(lessons.summary))


@router.get("/benchmark")
async def get_benchmark(force: bool = False) -> dict[str, Any]:
    return clean(await guarded(lambda: benchmark.report(force)))


@router.get("/history/{kind}")
def snapshot_history(kind: str, key: str = "", limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
    allowed = {"forensics", "engine_backtest", "market_regime", "company_research", "reversal_scan", "conviction_swing",
               "conviction_long_term", "daytrading", "benchmark"}
    if kind not in allowed:
        raise HTTPException(404, "unknown history kind")
    rows = intel_store.history(kind, key, limit)
    return clean({"kind": kind, "items": [{k: v for k, v in r.items() if k != "payload"} for r in rows]})
