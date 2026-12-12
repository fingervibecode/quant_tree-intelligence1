"""Trading agent, orders, portfolio, notifications, market hours, VIX, scanner, opportunities, chart analysis,
news intelligence and the assistant."""

from __future__ import annotations

from typing import Any

import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from app.api.common import clean, guarded, sync
from app.api.stocks_api import sym_param
from app.db import session_scope
from app.models import Notification
from app.reliability import as_utc
from app.services import (
    agent,
    assistant,
    broker,
    chart_analysis,
    market,
    market_hours,
    news_intel,
    opportunity,
    scanner,
    valuation,
    vix,
)

router = APIRouter(tags=["agent"])


# ------------------------------------------------------------------ market hours
@router.get("/market/hours")
def hours() -> dict[str, Any]:
    return {"primary": market_hours.status(), "exchanges": market_hours.all_status()}


# ------------------------------------------------------------------ agent
@router.get("/agent/status")
def agent_status() -> dict[str, Any]:
    return clean(agent.status())


class PauseBody(BaseModel):
    paused: bool


@router.post("/agent/pause")
def agent_pause(body: PauseBody) -> dict[str, Any]:
    agent.set_flag("agent.paused", body.paused)
    agent.notify("agent", "Agent paused" if body.paused else "Agent resumed")
    return clean(agent.status())


@router.post("/agent/run")
async def agent_run() -> dict[str, Any]:
    """Run one agent cycle now. Orders are only sent during the regular session; otherwise analysis only."""
    return clean(await guarded(lambda: agent.run_cycle(force=True)))


class ResetBody(BaseModel):
    starting_balance: float = Field(100_000.0, ge=1_000, le=1e9)


@router.post("/agent/reset")
async def agent_reset(body: ResetBody) -> dict[str, Any]:
    return await guarded(sync(lambda: agent.reset_account(body.starting_balance)))


@router.get("/agent/decisions")
def decisions(limit: int = Query(200, ge=1, le=2000), symbol: str | None = None,
              action: str | None = Query(None, pattern="^(BUY|SELL|HOLD|SKIP|REDUCE)$")) -> dict[str, Any]:
    return clean({"items": agent.list_decisions(limit, symbol.upper() if symbol else None, action)})


