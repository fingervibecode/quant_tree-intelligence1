from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Query

from app.api.common import asset_param, clean, guarded
from app.providers.macro import SERIES, fred_series
from app.reliability import health, utcnow
from app.services import indicators as ind
from app.services import market
from app.services.regime import describe_current, regime_frame

router = APIRouter(tags=["markets"])
INTERVALS = ["1m", "5m", "15m", "1h", "1d"]


@router.get("/crypto/quotes")
async def quotes() -> dict[str, Any]:
    async def one(a: str) -> dict[str, Any]:
        try:
            return await market.crypto_quote(a)
        except market.NoDataError as e:
            return {"symbol": a, "quality": "unavailable", "error": str(e)[:200]}
    res = await asyncio.gather(*(one(a) for a in market.assets()))
    return {"quotes": res, "time": utcnow().isoformat()}


@router.get("/crypto/{asset}/quote")
async def quote(asset: str) -> dict[str, Any]:
    a = asset_param(asset)
    return await guarded(lambda: market.crypto_quote(a))


@router.get("/crypto/{asset}/book")
async def book(asset: str) -> dict[str, Any]:
    a = asset_param(asset)
    return await guarded(lambda: market.crypto_book(a))


@router.get("/crypto/{asset}/perp")
async def perp(asset: str) -> dict[str, Any]:
    a = asset_param(asset)
    return await guarded(lambda: market.perp(a))


@router.get("/crypto/{asset}/candles")
async def candles(asset: str, interval: str = Query("1h", pattern="^(1m|5m|15m|1h|1d)$"),
                  limit: int = Query(300, ge=20, le=1000)) -> dict[str, Any]:
    a = asset_param(asset)

    async def go() -> dict[str, Any]:
        res = await market.live_candles(a, interval, "crypto", limit=limit)
        bars = res["bars"]
        df = _df(bars)
        ppy = {"1m": 525600, "5m": 105120, "15m": 35040, "1h": 8760, "1d": 365}[interval]
        panel = ind.full_panel(df, ppy) if len(df) >= 30 else None
        return clean({
            "symbol": a, "interval": interval, "source": res["source"], "quality": res["quality"],
            "validation": res["validation"], "bars": market.bars_to_json(bars),
            "indicators": _panel_json(panel) if panel is not None else None,
            "signals": ind.summarize_signals(df, panel) if panel is not None else None,
        })
    return await guarded(go)


def _df(bars: list[Any]) -> Any:
    import pandas as pd

    return pd.DataFrame([{"ts": b.ts, "open": b.open, "high": b.high, "low": b.low, "close": b.close,
                          "volume": b.volume} for b in bars]).set_index("ts")


def _panel_json(panel: Any) -> dict[str, list[Any]]:
    return {c: [None if v != v else float(v) for v in panel[c].tolist()] for c in panel.columns}


@router.get("/regime/{asset}")
async def regime(asset: str) -> dict[str, Any]:
    a = asset_param(asset)

    async def go() -> dict[str, Any]:
        c5 = market.load_candles(a, "5m", since=utcnow() - timedelta(days=14))
        if len(c5) < 600:
            raise market.NoDataError(f"only {len(c5)} stored 5m bars for {a}; history still syncing")
        rf = regime_frame(c5["close"])
        hist = rf.dropna(subset=["regime"]).iloc[::6].tail(400)
        return clean({
            "asset": a, "current": describe_current(rf),
            "history": [{"t": int(i.timestamp()), "regime": r.regime, "vol_pct": r.vol_pct, "trend_t": r.trend_t,
                         "close": float(c5.loc[i, "close"])} for i, r in hist.iterrows()],
            "method": "Rolling realized-vol percentile, short/long vol ratio, OLS trend t-stat, robust return z-score",
            "source": "stored 5m candles",
        })
    return await guarded(go)


@router.get("/macro")
async def macro() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for sid, (label, unit, freq) in SERIES.items():
        try:
            obs = await fred_series(sid)
            d, v = obs[-1]
            prev = obs[-2][1] if len(obs) > 1 else None
            out[sid] = {"label": label, "unit": unit, "frequency": freq, "value": v, "date": d.date().isoformat(),
                        "previous": prev, "source": "FRED (St. Louis Fed)",
                        "url": f"https://fred.stlouisfed.org/series/{sid}"}
        except Exception as e:  # noqa: BLE001
            out[sid] = {"label": label, "unavailable": True, "error": str(e)[:160]}
            health.failure("feed:macro", e, kind="feed", series=sid)
    return {"series": out, "note": "FRED observations are dated by reference period and published with a lag."}
