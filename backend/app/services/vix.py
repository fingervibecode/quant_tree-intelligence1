"""VIX market intelligence from real index data (Yahoo chart endpoint, delayed; ^VIX, ^VIX3M, ^VVIX, ^GSPC).

VIX is the market's 30-day implied volatility of S&P 500 options. It describes expected volatility, it is NOT a
directional predictor. Everything here is either an observed value, a computed statistic, or a historical base rate
labeled with its sample - never a forecast."""

from __future__ import annotations

import asyncio
import math
import time
from typing import Any

import numpy as np
import pandas as pd

from app.providers.stocks import stock_candles
from app.reliability import health, utcnow
from app.services import market

_cache: dict[str, tuple[float, pd.DataFrame]] = {}
DAILY_TTL = 900.0
INTRADAY_TTL = 120.0

REGIMES = [  # upper bound (exclusive), name, agent sizing multiplier, description
    (12.0, "very_low", 1.0, "Very low implied volatility: complacent conditions; volatility can expand quickly from here."),
    (16.0, "low", 1.0, "Low implied volatility: calm market conditions."),
    (20.0, "normal", 1.0, "Implied volatility close to its long-run median (~18-19)."),
    (25.0, "elevated", 0.75, "Elevated implied volatility: larger daily swings are being priced."),
    (35.0, "high", 0.5, "High implied volatility: stressed conditions; wider ranges and gap risk."),
    (math.inf, "extreme", 0.0, "Extreme implied volatility: crisis-level pricing of risk."),
]


def regime_of(v: float) -> dict[str, Any]:
    for hi, name, mult, desc in REGIMES:
        if v < hi:
            return {"name": name, "sizing_multiplier": mult, "description": desc}
    raise AssertionError


def _frame(bars: list[Any]) -> pd.DataFrame:
    df = pd.DataFrame([{"ts": pd.Timestamp(b.ts), "open": b.open, "high": b.high, "low": b.low, "close": b.close,
                        "volume": b.volume} for b in bars])
    if df.empty:
        return df
    return df.drop_duplicates("ts").sort_values("ts").set_index("ts")


async def _series(symbol: str, interval: str, rng: str, ttl: float) -> pd.DataFrame:
    key = f"{symbol}|{interval}|{rng}"
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    try:
        bars, _ = await stock_candles(symbol, interval, rng)
        df = _frame(bars)
        if df.empty:
            raise market.NoDataError(f"no bars for {symbol}")
        if interval in ("1d", "1w"):
            # Indices stamp their daily bars at different times of day; align on the New York trading date.
            df.index = pd.DatetimeIndex(df.index.tz_convert("America/New_York").date).tz_localize("UTC")
            df = df[~df.index.duplicated(keep="last")]
        _cache[key] = (time.monotonic(), df)
        health.success("feed:vix", kind="feed")
        return df
    except Exception as e:  # noqa: BLE001
        health.failure("feed:vix", e, kind="feed", symbol=symbol)
        if hit:
            return hit[1]  # caller labels it via as_of
        raise market.NoDataError(f"{symbol}: {e}") from e


def _pct_rank(s: pd.Series, v: float) -> float | None:
    s = s.dropna()
    return float((s < v).mean()) if len(s) else None


def _num(x: Any) -> float | None:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else round(f, 4)


def conditional_base_rates(vix: pd.Series, spx: pd.Series, level: float, horizon: int = 20) -> dict[str, Any]:
    """Historical S&P 500 forward returns and VIX forward changes on days whose VIX was in the same regime."""
    df = pd.concat({"vix": vix, "spx": spx}, axis=1).dropna()
    if len(df) < 300:
        return {"available": False, "reason": "insufficient overlapping history"}
    reg = regime_of(level)["name"]
    df["reg"] = [regime_of(v)["name"] for v in df["vix"]]
    df["spx_fwd"] = df["spx"].shift(-horizon) / df["spx"] - 1
    df["vix_fwd"] = df["vix"].shift(-horizon) - df["vix"]
    sub = df[(df["reg"] == reg)].dropna(subset=["spx_fwd", "vix_fwd"])
    if len(sub) < 20:
        return {"available": False, "reason": f"only {len(sub)} days in the '{reg}' regime in the sample"}
    f = sub["spx_fwd"]
    allf = df["spx_fwd"].dropna()
    return {
        "available": True, "regime": reg, "horizon_trading_days": horizon, "n_days": int(len(sub)),
        "sample": {"start": df.index[0].date().isoformat(), "end": df.index[-1].date().isoformat()},
        "spx_forward_return": {"median": _num(f.median()), "p10": _num(f.quantile(0.1)), "p90": _num(f.quantile(0.9)),
                               "share_positive": _num((f > 0).mean())},
        "spx_forward_return_all_days": {"median": _num(allf.median()), "p10": _num(allf.quantile(0.1)),
                                        "p90": _num(allf.quantile(0.9)), "share_positive": _num((allf > 0).mean())},
        "vix_forward_change": {"median": _num(sub["vix_fwd"].median()), "p10": _num(sub["vix_fwd"].quantile(0.1)),
                               "p90": _num(sub["vix_fwd"].quantile(0.9))},
        "caveat": "Overlapping windows from one historical sample; days are not independent. A base rate is not a "
                  "forecast and says nothing about the current path.",
    }