@router.get("/agent/runs")
def runs(limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
    return clean({"items": agent.list_runs(limit)})


@router.get("/agent/positions")
def positions(status: str = Query("open", pattern="^(open|closed|all)$"), limit: int = Query(500, ge=1, le=5000)) -> dict[str, Any]:
    return clean({"items": agent.list_positions(status, limit), "simulated": True})


@router.get("/agent/portfolio")
async def portfolio() -> dict[str, Any]:
    return clean(await agent.portfolio_state(mark=True))


@router.get("/agent/equity")
def equity(limit: int = Query(2000, ge=1, le=20000)) -> dict[str, Any]:
    return {"items": agent.equity_history(limit), "simulated": True}


@router.get("/orders")
def orders(limit: int = Query(200, ge=1, le=2000), symbol: str | None = None,
           status: str | None = Query(None, pattern="^(pending|submitted|filled|rejected|cancelled)$")) -> dict[str, Any]:
    return clean({"items": broker.list_orders(limit, symbol.upper() if symbol else None, status)})


# ------------------------------------------------------------------ notifications
@router.get("/notifications")
def notifications(limit: int = Query(50, ge=1, le=500), unread_only: bool = False) -> dict[str, Any]:
    with session_scope() as s:
        q = select(Notification)
        if unread_only:
            q = q.where(Notification.read.is_(False))
        rows = s.scalars(q.order_by(Notification.id.desc()).limit(limit)).all()
        unread = len(s.scalars(select(Notification.id).where(Notification.read.is_(False))).all())
        return {"unread": unread, "items": [{"id": n.id, "ts": as_utc(n.ts).isoformat(), "kind": n.kind,  # type: ignore[union-attr]
                                             "title": n.title, "body": n.body, "link": n.link, "read": n.read} for n in rows]}


@router.post("/notifications/read")
def notifications_read() -> dict[str, Any]:
    with session_scope() as s:
        s.execute(update(Notification).where(Notification.read.is_(False)).values(read=True))
    return {"ok": True}


# ------------------------------------------------------------------ VIX
@router.get("/vix")
async def vix_overview() -> dict[str, Any]:
    return clean(await guarded(vix.overview))


@router.get("/vix/portfolio")
async def vix_portfolio() -> dict[str, Any]:
    return clean(await guarded(vix.portfolio_impact))


# ------------------------------------------------------------------ scanner / opportunities / watchlist
@router.get("/scanner")
def scan(q: str = "", sector: str | None = None, min_cap: float | None = None, max_cap: float | None = None,
         min_avg_volume: float | None = None, min_vol: float | None = None, max_vol: float | None = None,
         min_ret_20d: float | None = None, max_ret_20d: float | None = None, trend: str | None = None,
         rsi_min: float | None = None, rsi_max: float | None = None, above_sma50: bool | None = None,
         above_sma200: bool | None = None, min_rvol: float | None = None, min_price: float | None = None,
         sort: str = "score", desc: bool = True, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    try:
        return clean(scanner.query(q=q, sector=sector, min_cap=min_cap, max_cap=max_cap, min_avg_volume=min_avg_volume,
                                   min_vol=min_vol, max_vol=max_vol, min_ret_20d=min_ret_20d, max_ret_20d=max_ret_20d,
                                   trend=trend, rsi_min=rsi_min, rsi_max=rsi_max, above_sma50=above_sma50,
                                   above_sma200=above_sma200, min_rvol=min_rvol, min_price=min_price, sort=sort,
                                   desc=desc, limit=limit, offset=offset))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/scanner/search")
def search(q: str = Query(..., min_length=1, max_length=40), limit: int = Query(20, ge=1, le=50)) -> dict[str, Any]:
    return {"items": scanner.search_universe(q, limit)}


@router.get("/scanner/coverage")
def coverage() -> dict[str, Any]:
    return scanner.coverage()


@router.post("/scanner/scan/{symbol}")
async def scan_one(symbol: str) -> dict[str, Any]:
    sym = sym_param(symbol)
    return clean(await guarded(lambda: scanner.scan_symbol(sym)))


@router.post("/scanner/universe/refresh")
async def universe_refresh() -> dict[str, Any]:
    return await guarded(scanner.refresh_universe)


@router.get("/opportunities")
def opportunities(status: str = Query("active", pattern="^(active|invalidated|expired)$"),
                  limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    return clean({"items": opportunities_list(status, limit)})


def opportunities_list(status: str, limit: int) -> list[dict[str, Any]]:
    return scanner.opportunities(status, limit)


@router.get("/analysis/{symbol}")
async def analysis(symbol: str) -> dict[str, Any]:
    """Full 10-point rules-based analysis of one stock (scans it first, so it works for any listed ticker)."""
    sym = sym_param(symbol)
    return clean(await guarded(lambda: scanner.analyze_symbol(sym)))


@router.get("/opportunity/{symbol}")
async def opportunity_assessment(symbol: str, refresh: bool = False) -> dict[str, Any]:
    """Opportunity score 0-100, class, 'Why buy right now?' and the final assessment (cached 15 min per symbol)."""
    sym = sym_param(symbol)
    out = await guarded(lambda: opportunity.assess(sym, refresh=refresh))
    return clean({k: v for k, v in out.items() if k != "ten_point"})


@router.get("/opportunity/{symbol}/history")
def opportunity_history(symbol: str, limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    return clean({"symbol": sym_param(symbol), "items": opportunity.history(sym_param(symbol), limit)})


@router.get("/valuation/{symbol}")
async def relative_value(symbol: str) -> dict[str, Any]:
    """Relative value analysis versus the company's own history and sector peers (SEC data)."""
    sym = sym_param(symbol)
    return clean(await guarded(lambda: valuation.relative_value(sym)))


@router.get("/watchlist/details")
def watchlist_details() -> dict[str, Any]:
    return clean({"items": scanner.watchlist_details()})


# ------------------------------------------------------------------ chart analysis
@router.get("/chart-analysis/{symbol}")
async def chart(symbol: str, interval: str = Query("1d", pattern="^(1m|5m|15m|1h|4h|1d|1w)$"),
                limit: int = Query(300, ge=50, le=1500)) -> dict[str, Any]:
    sym = sym_param(symbol)

    async def go() -> dict[str, Any]:
        res = await market.live_candles(sym, interval, "equity", limit=limit)
        bars = res["bars"]
        if len(bars) < 30:
            raise market.NoDataError(f"only {len(bars)} bars for {sym} {interval}")
        df = pd.DataFrame([{"ts": pd.Timestamp(b.ts), "open": b.open, "high": b.high, "low": b.low, "close": b.close,
                            "volume": b.volume} for b in bars]).set_index("ts")
        out = chart_analysis.analyze(df, interval)
        # analyze() reports its bar count as "bars": keep it as bar_count so it never replaces the candle list.
        out["bar_count"] = out.pop("bars")
        return {**out, "symbol": sym, "interval": interval, "source": res["source"], "quality": res["quality"],
                "bars": market.bars_to_json(bars)}
    return clean(await guarded(go))


# ------------------------------------------------------------------ news intelligence
@router.get("/news/intelligence")
def news_intelligence(hours: int = Query(72, ge=1, le=96)) -> dict[str, Any]:
    return clean(news_intel.intelligence(hours))


# ------------------------------------------------------------------ explain / assistant
@router.get("/explain/topics")
def explain_topics() -> dict[str, Any]:
    return {"items": assistant.topics()}


@router.get("/explain/{topic}")
def explain(topic: str, level: str = Query("simple", pattern="^(simple|professional)$")) -> dict[str, Any]:
    try:
        return assistant.explain(topic, level)
    except KeyError as e:
        raise HTTPException(404, f"no explanation for {topic!r}") from e


class AskBody(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    level: str = Field("simple", pattern="^(simple|professional)$")
    context: dict[str, Any] | None = None
    include_portfolio: bool = True


@router.post("/assistant/ask")
async def ask(body: AskBody) -> dict[str, Any]:
    ctx = dict(body.context or {})
    if body.include_portfolio:
        try:
            pf = await agent.portfolio_state(mark=False)
            ctx["simulated_portfolio"] = {k: pf[k] for k in ("equity", "cash", "invested", "exposure_pct",
                                                             "realized_pnl", "unrealized_pnl", "positions")}
            ctx["recent_agent_decisions"] = agent.list_decisions(10)
        except Exception as e:  # noqa: BLE001
            ctx["portfolio_error"] = str(e)[:200]
    try:
        return await assistant.ask(body.question, ctx, body.level)
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
