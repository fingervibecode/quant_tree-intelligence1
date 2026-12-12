"""Market intelligence pages: Solana, Gold, Top 3 Hot Stocks and the VIX risk meter with historical analogs.

Every number carries its source. Assessments are rules-based readings of measured data, not predictions; where a
source fails the field is marked unavailable instead of being filled in."""

from __future__ import annotations

import asyncio
import math
import time
from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select

from app.db import session_scope
from app.models import HotPick, NewsItem, Notification, ScanSnapshot, TacticState, UniverseSymbol, Watchlist, WatchlistInfo
from app.providers.http import client, fetch
from app.providers.macro import fred_series
from app.reliability import as_utc, health, utcnow
from app.services import chart_analysis, market, vix
from app.services import indicators as ind
from app.services import strategies as st

_cache: dict[str, tuple[float, Any]] = {}


def _cached(key: str, ttl: float) -> Any:
    hit = _cache.get(key)
    return hit[1] if hit and time.monotonic() - hit[0] < ttl else None


def _n(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


# ====================================================================== shared technical summary
def technicals(df: pd.DataFrame, tf: str) -> dict[str, Any]:
    c = df["close"]
    m = ind.macd(c)
    out: dict[str, Any] = {
        "price": _n(c.iloc[-1]), "as_of": df.index[-1].isoformat(), "timeframe": tf,
        "rsi14": _n(ind.rsi(c).iloc[-1]),
        "macd": {"line": _n(m["macd"].iloc[-1]), "signal": _n(m["signal"].iloc[-1]), "hist": _n(m["hist"].iloc[-1]),
                 "hist_prev": _n(m["hist"].iloc[-2])},
        "sma": {str(n): _n(ind.sma(c, n).iloc[-1]) for n in (20, 50, 200)},
        "ema": {str(n): _n(ind.ema(c, n).iloc[-1]) for n in (21, 50)},
        "atr14": _n(ind.atr(df).iloc[-1]),
        "rvol": _n(df["volume"].iloc[-1] / df["volume"].iloc[-21:-1].mean()) if df["volume"].iloc[-21:-1].mean() > 0 else None,
        "change": {k: _n(c.iloc[-1] / c.iloc[-1 - n] - 1) if len(c) > n else None for k, n in
                   (("1", 1), ("5", 5), ("20", 20), ("60", 60))},
    }
    p, s50, s200 = out["price"], out["sma"]["50"], out["sma"]["200"]
    out["trend"] = ("uptrend" if p and s50 and s200 and p > s50 > s200 else
                    "downtrend" if p and s50 and s200 and p < s50 < s200 else "mixed")
    try:
        ca = chart_analysis.analyze(df.tail(400), tf)
        pa = (ca.get("pattern_analysis") or {}).get("interpretation") or {}
        out["structure"] = {k: v for k, v in (ca.get("structure") or {}).items() if k in ("trend", "explanation")}
        price = out["price"] or 0
        zones = [{"low": z["low"], "high": z["high"], "mid": (z["low"] + z["high"]) / 2, "touches": z.get("touches"), "type": z["type"]}
                 for z in (ca.get("support_resistance") or [])]
        out["support"] = sorted([z for z in zones if z["mid"] < price], key=lambda z: -z["mid"])[:3]
        out["resistance"] = sorted([z for z in zones if z["mid"] > price], key=lambda z: z["mid"])[:3]
        pats = ca.get("patterns") or []
        out["patterns"] = [{k: p_.get(k) for k in ("name", "bias", "status", "confidence", "explanation", "category", "bars_ago")}
                           for p_ in pats if p_.get("category") != "candlestick"][:8]
        out["candles"] = [{k: p_.get(k) for k in ("name", "bias", "status", "explanation", "bars_ago")}
                          for p_ in pats if p_.get("category") == "candlestick"][:5]
        out["interpretation"] = {k: pa.get(k) for k in ("label", "summary", "net", "bullish", "bearish", "conflict")}
        liq = ca.get("liquidity") or {}
        out["liquidity"] = {"targets": liq.get("targets"), "note": "Liquidity levels are estimated from swing highs/lows "
                                                                   "where stop orders typically cluster; actual orders are not visible."}
        out["volume_profile"] = {k: v for k, v in (ca.get("volume") or {}).items() if k in ("poc", "value_area_high", "value_area_low", "explanation", "rvol_last")}
    except Exception as e:  # noqa: BLE001
        out["structure_error"] = str(e)[:160]
    return st.jsonable(out)


def _series_out(df: pd.DataFrame, n: int) -> list[dict[str, Any]]:
    d = df.tail(n)
    return [{"t": int(ix.timestamp()), "o": _n(r.open), "h": _n(r.high), "l": _n(r.low), "c": _n(r.close), "v": _n(r.volume)}
            for ix, r in d.iterrows()]


def _news(where: Any, hours: int = 24 * 7, limit: int = 12) -> list[dict[str, Any]]:
    since = utcnow() - timedelta(hours=hours)
    with session_scope() as s:
        rows = s.scalars(select(NewsItem).where(NewsItem.published_at >= since, where)
                         .order_by(NewsItem.published_at.desc()).limit(limit)).all()
        out = []
        for r in rows:
            tone = None
            for line in (r.ai_analysis or {}).get("inferred", []):
                if line.startswith("Tone classified"):
                    tone = "negative" if "negative" in line else "positive" if "positive" in line else "neutral"
            out.append({"headline": r.headline, "source": r.source, "url": r.url, "published_at": as_utc(r.published_at).isoformat(),  # type: ignore[union-attr]
                        "tone": tone, "categories": r.categories})
        return out


def _tone(news: list[dict[str, Any]]) -> dict[str, Any]:
    pos = sum(1 for n in news if n["tone"] == "positive")
    neg = sum(1 for n in news if n["tone"] == "negative")
    return {"positive": pos, "negative": neg, "neutral": len(news) - pos - neg, "n": len(news),
            "net": (pos - neg) / len(news) if news else None,
            "method": "Lexicon tone of headlines (rules-based; can misread context). Not a price signal on its own."}


def _tactics_for(asset: str) -> dict[str, Any]:
    with session_scope() as s:
        rows = s.scalars(select(TacticState).where(TacticState.asset == asset, TacticState.status.in_(["confirmed", "waiting"]))).all()
        items = [{"strategy": r.payload.get("strategy_name"), "timeframe": r.timeframe, "side": r.side, "status": r.status,
                  "action": r.payload.get("action"), "quality": r.payload.get("quality"), "evidence_quality": r.payload.get("evidence_quality")}
                 for r in rows]
    items.sort(key=lambda x: (x["status"] != "confirmed", -float(x["quality"] or 0)))
    supported = [x for x in items if x["evidence_quality"] == "positive"]
    return {"items": items[:12], "confirmed_supported": [x for x in supported if x["status"] == "confirmed"],
            "waiting_supported": [x for x in supported if x["status"] == "waiting"]}


def verdict(points: list[tuple[str, float, str]], risk_high: bool) -> dict[str, Any]:
    """points: (factor, score -2..+2, explanation). Returns a transparent verdict."""
    total = sum(p[1] for p in points)
    mx = 2 * len(points) or 1
    pct = total / mx
    if risk_high and pct > 0.2:
        label, text = "attractive_high_risk", "Positive signals, but the risk is high: only with strict risk limits"
    elif pct >= 0.35:
        label, text = "attractive", "Attractive on the measured evidence"
    elif pct >= 0.1:
        label, text = "moderate", "Moderately attractive: more positives than negatives, no strong edge"
    elif pct > -0.15:
        label, text = "neutral_wait", "Neutral: waiting for a clearer setup is reasonable"
    else:
        label, text = "unattractive", "Unattractive right now"
    return {"label": label, "text": text, "score": round(50 + 50 * pct), "points": [
        {"factor": f, "score": s_, "explanation": e, "direction": "positive" if s_ > 0 else "negative" if s_ < 0 else "neutral"}
        for f, s_, e in points],
            "for": [e for _, s_, e in points if s_ > 0], "against": [e for _, s_, e in points if s_ < 0],
            "disclaimer": "Rules-based reading of current data, not a forecast or investment advice. Scores are rankings, not probabilities."}


def _trend_points(t: dict[str, Any], label: str) -> list[tuple[str, float, str]]:
    pts: list[tuple[str, float, str]] = []
    tr = t.get("trend")
    pts.append((f"{label} trend", 2 if tr == "uptrend" else -2 if tr == "downtrend" else 0,
                f"{label}: price {'above' if tr == 'uptrend' else 'below' if tr == 'downtrend' else 'between'} the 50- and 200-period averages ({tr})."))
    r = t.get("rsi14")
    if r is not None:
        pts.append((f"{label} RSI", 1 if 50 <= r <= 68 else -1 if r < 40 else 0 if r <= 75 else -1,
                    f"{label} RSI14 {r:.0f}: " + ("constructive momentum." if 50 <= r <= 68 else "weak momentum." if r < 40 else
                                                  "stretched; pullback risk is higher." if r > 75 else "neutral.")))
    h = (t.get("macd") or {}).get("hist")
    if h is not None:
        pts.append((f"{label} MACD", 1 if h > 0 else -1, f"{label} MACD histogram {'positive' if h > 0 else 'negative'} ({h:+.3g})."))
    ip = t.get("interpretation") or {}
    if ip.get("net") is not None:
        net = ip["net"]
        pts.append((f"{label} chart reading", 1 if net > 0.2 else -1 if net < -0.2 else 0, f"{label} chart reading: {ip.get('label')} - {ip.get('summary') or ''}".strip()))
    return pts


# ====================================================================== SOLANA
async def _coingecko_solana() -> dict[str, Any]:
    d = await fetch("coingecko", "https://api.coingecko.com/api/v3/coins/solana",
                    params={"localization": "false", "tickers": "false", "community_data": "false", "developer_data": "false"},
                    cache_ttl=600)
    md = d.get("market_data") or {}
    return {"market_cap_usd": _n((md.get("market_cap") or {}).get("usd")), "volume_24h_usd": _n((md.get("total_volume") or {}).get("usd")),
            "circulating_supply": _n(md.get("circulating_supply")), "total_supply": _n(md.get("total_supply")),
            "ath_usd": _n((md.get("ath") or {}).get("usd")), "ath_change_pct": _n((md.get("ath_change_percentage") or {}).get("usd")),
            "market_cap_rank": d.get("market_cap_rank"), "source": "CoinGecko public API (cached 10 min)",
            "last_updated": md.get("last_updated")}


async def _solana_network() -> dict[str, Any]:
    await asyncio.sleep(0)
    r = await client().post("https://api.mainnet-beta.solana.com",
                            json={"jsonrpc": "2.0", "id": 1, "method": "getRecentPerformanceSamples", "params": [30]}, timeout=8.0)
    r.raise_for_status()
    samples = r.json().get("result") or []
    if not samples:
        raise ValueError("no performance samples")
    tps = [x["numTransactions"] / x["samplePeriodSecs"] for x in samples if x.get("samplePeriodSecs")]
    nv = [x["numNonVoteTransactions"] / x["samplePeriodSecs"] for x in samples if x.get("samplePeriodSecs") and "numNonVoteTransactions" in x]
    return {"tps_total": float(np.mean(tps)), "tps_non_vote": float(np.mean(nv)) if nv else None, "samples": len(samples),
            "window_minutes": len(samples), "source": "Solana public mainnet RPC (getRecentPerformanceSamples)",
            "note": "Total TPS includes validator vote transactions; non-vote TPS is closer to user activity. A snapshot of the last ~30 minutes, "
                    "not a trend."}


async def solana() -> dict[str, Any]:
    hit = _cached("solana", 120)
    if hit:
        return hit
    res = await asyncio.gather(market.crypto_quote("SOL"), vix._series("SOL-USD", "1d", "5y", 1800), vix._series("SOL-USD", "1h", "60d", 300),
                               vix._series("BTC-USD", "1d", "2y", 1800), _coingecko_solana(), _solana_network(), market.perp("SOL"),
                               return_exceptions=True)
    q, d1, h1, btc, cg, net, perp = res
    errors = {k: str(v)[:160] for k, v in zip(["quote", "daily", "hourly", "btc", "coingecko", "network", "perp"], res, strict=True)
              if isinstance(v, BaseException)}
    if isinstance(d1, BaseException):
        raise market.NoDataError(f"Solana history unavailable: {d1}")
    td = technicals(d1, "1d")
    th = technicals(h1, "1h") if not isinstance(h1, BaseException) else None
    stored = market.load_candles("SOL", "5m")
    t15 = technicals(stored.resample("15min", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna().tail(600), "15m") if len(stored) > 500 else None
    rs = None
    if not isinstance(btc, BaseException):
        j = pd.concat({"s": d1["close"], "b": btc["close"]}, axis=1).dropna()
        if len(j) > 61:
            rs = {"vs_btc_20d": _n((j.s.iloc[-1] / j.s.iloc[-21]) / (j.b.iloc[-1] / j.b.iloc[-21]) - 1),
                  "vs_btc_60d": _n((j.s.iloc[-1] / j.s.iloc[-61]) / (j.b.iloc[-1] / j.b.iloc[-61]) - 1),
                  "corr_60d": _n(j.pct_change().tail(60).corr().iloc[0, 1])}
    news = _news(NewsItem.assets.like('%"SOL"%') | NewsItem.headline.like("%Solana%"), hours=24 * 10, limit=15)
    tone = _tone(news)
    tac = _tactics_for("SOL")
    pts = _trend_points(td, "Daily")
    if th:
        pts.append(("Hourly trend", 1 if th["trend"] == "uptrend" else -1 if th["trend"] == "downtrend" else 0,
                    f"Hourly trend: {th['trend']} (short-term)."))
    if rs and rs["vs_btc_20d"] is not None:
        pts.append(("Relative strength vs BTC", 1 if rs["vs_btc_20d"] > 0.03 else -1 if rs["vs_btc_20d"] < -0.03 else 0,
                    f"SOL {'outperformed' if rs['vs_btc_20d'] > 0 else 'underperformed'} Bitcoin by {rs['vs_btc_20d']:+.1%} over 20 days."))
    fund = None
    if not isinstance(perp, BaseException):
        fund = _n(perp.get("funding_rate"))
        if fund is not None:
            pts.append(("Perpetual funding", -1 if fund > 0.0005 else 1 if fund < -0.0003 else 0,
                        f"Perp funding {fund:+.4%} per 8h: " + ("crowded longs (squeeze risk down)." if fund > 0.0005 else
                                                               "shorts paying longs (crowded shorts)." if fund < -0.0003 else "balanced positioning.")))
    if tone["n"] >= 4 and tone["net"] is not None:
        pts.append(("News tone", 1 if tone["net"] > 0.25 else -1 if tone["net"] < -0.25 else 0,
                    f"News tone over 10 days: {tone['positive']} positive / {tone['negative']} negative of {tone['n']} headlines."))
    if tac["confirmed_supported"]:
        x = tac["confirmed_supported"][0]
        pts.append(("Tested tactic", 1 if x["side"] == "long" else -1, f"Confirmed {x['side']} setup with positive out-of-sample evidence: {x['strategy']} ({x['timeframe']})."))
    vol = _n(np.log(d1["close"]).diff().tail(30).std() * math.sqrt(365))
    risk_high = bool(vol and vol > 0.9)
    v = verdict(pts, risk_high)
    lvl = []
    if td.get("support"):
        lvl.append(f"Nearest daily support {td['support'][0]['low']:.2f}-{td['support'][0]['high']:.2f}")
    if td.get("resistance"):
        lvl.append(f"Nearest daily resistance {td['resistance'][0]['low']:.2f}-{td['resistance'][0]['high']:.2f}")
    out = {
        "asset": "SOL", "name": "Solana", "generated_at": utcnow().isoformat(),
        "quote": q if not isinstance(q, BaseException) else None,
        "market": cg if not isinstance(cg, BaseException) else None,
        "network": net if not isinstance(net, BaseException) else None,
        "derivatives": {k: perp.get(k) for k in ("funding_rate", "open_interest", "basis", "source", "as_of")} if not isinstance(perp, BaseException) else None,
        "technicals": {"1d": td, "1h": th, "15m": t15},
        "relative_strength": rs, "volatility_30d_ann": vol,
        "history": {"1d": _series_out(d1, 730), "1h": _series_out(h1, 24 * 30) if not isinstance(h1, BaseException) else [],
                    "1w": _series_out(d1.resample("W").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(), 260)},
        "news": news, "sentiment": tone, "tactics": tac,
        "catalysts": [n for n in news if any(k in n["headline"].lower() for k in ("etf", "upgrade", "launch", "approval", "sec ", "partnership", "firedancer", "alpenglow"))][:6],
        "assessment": v | {"question": "Is Solana a good opportunity right now?", "key_levels": lvl,
                           "what_would_change": ["A daily close back above the 50-day average with RSI > 50 would improve the trend reading."
                                                 if td["trend"] != "uptrend" else "A daily close below the 50-day average would weaken the trend reading.",
                                                 "Crowded funding (> +0.05% per 8h) raises the risk of a long squeeze."]},
        "errors": errors,
        "data_note": "Price: Coinbase spot (live). History: Yahoo Finance SOL-USD daily/hourly and stored Coinbase 5m candles. "
                     "Market cap/supply: CoinGecko. Network: Solana public RPC. Funding: OKX perpetual. Crypto trades 24/7.",
    }
    out = st.jsonable(out)
    _cache["solana"] = (time.monotonic(), out)
    health.success("intel:solana", kind="service")
    return out


# ====================================================================== GOLD
async def _fred_last(sid: str) -> dict[str, Any]:
    obs = await fred_series(sid)
    s = pd.Series({d: v for d, v in obs})
    return {"value": float(s.iloc[-1]), "date": s.index[-1].date().isoformat(), "change_20obs": float(s.iloc[-1] - s.iloc[-21]) if len(s) > 21 else None,
            "change_60obs": float(s.iloc[-1] - s.iloc[-61]) if len(s) > 61 else None, "series": s}


async def gold() -> dict[str, Any]:
    hit = _cached("gold", 300)
    if hit:
        return hit
    res = await asyncio.gather(vix._series("GC=F", "1d", "10y", 1800), vix._series("GC=F", "1h", "60d", 300), market.equity_quote("GC=F"),
                               vix._series("DX-Y.NYB", "1d", "5y", 1800), vix._series("^TNX", "1d", "5y", 1800),
                               _fred_last("DFII10"), _fred_last("T10YIE"), vix._series("^GSPC", "1d", "5y", 1800),
                               return_exceptions=True)
    d1, h1, q, dxy, tnx, real, bei, spx = res
    errors = {k: str(v)[:160] for k, v in zip(["daily", "hourly", "quote", "dxy", "tnx", "real_yield", "breakeven", "spx"], res, strict=True)
              if isinstance(v, BaseException)}
    if isinstance(d1, BaseException):
        raise market.NoDataError(f"Gold history unavailable: {d1}")
    td = technicals(d1, "1d")
    th = technicals(h1, "1h") if not isinstance(h1, BaseException) else None
    g = d1["close"]
    drivers: list[dict[str, Any]] = []

    def corr_with(other: pd.Series, diff: bool) -> dict[str, Any]:
        o = other.copy()
        o.index = pd.DatetimeIndex(o.index.date)
        gg = g.copy()
        gg.index = pd.DatetimeIndex(gg.index.date)
        j = pd.concat({"g": gg.pct_change(), "o": o.diff() if diff else o.pct_change()}, axis=1).dropna()
        return {"corr_60d": _n(j.tail(60).corr().iloc[0, 1]) if len(j) > 60 else None,
                "corr_250d": _n(j.tail(250).corr().iloc[0, 1]) if len(j) > 250 else None}

    pts = _trend_points(td, "Daily")
    if not isinstance(dxy, BaseException):
        c = corr_with(dxy["close"], False)
        ch = _n(dxy["close"].iloc[-1] / dxy["close"].iloc[-21] - 1)
        drivers.append({"key": "usd", "name": "US dollar index (DXY)", "value": _n(dxy["close"].iloc[-1]), "change_20d": ch, **c,
                        "source": "Yahoo Finance DX-Y.NYB (delayed)",
                        "reading": f"Dollar {'rose' if (ch or 0) > 0 else 'fell'} {abs(ch or 0):.1%} in 20 days; measured 60-day correlation with gold: "
                                   f"{c['corr_60d']:+.2f}." if c["corr_60d"] is not None else "Correlation unavailable."})
        if ch is not None and c["corr_60d"] is not None and c["corr_60d"] < -0.2:
            pts.append(("US dollar", -1 if ch > 0.01 else 1 if ch < -0.01 else 0,
                        f"Dollar {ch:+.1%} over 20 days, and gold has recently moved opposite to the dollar (corr {c['corr_60d']:+.2f})."))
    if not isinstance(tnx, BaseException):
        c = corr_with(tnx["close"], True)
        y = tnx["close"]
        drivers.append({"key": "yields", "name": "US 10Y Treasury yield", "value": _n(y.iloc[-1] / (10 if y.iloc[-1] > 20 else 1)),
                        "change_20d_bp": _n((y.iloc[-1] - y.iloc[-21]) * (10 if y.iloc[-1] > 20 else 100)), **c,
                        "source": "Yahoo Finance ^TNX (delayed)", "reading": f"Measured 60-day correlation of gold returns with yield changes: {c['corr_60d']:+.2f}." if c["corr_60d"] is not None else ""})
    if not isinstance(real, BaseException):
        drivers.append({"key": "real_rates", "name": "10Y real yield (TIPS)", "value": real["value"], "date": real["date"],
                        "change_60obs": real["change_60obs"], "source": "FRED DFII10",
                        "reading": f"Real yield {real['value']:.2f}% ({(real['change_60obs'] or 0):+.2f} pp over ~3 months). Higher real yields raise the "
                                   "opportunity cost of holding gold; the relationship has been unstable in recent years (central-bank buying)."})
        if real["change_60obs"] is not None:
            pts.append(("Real yields", -1 if real["change_60obs"] > 0.25 else 1 if real["change_60obs"] < -0.25 else 0,
                        f"10Y real yield {real['change_60obs']:+.2f} pp over ~3 months."))
    if not isinstance(bei, BaseException):
        drivers.append({"key": "inflation", "name": "10Y breakeven inflation", "value": bei["value"], "date": bei["date"],
                        "change_60obs": bei["change_60obs"], "source": "FRED T10YIE",
                        "reading": f"Market inflation expectations {bei['value']:.2f}% ({(bei['change_60obs'] or 0):+.2f} pp over ~3 months)."})
    if not isinstance(spx, BaseException):
        c = corr_with(spx["close"], False)
        drivers.append({"key": "equities", "name": "S&P 500", "value": _n(spx["close"].iloc[-1]), **c, "source": "Yahoo Finance ^GSPC",
                        "reading": f"Measured 60-day correlation with stocks {c['corr_60d']:+.2f}: " +
                                   ("gold has recently diversified equity risk." if (c["corr_60d"] or 0) < 0.1 else "gold has recently moved with stocks.")
                        if c["corr_60d"] is not None else ""})
    cb = _news(NewsItem.headline.like("%central bank%gold%") | NewsItem.headline.like("%gold reserve%") | NewsItem.headline.like("%PBOC%gold%"),
               hours=24 * 60, limit=6)
    drivers.append({"key": "central_banks", "name": "Central-bank demand", "value": None, "source": "News headlines",
                    "reading": (f"{len(cb)} recent headlines mention central-bank gold activity." if cb else
                                "No recent headlines on central-bank gold purchases in the news database. Official data (World Gold "
                                "Council) is quarterly and not connected."), "news": cb})
    geo = _news(NewsItem.categories.like('%geopolitics%'), hours=72, limit=50)
    drivers.append({"key": "geopolitics", "name": "Geopolitical news flow", "value": len(geo), "source": "News database (72h)",
                    "reading": f"{len(geo)} geopolitics-tagged headlines in 72 hours. Uncertainty does not reliably lift gold: "
                               "measure the reaction, do not assume it."})
    # measured: does gold rise on high-VIX days? (honest check rather than an assumption)
    uncertainty = None
    try:
        vx = market.load_candles("^VIX", "1d")["close"]
        vx.index = pd.DatetimeIndex(vx.index.tz_convert("America/New_York").date)
        gg = g.copy()
        gg.index = pd.DatetimeIndex(gg.index.date)
        fwd = gg.shift(-20) / gg - 1
        j = pd.concat({"v": vx, "f": fwd}, axis=1).dropna()
        hi, lo = j[j.v >= 25], j[j.v < 16]
        uncertainty = {"high_vix_days": len(hi), "high_vix_avg_20d": _n(hi.f.mean()), "high_vix_share_up": _n((hi.f > 0).mean()),
                       "calm_days": len(lo), "calm_avg_20d": _n(lo.f.mean()), "calm_share_up": _n((lo.f > 0).mean()),
                       "period": f"{j.index[0].date()} to {j.index[-1].date()}",
                       "note": "Gold's 20-day forward return after days with VIX >= 25 versus VIX < 16, overlapping windows, past data only."}
    except Exception as e:  # noqa: BLE001
        health.failure("intel:gold_uncertainty", e, kind="service")
    news = _news(NewsItem.headline.like("%gold%") | NewsItem.headline.like("%Gold%") | NewsItem.headline.like("%bullion%"), hours=24 * 7, limit=15)
    tone = _tone(news)
    tac = _tactics_for("GC=F")
    if tac["confirmed_supported"]:
        x = tac["confirmed_supported"][0]
        pts.append(("Tested tactic", 1 if x["side"] == "long" else -1, f"Confirmed {x['side']} setup with positive out-of-sample evidence: {x['strategy']} ({x['timeframe']})."))
    ext = None
    if td["sma"]["200"]:
        ext = td["price"] / td["sma"]["200"] - 1
        if ext > 0.15:
            pts.append(("Extension", -1, f"Price {ext:+.0%} above the 200-day average: an extended trend where pullbacks are common."))
    v = verdict(pts, False)
    out = {
        "asset": "GC=F", "name": "Gold (COMEX front-month futures)", "generated_at": utcnow().isoformat(),
        "quote": q if not isinstance(q, BaseException) else None,
        "technicals": {"1d": td, "1h": th}, "extension_vs_sma200": ext,
        "history": {"1d": _series_out(d1, 750), "1h": _series_out(h1, 24 * 20) if not isinstance(h1, BaseException) else [],
                    "1w": _series_out(d1.resample("W").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(), 260)},
        "drivers": drivers, "uncertainty_check": uncertainty, "news": news, "sentiment": tone, "tactics": tac,
        "assessment": v | {"question": "Is gold currently an attractive opportunity?",
                           "caveat": "Gold does not always rise in uncertain times: it fell sharply in March 2020 and in 2022 while risk was high."},
        "errors": errors,
        "data_note": "Gold price: Yahoo Finance GC=F futures (delayed ~10-15 min, futures roll can cause small jumps). "
                     "Real yields and breakevens: FRED (daily, 1-day lag). Correlations are measured on past data and change over time.",
    }
    out = st.jsonable(out)
    _cache["gold"] = (time.monotonic(), out)
    health.success("intel:gold", kind="service")
    return out


# ====================================================================== TOP 3 HOT STOCKS
HOT_WEIGHTS = {"relative_strength": 0.14, "momentum": 0.12, "volume": 0.10, "pattern": 0.10, "structure": 0.08, "breakout": 0.10,
               "fundamentals": 0.08, "catalyst_news": 0.06, "sector": 0.07, "valuation": 0.05, "market": 0.05, "risk": 0.05}
HOT_LABELS = {"relative_strength": "Relative strength vs S&P 500", "momentum": "Momentum", "volume": "Volume / accumulation",
              "pattern": "Chart patterns", "structure": "Market structure", "breakout": "Breakout potential",
              "fundamentals": "Fundamentals", "catalyst_news": "Earnings / catalysts / news", "sector": "Sector momentum",
              "valuation": "Valuation", "market": "Market conditions", "risk": "Downside risk (higher = lower risk)"}


def _clip(x: float) -> float:
    return float(max(0.0, min(100.0, x)))


def _prefilter(limit: int = 12) -> tuple[list[str], dict[str, float], dict[str, float]]:
    """Candidates from the scanner's measured metrics: liquid, uptrending, strong relative performance, not parabolic."""
    with session_scope() as s:
        rows = s.scalars(select(ScanSnapshot).where(ScanSnapshot.score.is_not(None))).all()
        sectors = {u.symbol: u.sector for u in s.scalars(select(UniverseSymbol).where(UniverseSymbol.symbol.in_([r.symbol for r in rows]))).all()}
        data = [(r.symbol, r.metrics or {}, r.score or 0.0, as_utc(r.as_of)) for r in rows if (r.instrument_type or "EQUITY").upper() in ("EQUITY", "")]
    fresh = [d for d in data if utcnow() - d[3] < timedelta(days=7)]  # type: ignore[operator]
    sec_ret: dict[str, list[float]] = {}
    for sym, m, _, _ in fresh:
        sec = sectors.get(sym)
        if sec and m.get("ret_60d") is not None:
            sec_ret.setdefault(sec, []).append(m["ret_60d"])
    sec_med = {k: float(np.median(v)) for k, v in sec_ret.items() if len(v) >= 3}
    ranked = []
    for sym, m, sc, _ in fresh:
        if (m.get("avg_dollar_volume_20") or 0) < 20e6 or (m.get("price") or 0) < 5:
            continue
        if m.get("trend") != "uptrend" or (m.get("rsi14") or 0) > 80 or (m.get("ret_20d") or 0) > 0.6:
            continue
        pre = sc * 0.5 + min(1.0, max(0.0, (m.get("ret_60d") or 0) / 0.4)) * 0.3 + min(1.0, (m.get("rvol") or 0) / 2) * 0.2
        ranked.append((pre, sym))
    ranked.sort(reverse=True)
    return [s_ for _, s_ in ranked[:limit]], sec_med, {sym: m.get("ret_60d") or 0 for sym, m, _, _ in fresh}


def _hot_components(a: dict[str, Any], spy_ret: dict[str, float], sec_med: dict[str, float]) -> dict[str, dict[str, Any]]:
    m = a.get("metrics") or {}
    ev = a.get("evaluation") or {}
    comps = {c.get("key"): c for c in ev.get("components") or []}
    cs = a.get("chart_summary") or {}
    interp = cs.get("interpretation") or {}
    out: dict[str, dict[str, Any]] = {}
    r60, r20 = m.get("ret_60d"), m.get("ret_20d")
    if r60 is not None and spy_ret.get("60") is not None:
        ex = r60 - spy_ret["60"]
        out["relative_strength"] = {"score": _clip(50 + ex * 200), "explanation": f"60-day return {r60:+.1%} vs S&P 500 {spy_ret['60']:+.1%} ({ex:+.1%} excess)."}
    if r20 is not None and r60 is not None:
        out["momentum"] = {"score": _clip(50 + r20 * 250 * 0.5 + r60 * 120 * 0.5),
                           "explanation": f"20-day {r20:+.1%}, 60-day {r60:+.1%}; RSI14 {m.get('rsi14') or 0:.0f}."}
    rv = m.get("rvol")
    if rv is not None:
        out["volume"] = {"score": _clip(30 + rv * 35), "explanation": f"Relative volume {rv:.2f}x the 20-day average."}
    if interp.get("net") is not None:
        out["pattern"] = {"score": _clip(50 + 50 * interp["net"]), "explanation": f"Chart reading: {interp.get('label')}."}
    stc = (cs.get("structure") or {}).get("trend")
    if stc:
        out["structure"] = {"score": 85 if "bull" in str(stc) or stc == "uptrend" else 20 if "bear" in str(stc) or stc == "downtrend" else 50,
                            "explanation": f"Swing structure: {stc}."}
    hi = m.get("high_52w")
    if hi and m.get("sma20"):
        dist = a["price"] / hi - 1
        out["breakout"] = {"score": _clip(100 + dist * 600) if dist > -0.15 else 10,
                           "explanation": f"{abs(dist):.1%} below the 52-week high ({hi:.2f})" + (" - at/near a breakout level." if dist > -0.03 else ".")}
    for key, ck in (("fundamentals", "fundamentals"), ("valuation", "valuation"), ("market", "environment")):
        c = comps.get(ck)
        if c and c.get("value") is not None:
            out[key] = {"score": _clip(float(c["value"])), "explanation": f"{c.get('label') or key}: {c.get('detail') or c.get('explanation') or ''}"}
    cat = a.get("catalyst") or {}
    news = a.get("news") or []
    nscore = 50.0
    if cat.get("kind") in ("fact", "estimate") and cat.get("date"):
        nscore += 10
    tone = a.get("tone")
    if tone is not None:
        nscore += 30 * float(tone)
    out["catalyst_news"] = {"score": _clip(nscore), "explanation": (cat.get("text") or "No catalyst data.") + f" {len(news)} headlines in 7 days."}
    sec = (a.get("company") or {}).get("sector")
    if sec and sec in sec_med and spy_ret.get("60") is not None:
        sm = sec_med[sec]
        out["sector"] = {"score": _clip(50 + (sm - spy_ret["60"]) * 250), "explanation": f"Median 60-day return in {sec}: {sm:+.1%} (scanned peers)."}
    vol = m.get("vol_20d_ann")
    if vol is not None:
        out["risk"] = {"score": _clip(110 - vol * 120), "explanation": f"20-day annualised volatility {vol:.0%}."}
    return out


async def hot_stocks(refresh: bool = False) -> dict[str, Any]:
    if not refresh:
        with session_scope() as s:
            last = s.scalars(select(HotPick).order_by(HotPick.id.desc()).limit(1)).first()
            if last and utcnow() - as_utc(last.created_at) < timedelta(hours=6):  # type: ignore[operator]
                return last.payload | {"id": last.id}
    from app.services import opportunity

    cands, sec_med, _ = _prefilter()
    spy = await vix._series("SPY", "1d", "2y", 1800)
    spy_ret = {"20": float(spy["close"].iloc[-1] / spy["close"].iloc[-21] - 1), "60": float(spy["close"].iloc[-1] / spy["close"].iloc[-61] - 1)}
    rows = []
    for sym in cands:
        try:
            a = await opportunity.assess(sym)
        except Exception as e:  # noqa: BLE001
            health.failure("intel:hot_stocks", e, kind="service", symbol=sym)
            continue
        comps = _hot_components(a, spy_ret, sec_med)
        wsum = sum(HOT_WEIGHTS[k] for k in comps)
        score = sum(HOT_WEIGHTS[k] * c["score"] for k, c in comps.items()) / wsum if wsum else 0
        ev = a.get("evaluation") or {}
        fin = a.get("final") or {}
        lv = a.get("levels") or {}
        m = a.get("metrics") or {}
        risks = list(ev.get("risk_flags") or []) + list(ev.get("extension_flags") or [])
        qualifies = score >= 62 and wsum >= 0.75 and ev.get("class") not in ("avoid", "overvalued") and len(risks) <= 3
        bull = [c["explanation"] for k, c in sorted(comps.items(), key=lambda kv: -kv[1]["score"]) if c["score"] >= 65][:5]
        rows.append({
            "symbol": sym, "name": (a.get("company") or {}).get("name"), "sector": (a.get("company") or {}).get("sector"),
            "price": a.get("price"), "as_of": a.get("as_of"), "daily_change": m.get("ret_1d"), "volume": m.get("volume"), "rvol": m.get("rvol"),
            "score": round(score, 1), "completeness": round(wsum, 2), "qualifies": qualifies,
            "components": [{"key": k, "label": HOT_LABELS[k], "weight": HOT_WEIGHTS[k], **comps[k]} for k in HOT_WEIGHTS if k in comps],
            "missing": [HOT_LABELS[k] for k in HOT_WEIGHTS if k not in comps],
            "trend": m.get("trend"), "rsi14": m.get("rsi14"), "patterns": [p.get("name") for p in ((a.get("chart_summary") or {}).get("patterns") or [])[:4]],
            "key_levels": {"entry_zone": fin.get("entry_area"), "stop": lv.get("stop"), "target_1": lv.get("target_1"), "target_2": lv.get("target_2"),
                           "risk_reward": lv.get("risk_reward_t1")},
            "news": (a.get("news") or [])[:4], "catalyst": a.get("catalyst"),
            "bull_case": bull, "risks": risks[:6] or ["No specific flags beyond normal market and single-stock risk."],
            "prevent": (fin.get("main_risks") or [])[:4] + [f"A daily close below {lv['stop']:.2f} invalidates the setup." if lv.get("stop") else ""],
            "opportunity_class": ev.get("class_text"), "opportunity_score": ev.get("score"),
            "short_term": fin.get("short_term"), "long_term": fin.get("long_term"),
        })
    rows.sort(key=lambda r: -float(r["score"] or 0))  # type: ignore[arg-type]
    top = [r for r in rows if r["qualifies"]][:3]
    added: list[dict[str, str]] = []
    not_added: list[dict[str, str]] = []
    for r in top:
        res_ = _add_watch(r)
        (added if res_ == "added" else not_added).append({"symbol": str(r["symbol"]), "reason": res_})
    payload = st.jsonable({
        "generated_at": utcnow().isoformat(), "picks": top, "considered": [{k: r[k] for k in ("symbol", "name", "score", "qualifies", "completeness")} for r in rows],
        "candidates": len(cands), "qualified": len([r for r in rows if r["qualifies"]]), "added_to_watchlist": [a["symbol"] for a in added], "not_added": not_added,
        "message": None if len(top) == 3 else f"Only {len(top)} stock(s) met every criterion today. No filler picks are shown.",
        "methodology": {
            "weights": [{"key": k, "label": HOT_LABELS[k], "weight": w} for k, w in HOT_WEIGHTS.items()],
            "steps": ["Start from the scanner's daily metrics (~700 liquid US stocks): average dollar volume >= $20M, price >= $5, uptrend "
                      "(price > 50-day > 200-day), RSI <= 80 and 20-day gain <= 60% (no parabolic chases).",
                      "Rank by scanner score, 60-day momentum and relative volume; take the top 12 candidates.",
                      "Run the full opportunity analysis on each (chart patterns, structure, SEC fundamentals, valuation vs own history, "
                      "catalysts, news, VIX environment).",
                      "Score 12 components 0-100 with the weights shown; missing inputs are excluded and reported.",
                      "Qualify only if score >= 62, >= 75% of inputs available, opportunity class not 'avoid'/'overvalued' and at most 3 risk flags."],
            "not_used": "Top daily gainers are not ranked directly; a big one-day move without structure, volume and relative strength does not qualify.",
        },
        "disclaimer": "A ranked research list, not a promise of a rally or investment advice. Qualifying stocks are added to the watchlist "
                      "(source: Top 3 Hot Stocks); nothing is bought automatically.",
        "spy": spy_ret,
    })
    with session_scope() as s:
        hp = HotPick(payload=payload)
        s.add(hp)
        s.flush()
        pid = hp.id
    return payload | {"id": pid}


def _add_watch(r: dict[str, Any]) -> str:
    from app.services.scanner import WATCHLIST_LIMIT

    with session_scope() as s:
        if s.get(Watchlist, r["symbol"]) is not None:
            return "already on the watchlist"
        if (s.scalar(select(func.count()).select_from(Watchlist)) or 0) >= WATCHLIST_LIMIT:
            return f"watchlist full ({WATCHLIST_LIMIT} symbols) - remove one to make room"
        reason = f"Top 3 Hot Stocks (score {r['score']:.0f}/100): " + "; ".join(r["bull_case"][:3])
        s.add(Watchlist(symbol=r["symbol"], kind="equity"))
        s.add(WatchlistInfo(symbol=r["symbol"], source="hot_stocks", reason=reason[:2000], analysis={"hot_pick": r},
                            added_price=r["price"], last_score=r["score"] / 100, status="watching"))
        s.add(Notification(kind="watchlist", title=f"{r['symbol']} added to watchlist (Top 3 Hot Stocks)",
                           body=f"{reason[:400]} (No order was placed.)", link="/hot-stocks"))
    return "added"


def hot_history(limit: int = 20) -> list[dict[str, Any]]:
    with session_scope() as s:
        return [{"id": h.id, "created_at": as_utc(h.created_at).isoformat(),  # type: ignore[union-attr]
                 "picks": [{"symbol": p["symbol"], "score": p["score"], "price": p["price"]} for p in (h.payload or {}).get("picks", [])],
                 "qualified": (h.payload or {}).get("qualified")}
                for h in s.scalars(select(HotPick).order_by(HotPick.id.desc()).limit(limit)).all()]


# ====================================================================== VIX RISK METER + ANALOGS
RISK_LEVELS = [("very_low", "Very low risk"), ("low", "Low risk"), ("moderate", "Moderate risk"), ("elevated", "Elevated risk"),
               ("high", "High risk"), ("extreme", "Extreme risk")]


def _analogs(vc: pd.Series, sc: pd.Series, level: float, ch5: float | None) -> dict[str, Any]:
    j = pd.concat({"v": vc, "s": sc}, axis=1).dropna()
    j["v5"] = j.v / j.v.shift(5) - 1
    lo, hi = level * 0.85, level * 1.15
    rising = ch5 is not None and ch5 > 0
    mask = (j.v >= lo) & (j.v <= hi)
    if ch5 is not None:
        mask &= (j.v5 > 0) if rising else (j.v5 <= 0)
    idx = list(j.index[mask])
    episodes = []
    last = None
    for t in idx:  # one observation per episode: at least 20 trading days apart
        if last is None or j.index.get_loc(t) - j.index.get_loc(last) >= 20:
            episodes.append(t)
            last = t
    episodes = [t for t in episodes if j.index.get_loc(t) < len(j) - 1]
    horizons = {"1w": 5, "1m": 21, "3m": 63}
    rows = []
    for t in episodes:
        i = j.index.get_loc(t)
        r = {"date": t.date().isoformat(), "vix": float(j.v.iloc[i]), "vix_direction": "rising" if j.v5.iloc[i] > 0 else "falling",
             "spx_prior_20d": float(j.s.iloc[i] / j.s.iloc[i - 20] - 1) if i >= 20 else None}
        for k, h in horizons.items():
            r[f"spx_{k}"] = float(j.s.iloc[i + h] / j.s.iloc[i] - 1) if i + h < len(j) else None
        k_ = i
        while k_ < len(j) - 1 and lo <= j.v.iloc[k_] <= hi * 1.3:
            k_ += 1
        r["regime_days"] = int(k_ - i)
        rows.append(r)
    agg = {}
    for k in horizons:
        vals = np.array([r[f"spx_{k}"] for r in rows if r[f"spx_{k}"] is not None])
        agg[k] = {"n": len(vals), "mean": _n(vals.mean()) if len(vals) else None, "median": _n(np.median(vals)) if len(vals) else None,
                  "share_positive": _n((vals > 0).mean()) if len(vals) else None, "positive": int((vals > 0).sum()), "negative": int((vals <= 0).sum()),
                  "worst": _n(vals.min()) if len(vals) else None, "best": _n(vals.max()) if len(vals) else None}
    base = {}
    for k, h in horizons.items():
        f = (j.s.shift(-h) / j.s - 1).dropna()
        base[k] = {"mean": _n(f.mean()), "share_positive": _n((f > 0).mean()), "n": len(f)}
    return st.jsonable({"criteria": f"VIX between {lo:.1f} and {hi:.1f}" + (f" and {'rising' if rising else 'falling'} over 5 days" if ch5 is not None else "")
                        + "; one observation per episode (>= 20 trading days apart).",
                        "episodes": rows[-40:][::-1], "aggregate": agg, "unconditional": base, "observations": len(rows),
                        "period": f"{j.index[0].date()} to {j.index[-1].date()}",
                        "reliability": st.reliability(len(rows)),
                        "note": "Historical analogs describe what followed similar readings in the past. They are not a forecast: "
                                "overlapping windows, few independent episodes and changing market structure limit what they show."})


async def vix_risk() -> dict[str, Any]:
    hit = _cached("vix_risk", 300)
    if hit:
        return hit
    o = await vix.overview()
    vc_df, sc_df = await asyncio.gather(vix._series("^VIX", "1d", "10y", 3600), vix._series("^GSPC", "1d", "10y", 3600))
    vc, sc = vc_df["close"], sc_df["close"]
    cur = o["current"]
    pts: list[dict[str, Any]] = []

    def add(name: str, score: float, value: Any, text: str) -> None:
        pts.append({"factor": name, "score": score, "value": value, "explanation": text})

    add("VIX level", 0 if cur < 13 else 1 if cur < 16 else 2 if cur < 20 else 3 if cur < 25 else 4 if cur < 35 else 5, cur,
        f"VIX {cur:.1f}.")
    ch = o.get("change_pct")
    if ch is not None:
        add("Daily change", 0 if ch < 0.05 else 2 if ch < 0.15 else 4, ch, f"VIX {ch:+.1%} versus the previous close.")
    p1 = o.get("percentile_1y")
    if p1 is not None:
        add("1-year percentile", p1 * 5, p1, f"Higher than {p1:.0%} of the last year's closes.")
    ts = o.get("term_structure") or {}
    if ts.get("ratio_vix_to_vix3m"):
        r = ts["ratio_vix_to_vix3m"]
        add("Term structure", 0.5 if r < 0.85 else 1.5 if r < 0.95 else 3 if r < 1.0 else 5, r,
            f"VIX/VIX3M {r:.2f} ({ts.get('state')}): " + ("near-term stress priced above 3-month." if r >= 1 else "flattening, close to inversion." if r >= 0.95 else "normal upward-sloping curve."))
    spx = o.get("spx") or {}
    if spx.get("change_20d") is not None:
        c20 = spx["change_20d"]
        add("S&P 500 trend", 0.5 if c20 > 0.03 else 1.5 if c20 > 0 else 3 if c20 > -0.05 else 5, c20, f"S&P 500 {c20:+.1%} over 20 days.")
    if spx.get("realized_vol_20d_pct") is not None:
        rv = spx["realized_vol_20d_pct"]
        add("Realized volatility", 0.5 if rv < 10 else 1.5 if rv < 15 else 3 if rv < 22 else 5, rv, f"20-day realized S&P 500 volatility {rv:.1f}%.")
    be = o.get("buy_environment") or {}
    br = be.get("breadth") or {}
    b = br.get("equal_weight_vs_cap_weight_20d") if isinstance(br, dict) else None
    p50 = br.get("pct_above_sma50") if isinstance(br, dict) else None
    if p50 is not None:
        add("Market breadth", 0.5 if p50 > 0.65 else 1.5 if p50 > 0.5 else 3 if p50 > 0.35 else 4.5, p50,
            f"{p50:.0%} of {br.get('sample')} scanned stocks above their 50-day average"
            + (f"; equal-weight vs cap-weight S&P 500 {b:+.1%} over 20 days." if b is not None else "."))
    elif b is not None:
        add("Market breadth", 1 if b > 0 else 2.5 if b > -0.02 else 4, b, f"Equal-weight vs cap-weight S&P 500 over 20 days {b:+.1%}.")
    if o.get("change_5d") is not None:
        c5 = o["change_5d"]
        add("Volatility expansion", 0.5 if c5 < 0 else 2 if c5 < 0.2 else 4 if c5 < 0.5 else 5, c5, f"VIX {c5:+.0%} over 5 trading days.")
    try:
        from app.models import EconEvent
        with session_scope() as s:
            high = [e.name for e in s.scalars(select(EconEvent).where(
                EconEvent.scheduled_at >= utcnow(), EconEvent.scheduled_at <= utcnow() + timedelta(days=3), EconEvent.importance == "high")).all()]
        add("Economic events (3 days)", 2.5 if high else 1, len(high), f"{len(high)} high-impact events in the next 3 days." if high else "No high-impact events scheduled in the next 3 days.")
    except Exception as e:  # noqa: BLE001
        health.failure("intel:vix_risk_events", e, kind="service")
    avg = float(np.mean([p["score"] for p in pts]))
    lvl_i = 0 if avg < 0.9 else 1 if avg < 1.7 else 2 if avg < 2.5 else 3 if avg < 3.3 else 4 if avg < 4.1 else 5
    if cur >= 35:
        lvl_i = max(lvl_i, 5)
    elif cur >= 28:
        lvl_i = max(lvl_i, 4)
    key, label = RISK_LEVELS[lvl_i]
    analogs = _analogs(vc, sc, cur, o.get("change_5d"))
    m1 = analogs["aggregate"]["1m"]
    means = (f"In {m1['n']} past episodes with similar VIX readings, the S&P 500 was higher one month later "
             f"{(m1['share_positive'] or 0):.0%} of the time (median {(m1['median'] or 0):+.1%}, worst {(m1['worst'] or 0):+.1%}); "
             f"over all days since {analogs['period'][:4]} the share was {(analogs['unconditional']['1m']['share_positive'] or 0):.0%}.") if m1["n"] else \
        "Too few similar episodes for a historical comparison."
    adjust = {
        0: ["Normal position sizes; complacency can end abruptly, so keep stops in place.", "Breakout and trend strategies have historically done relatively well in calm regimes."],
        1: ["Normal sizing and normal confirmation requirements."],
        2: ["Standard sizing; prefer setups with volume confirmation."],
        3: ["Reduce position size (the paper agent uses a 0.75x VIX multiplier)", "Require stronger confirmation; avoid chasing extended moves", "Widen stops only with smaller size."],
        4: ["Cut position size substantially (0.5x)", "Only the best-evidenced setups; prefer waiting", "Expect wider daily ranges and gaps."],
        5: ["New long entries mostly paused; capital preservation first", "Mean-reversion bounces are possible but violent; size very small", "Re-assess daily."],
    }[lvl_i]
    out = st.jsonable({
        "level": key, "label": label, "index": lvl_i, "levels": [{"key": k, "label": lab} for k, lab in RISK_LEVELS],
        "composite": avg, "factors": pts, "vix": cur, "regime": o.get("regime"), "analogs": analogs,
        "what_it_means": {"question": "What does current VIX mean for the market?",
                          "text": f"{label}. VIX {cur:.1f} is in the '{(o.get('regime') or {}).get('name', '')}' regime. {means}",
                          "caveat": "VIX measures expected volatility, not direction. Historical analogs are not predictions."},
        "how_ai_adjusts": {"question": "How should the AI adjust its trading?", "steps": adjust,
                           "applied": "The simulated agent already scales its risk budget by a VIX multiplier; tactics show 'WAIT' "
                                      "instead of a paper-trade opportunity for long setups when the environment is elevated and evidence is weak."},
        "generated_at": utcnow().isoformat(), "source": "Yahoo Finance ^VIX, ^VIX3M, ^GSPC, RSP, SPY (delayed); economic calendar.",
    })
    _cache["vix_risk"] = (time.monotonic(), out)
    return out