async def overview() -> dict[str, Any]:
    results = await asyncio.gather(
        _series("^VIX", "1d", "10y", DAILY_TTL), _series("^GSPC", "1d", "10y", DAILY_TTL),
        _series("^VIX3M", "1d", "2y", DAILY_TTL), _series("^VVIX", "1d", "2y", DAILY_TTL),
        _series("^VIX", "5m", "5d", INTRADAY_TTL), market.equity_quote("^VIX"),
        return_exceptions=True,
    )
    vix_d, spx_d, v3m_d, vvix_d, intra, q = results
    if isinstance(vix_d, BaseException):
        raise market.NoDataError(f"VIX history unavailable: {vix_d}")
    errors = {n: str(r)[:160] for n, r in zip(["spx", "vix3m", "vvix", "intraday", "quote"],
                                              [spx_d, v3m_d, vvix_d, intra, q], strict=True)
              if isinstance(r, BaseException)}
    vc = vix_d["close"]
    quote = q if isinstance(q, dict) else None
    current = float(quote["price"]) if quote else float(vc.iloc[-1])
    last_close_date = vix_d.index[-1]
    # Previous close: last completed daily bar strictly before today's (in-progress) bar.
    prev = float(vc.iloc[-2]) if len(vc) > 1 else None
    change_pct: float | None
    if quote and quote.get("change_24h_pct") is not None:
        change_pct = float(quote["change_24h_pct"]) / 100.0  # provider reports percent vs previous close
    else:
        change_pct = (current / prev - 1) if prev else None
    lr = np.log(vc).diff()
    one_y, five_y = vc.tail(252), vc.tail(252 * 5)
    sma = {n: _num(vc.rolling(n).mean().iloc[-1]) for n in (10, 20, 50, 200)}
    reg = regime_of(current)
    ch5 = _num(vc.iloc[-1] / vc.iloc[-6] - 1) if len(vc) > 6 else None
    ch20 = _num(vc.iloc[-1] / vc.iloc[-21] - 1) if len(vc) > 21 else None
    trend = ("rising" if sma[10] and sma[20] and current > sma[10] > sma[20]
             else "falling" if sma[10] and sma[20] and current < sma[10] < sma[20] else "mixed")
    phase = ("expansion" if ch5 is not None and ch5 > 0.20 else "contraction" if ch5 is not None and ch5 < -0.15
             else "stable")
    z = None
    if len(lr.dropna()) > 60:
        sd = lr.tail(250).std()
        z = _num(lr.iloc[-1] / sd) if sd else None

    out: dict[str, Any] = {
        "symbol": "^VIX", "current": _num(current), "previous_close": _num(prev), "change_pct": _num(change_pct),
        "quote": {"source": quote["source"], "quality": quote["quality"], "as_of": quote.get("as_of"),
                  "freshness": quote.get("freshness")} if quote else None,
        "daily_as_of": last_close_date.isoformat(),
        "regime": reg, "trend": trend, "phase": phase,
        "moving_averages": sma,
        "change_5d": ch5, "change_20d": ch20,
        "percentile_1y": _num(_pct_rank(one_y, current)), "percentile_5y": _num(_pct_rank(five_y, current)),
        "high_52w": {"value": _num(one_y.max()), "date": one_y.idxmax().date().isoformat()},
        "low_52w": {"value": _num(one_y.min()), "date": one_y.idxmin().date().isoformat()},
        "all_sample_high": {"value": _num(vc.max()), "date": vc.idxmax().date().isoformat()},
        "vix_historical_vol_20d": _num(lr.tail(20).std() * math.sqrt(252)),
        "daily_change_zscore": z,
        "errors": errors,
        "disclaimer": "VIX measures the market's expected 30-day S&P 500 volatility implied by option prices. It is not "
                      "a prediction of market direction. Data: Yahoo Finance chart endpoint (unofficial, delayed).",
    }
    # Term structure / vol of vol
    if not isinstance(v3m_d, BaseException):
        v3 = float(v3m_d["close"].iloc[-1])
        ratio = current / v3 if v3 else None
        out["term_structure"] = {"vix3m": _num(v3), "ratio_vix_to_vix3m": _num(ratio),
                                 "state": None if ratio is None else "backwardation" if ratio > 1 else "contango",
                                 "explanation": "Ratio above 1 (backwardation) means near-term implied volatility is "
                                                "priced above 3-month: typical of acute stress. Below 1 (contango) is "
                                                "the usual calm state."}
    if not isinstance(vvix_d, BaseException):
        out["vvix"] = {"value": _num(vvix_d["close"].iloc[-1]),
                       "explanation": "VVIX is the implied volatility of VIX options (volatility of volatility)."}
    # S&P 500 comparison
    if not isinstance(spx_d, BaseException):
        sc = spx_d["close"]
        both = pd.concat({"vix": vc, "spx": sc}, axis=1).dropna()
        dr = both.pct_change().dropna().tail(60)
        rv20 = np.log(sc).diff().tail(20).std() * math.sqrt(252) * 100
        out["spx"] = {
            "last": _num(sc.iloc[-1]), "change_1d": _num(sc.iloc[-1] / sc.iloc[-2] - 1) if len(sc) > 1 else None,
            "change_20d": _num(sc.iloc[-1] / sc.iloc[-21] - 1) if len(sc) > 21 else None,
            "realized_vol_20d_pct": _num(rv20),
            "implied_minus_realized": _num(current - rv20),
            "corr_daily_changes_60d": _num(dr["vix"].corr(dr["spx"])) if len(dr) > 20 else None,
            "explanation": "VIX minus 20-day realized S&P 500 volatility approximates the volatility risk premium; it "
                           "is usually positive. Daily VIX and S&P 500 changes are typically negatively correlated.",
        }
        out["base_rates"] = conditional_base_rates(vc, sc, current)
        hist = both.tail(260)
        v20 = vc.rolling(20).mean().reindex(hist.index)
        v50 = vc.rolling(50).mean().reindex(hist.index)
        out["history"] = [{"t": int(ix.timestamp()), "vix": _num(r.vix), "spx": _num(r.spx), "sma20": _num(v20.loc[ix]),
                           "sma50": _num(v50.loc[ix])} for ix, r in hist.iterrows()]
    else:
        out["history"] = [{"t": int(ix.timestamp()), "vix": _num(v)} for ix, v in vc.tail(260).items()]
    out["history_long"] = [{"t": int(ix.timestamp()), "vix": _num(v)} for ix, v in vc.resample("W").last().dropna().items()]
    if not isinstance(intra, BaseException):
        out["intraday"] = [{"t": int(ix.timestamp()), "vix": _num(r.close)} for ix, r in intra.iterrows()]
        out["intraday_as_of"] = intra.index[-1].isoformat()
    else:
        out["intraday"] = []
    out["unusual"] = unusual_conditions(out)
    out["assessment"] = assessment(out)
    out["generated_at"] = utcnow().isoformat()
    return out


