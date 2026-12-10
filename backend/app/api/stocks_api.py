from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api.common import clean, guarded
from app.db import session_scope
from app.ml import registry, stock_engine
from app.models import NewsItem, Watchlist, WatchlistInfo
from app.news.service import item_dict
from app.providers.fundamentals import fundamentals
from app.providers.stocks import finnhub, normalize_symbol
from app.reliability import health
from app.services import indicators as ind
from app.services import market

router = APIRouter(tags=["stocks"])
PPY = {"1m": 98280, "5m": 19656, "15m": 6552, "1h": 1764, "4h": 441, "1d": 252, "1w": 52}


def sym_param(symbol: str) -> str:
    try:
        return normalize_symbol(symbol)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/stocks/watchlist")
async def watchlist() -> dict[str, Any]:
    with session_scope() as s:
        rows = [(w.symbol, w.kind) for w in s.scalars(select(Watchlist).order_by(Watchlist.added_at)).all()]

    async def one(sym: str, kind: str) -> dict[str, Any]:
        try:
            return {**await market.equity_quote(sym), "kind": kind}
        except market.NoDataError as e:
            return {"symbol": sym, "kind": kind, "quality": "unavailable", "error": str(e)[:200]}
    sem = asyncio.Semaphore(4)

    async def lim(sym: str, kind: str) -> dict[str, Any]:
        async with sem:
            return await one(sym, kind)
    res = await asyncio.gather(*(lim(s, k) for s, k in rows))
    return clean({"items": res})


@router.post("/stocks/watchlist/{symbol}")
async def add(symbol: str) -> dict[str, Any]:
    sym = sym_param(symbol)
    with session_scope() as s:
        if s.scalar(select(Watchlist.symbol).where(Watchlist.symbol == sym)):
            return {"ok": True, "symbol": sym, "existing": True}
        n = len(s.scalars(select(Watchlist)).all())
        if n >= 60:
            raise HTTPException(400, "watchlist limit (60) reached")
    # Validate the ticker resolves to real data before adding it.
    q = await guarded(lambda: market.equity_quote(sym))
    kind = "index" if sym.startswith("^") else ("etf" if (q.get("extra") or {}).get("instrument_type") == "ETF" else "equity")
    with session_scope() as s:
        s.add(Watchlist(symbol=sym, kind=kind))
    return {"ok": True, "symbol": sym, "kind": kind}


@router.delete("/stocks/watchlist/{symbol}")
def remove(symbol: str) -> dict[str, Any]:
    sym = sym_param(symbol)
    with session_scope() as s:
        w = s.get(Watchlist, sym)
        if w:
            s.delete(w)
        info = s.get(WatchlistInfo, sym)
        if info:
            s.delete(info)
    return {"ok": True}


@router.get("/stocks/{symbol}/quote")
async def quote(symbol: str) -> dict[str, Any]:
    sym = sym_param(symbol)
    return clean(await guarded(lambda: market.equity_quote(sym)))


@router.get("/stocks/{symbol}/candles")
async def candles(symbol: str, interval: str = Query("1d", pattern="^(1m|5m|15m|1h|4h|1d|1w)$"),
                  limit: int = Query(400, ge=20, le=3000)) -> dict[str, Any]:
    sym = sym_param(symbol)

    async def go() -> dict[str, Any]:
        res = await market.live_candles(sym, interval, "equity", limit=limit + 200)
        bars = res["bars"]
        if len(bars) < 2:
            raise market.NoDataError(f"no candles for {sym}")
        import pandas as pd

        df = pd.DataFrame([{"ts": b.ts, "open": b.open, "high": b.high, "low": b.low, "close": b.close,
                            "volume": b.volume} for b in bars]).set_index("ts")
        panel = ind.full_panel(df, PPY[interval])
        tail = slice(-limit, None)
        return clean({
            "symbol": sym, "interval": interval, "source": res["source"], "quality": res["quality"],
            "validation": res["validation"], "bars": market.bars_to_json(bars[tail]),
            "indicators": {c: [None if v != v else float(v) for v in panel[c].iloc[tail].tolist()] for c in panel.columns},
            "signals": ind.summarize_signals(df, panel),
            "avg_volume_20": float(df["volume"].tail(20).mean()),
            "note": "Indicators are computed with warm-up history; intraday history limited by provider (1m: 7 days, "
                    "5m/15m: 60 days, 1h: 730 days).",
        })
    return await guarded(go)