def unusual_conditions(o: dict[str, Any]) -> list[dict[str, str]]:
    flags: list[dict[str, str]] = []
    z = o.get("daily_change_zscore")
    if z is not None and abs(z) >= 2:
        flags.append({"flag": "large_daily_move", "detail": f"Today's VIX change is {z:+.1f} standard deviations of the "
                                                             "past year's daily log changes."})
    ts = o.get("term_structure") or {}
    if ts.get("state") == "backwardation":
        flags.append({"flag": "backwardation", "detail": f"VIX/VIX3M = {ts['ratio_vix_to_vix3m']:.2f} (>1)."})
    p = o.get("percentile_1y")
    if p is not None and p >= 0.9:
        flags.append({"flag": "top_decile_1y", "detail": f"VIX is above {p:.0%} of the past year's closes."})
    if p is not None and p <= 0.1:
        flags.append({"flag": "bottom_decile_1y", "detail": f"VIX is below {1 - p:.0%} of the past year's closes."})
    spx = o.get("spx") or {}
    c = spx.get("corr_daily_changes_60d")
    if c is not None and c > 0:
        flags.append({"flag": "positive_spx_correlation", "detail": f"60-day correlation of daily VIX and S&P 500 changes "
                                                                    f"is {c:+.2f}; it is normally negative."})
    if o.get("phase") == "expansion":
        flags.append({"flag": "expansion", "detail": f"VIX rose {o['change_5d']:+.0%} over 5 sessions."})
    return flags


def assessment(o: dict[str, Any]) -> dict[str, Any]:
    """Rule-based interpretation: facts first, then what they usually mean, then explicit uncertainty."""
    v, reg = o["current"], o["regime"]
    facts = [f"VIX {v:.2f} ({o['change_pct']:+.1%} vs previous close)" if o.get("change_pct") is not None else f"VIX {v:.2f}",
             f"Regime: {reg['name'].replace('_', ' ')}; 1-year percentile {o['percentile_1y']:.0%}"
             if o.get("percentile_1y") is not None else f"Regime: {reg['name']}",
             f"Trend vs 10/20-day averages: {o['trend']}; 5-day phase: {o['phase']}"]
    ts = o.get("term_structure")
    if ts and ts.get("ratio_vix_to_vix3m") is not None:
        facts.append(f"Term structure {ts['state']} (VIX/VIX3M {ts['ratio_vix_to_vix3m']:.2f})")
    interp = [reg["description"]]
    if o["phase"] == "expansion":
        interp.append("Volatility is expanding: option markets are pricing larger moves than a week ago.")
    elif o["phase"] == "contraction":
        interp.append("Volatility is contracting: fear premium is coming out of option prices.")
    if ts and ts.get("state") == "backwardation":
        interp.append("Backwardation usually accompanies acute, near-term stress rather than slow-building risk.")
    risk = ("low" if reg["name"] in ("very_low", "low") else "moderate" if reg["name"] == "normal"
            else "high" if reg["name"] in ("elevated", "high") else "very high")
    scenarios = [
        {"name": "Volatility normalizes", "condition": "VIX falls back toward its 50-day average "
                                                       f"({o['moving_averages'].get(50) or 'n/a'})",
         "implication": "Typically coincides with steadier equity prices and tighter daily ranges."},
        {"name": "Volatility persists", "condition": "VIX stays near the current level",
         "implication": "Daily ranges stay similar to what is priced now; position sizes should reflect that."},
        {"name": "Volatility spikes", "condition": "VIX rises sharply (e.g. +25% or into backwardation)",
         "implication": "Usually coincides with equity drawdowns and gap risk; stop-losses can slip."},
    ]
    return {"facts": facts, "interpretation": interp, "risk_environment": risk, "scenarios": scenarios,
            "uncertainty": ["VIX does not predict direction; spikes and calm periods can both persist.",
                            "Scenarios are conditional descriptions, not probabilities.",
                            "Data is delayed; intraday values can differ from the official CBOE print."],
            "method": "rules"}


async def portfolio_impact() -> dict[str, Any]:
    """What the current VIX regime means for the agent's simulated portfolio."""
    from app.services import agent  # local import: agent depends on this module

    o = await overview()
    pf = await agent.portfolio_state(mark=False)
    reg = o["regime"]
    spx = await _series("^GSPC", "1d", "10y", DAILY_TTL)
    sr = spx["close"].pct_change()
    rows = []
    port_beta = 0.0
    for p in pf["positions"]:
        beta = None
        try:
            d = market.load_candles(p["symbol"], "1d", limit=130)
            if len(d) > 60:
                pr = d["close"].pct_change()
                pr.index = pr.index.normalize()
                s2 = sr.copy()
                s2.index = s2.index.normalize()
                j = pd.concat({"p": pr, "s": s2}, axis=1).dropna().tail(120)
                if len(j) > 40 and j["s"].var() > 0:
                    beta = float(j["p"].cov(j["s"]) / j["s"].var())
        except Exception:  # noqa: BLE001
            beta = None
        w = p["market_value"] / pf["equity"] if pf["equity"] else 0
        if beta is not None:
            port_beta += w * beta
        rows.append({"symbol": p["symbol"], "weight": _num(w), "beta_120d": _num(beta),
                     "stop_distance_pct": _num((p["current_price"] - p["stop_loss"]) / p["current_price"])
                     if p.get("current_price") else None})
    daily_spx_move = (o["current"] / 100) / math.sqrt(252)
    implied_port_move = abs(port_beta) * daily_spx_move * pf["invested"] if pf["invested"] else 0.0
    return {
        "regime": reg, "vix": o["current"], "simulated": True,
        "exposure_pct": pf["exposure_pct"], "cash_pct": pf["cash"] / pf["equity"] if pf["equity"] else None,
        "portfolio_beta_estimate": _num(port_beta) if rows else None,
        "implied_1sd_daily_spx_move_pct": _num(daily_spx_move),
        "implied_1sd_daily_portfolio_move": _num(implied_port_move),
        "positions": rows,
        "agent_policy": {
            "sizing_multiplier": reg["sizing_multiplier"],
            "new_entries_allowed": reg["sizing_multiplier"] > 0,
            "explanation": f"In the '{reg['name']}' regime the agent multiplies its per-trade risk by "
                           f"{reg['sizing_multiplier']:.2f}" + ("" if reg["sizing_multiplier"] > 0 else
                                                               " - it opens no new positions."),
        },
        "notes": ["The 1-standard-deviation move converts annualized VIX to a daily figure (VIX/sqrt(252)); about one "
                  "trading day in three is expected to move more than that.",
                  "Betas are estimated from the last 120 daily returns and change over time."],
    }