@router.get("/stocks/{symbol}/fundamentals")
async def fund(symbol: str) -> dict[str, Any]:
    sym = sym_param(symbol)

    async def go() -> dict[str, Any]:
        price = None
        try:
            price = (await market.equity_quote(sym))["price"]
        except market.NoDataError:
            pass
        try:
            out = await fundamentals(sym, price)
            health.success("feed:sec", kind="feed")
        except Exception as e:  # noqa: BLE001
            health.failure("feed:sec", e, kind="feed")
            raise market.NoDataError(f"SEC EDGAR unavailable: {e}") from e
        if finnhub.enabled:
            try:
                prof = await finnhub.profile(sym)
                out["provider_profile"] = {"source": "finnhub", "market_cap_musd": prof.get("marketCapitalization"),
                                           "industry": prof.get("finnhubIndustry"), "name": prof.get("name")}
                rec = await finnhub.recommendation(sym)
                if rec:
                    out["analyst_recommendations"] = {"source": "finnhub", "latest": rec[0]}
            except Exception as e:  # noqa: BLE001
                out["provider_profile_error"] = str(e)[:160]
        return clean(out)
    return await guarded(go)


@router.get("/stocks/{symbol}/news")
def stock_news(symbol: str, limit: int = Query(40, ge=1, le=200)) -> dict[str, Any]:
    sym = sym_param(symbol)
    with session_scope() as s:
        rows = s.scalars(select(NewsItem).order_by(NewsItem.published_at.desc()).limit(3000)).all()
        items = [item_dict(r) for r in rows if sym in (r.tickers or [])][:limit]
    return clean({"symbol": sym, "items": items})


@router.get("/stocks/earnings/calendar")
async def earnings(days: int = Query(30, ge=1, le=90)) -> dict[str, Any]:
    if not finnhub.enabled:
        return {"available": False, "items": [],
                "reason": "Earnings calendar requires a Finnhub API key (QTI_FINNHUB_API_KEY). Not invented."}
    from app.providers.stocks import days_ago

    with session_scope() as s:
        syms = {w.symbol for w in s.scalars(select(Watchlist)).all()}
    try:
        items = await finnhub.earnings_calendar(days_ago(0), days_ago(-days))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"earnings calendar unavailable: {e}") from e
    items = [i for i in items if i.get("symbol") in syms]
    return {"available": True, "source": "finnhub", "items": sorted(items, key=lambda i: i.get("date") or "")}


@router.post("/stocks/{symbol}/train")
async def train(symbol: str, h: int = Query(5, ge=1, le=60)) -> dict[str, Any]:
    sym = sym_param(symbol)
    try:
        return clean(await guarded(lambda: stock_engine.train_async(sym, h)))
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/stocks/{symbol}/prediction")
async def prediction(symbol: str, h: int = Query(5, ge=1, le=60)) -> dict[str, Any]:
    sym = sym_param(symbol)

    async def go() -> dict[str, Any]:
        if registry.active(stock_engine.family(sym, h)) is None:
            raise HTTPException(409, f"no model trained for {sym} at {h}d horizon; train it first")
        await market.sync_equity_candles(sym, "1d")
        return clean(await asyncio.to_thread(stock_engine.predict, sym, h))
    return await guarded(go)


@router.get("/stocks/{symbol}/models")
def stock_models(symbol: str, h: int = Query(5, ge=1, le=60)) -> dict[str, Any]:
    sym = sym_param(symbol)
    fam = stock_engine.family(sym, h)
    return clean({"family": fam, "versions": registry.list_versions(fam)})


@router.post("/stocks/{symbol}/promote/{version}")
def stock_promote(symbol: str, version: str, h: int = Query(5, ge=1, le=60)) -> dict[str, Any]:
    sym = sym_param(symbol)
    try:
        return clean(registry.set_active(stock_engine.family(sym, h), version, reason="approved by user"))
    except KeyError as e:
        raise HTTPException(404, "unknown version") from e
