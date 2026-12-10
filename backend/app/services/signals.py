"""Deterministic stock metrics and a transparent rules-based quality score from real daily bars.

The score is a ranking heuristic (0..1) built from named, weighted factors; every factor is returned with its
value and contribution so a decision can be explained. It is not a probability and not a forecast."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from app.services import indicators as ind

MIN_BARS = 210  # 200-day average + a little history


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else v


def swing_levels(df: pd.DataFrame, lookback: int = 120, k: int = 5) -> dict[str, list[float]]:
    """Support / resistance from confirmed swing lows / highs (k bars on each side) over the lookback window."""
    d = df.tail(lookback)
    hi, lo = d["high"].to_numpy(), d["low"].to_numpy()
    res, sup = [], []
    for i in range(k, len(d) - k):
        if hi[i] == hi[i - k:i + k + 1].max():
            res.append(float(hi[i]))
        if lo[i] == lo[i - k:i + k + 1].min():
            sup.append(float(lo[i]))
    price = float(d["close"].iloc[-1])
    below = sorted({round(x, 4) for x in sup if x < price}, reverse=True)[:3]
    above = sorted({round(x, 4) for x in res if x > price})[:3]
    return {"support": below, "resistance": above}


def metrics(df: pd.DataFrame) -> dict[str, Any]:
    """Metrics as of the last complete daily bar of `df` (columns open/high/low/close/volume)."""
    if len(df) < 30:
        raise ValueError(f"need at least 30 daily bars, have {len(df)}")
    c, v = df["close"], df["volume"]
    last = float(c.iloc[-1])
    r = np.log(c).diff()

    def ret(n: int) -> float | None:
        return _f(c.iloc[-1] / c.iloc[-1 - n] - 1) if len(c) > n else None

    sma20, sma50 = ind.sma(c, 20), ind.sma(c, 50)
    sma200 = ind.sma(c, 200) if len(c) >= 200 else pd.Series(np.nan, index=c.index)
    atr = ind.atr(df)
    m = ind.macd(c)
    avg_vol20 = _f(v.iloc[-21:-1].mean()) if len(v) > 21 else _f(v.mean())
    w = df.tail(252)
    out: dict[str, Any] = {
        "price": last, "as_of": df.index[-1].isoformat(), "bars": len(df),
        "ret_1d": ret(1), "ret_5d": ret(5), "ret_20d": ret(20), "ret_60d": ret(60), "ret_120d": ret(120),
        "ret_252d": ret(252),
        "sma20": _f(sma20.iloc[-1]), "sma50": _f(sma50.iloc[-1]), "sma200": _f(sma200.iloc[-1]),
        "rsi14": _f(ind.rsi(c).iloc[-1]), "macd_hist": _f(m["hist"].iloc[-1]), "macd": _f(m["macd"].iloc[-1]),
        "atr14": _f(atr.iloc[-1]), "atr_pct": _f(atr.iloc[-1] / last),
        "vol_20d_ann": _f(r.tail(20).std() * math.sqrt(252)), "vol_60d_ann": _f(r.tail(60).std() * math.sqrt(252)),
        "volume": _f(v.iloc[-1]), "avg_volume_20": avg_vol20,
        "rvol": _f(v.iloc[-1] / avg_vol20) if avg_vol20 else None,
        "avg_dollar_volume_20": _f((c * v).tail(20).mean()),
        "high_52w": _f(w["high"].max()), "low_52w": _f(w["low"].min()),
    }
    out["dist_from_high_52w"] = _f(last / out["high_52w"] - 1) if out["high_52w"] else None
    s50, s200 = out["sma50"], out["sma200"]
    if s50 and s200:
        out["trend"] = ("uptrend" if last > s50 > s200 else "downtrend" if last < s50 < s200
                        else "recovering" if last > s50 and s50 < s200 else "weakening" if last < s50 and s50 > s200
                        else "sideways")
    elif s50:
        out["trend"] = "above 50-day average" if last > s50 else "below 50-day average"
    else:
        out["trend"] = "insufficient history"
    out.update(swing_levels(df))
    return out


def _clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def score(m: dict[str, Any], news_tone: float | None = None) -> dict[str, Any]:
    """Weighted factor score in [0, 1] for a LONG idea. Returns score, factors and data completeness."""
    factors: list[dict[str, Any]] = []

    def add(name: str, weight: float, sub: float | None, value: Any, why: str) -> None:
        factors.append({"name": name, "weight": weight, "sub_score": None if sub is None else round(sub, 3),
                        "value": value, "explanation": why})

    p, s50, s200 = m["price"], m.get("sma50"), m.get("sma200")
    if s50 and s200:
        sub = (0.4 if p > s50 else 0.0) + (0.4 if s50 > s200 else 0.0) + (0.2 if p > s200 else 0.0)
        add("trend", 0.30, sub, m.get("trend"),
            f"Price {'above' if p > s50 else 'below'} 50-day ({s50:.2f}); 50-day {'above' if s50 > s200 else 'below'} "
            f"200-day ({s200:.2f}).")
    else:
        add("trend", 0.30, None, m.get("trend"), "Not enough history for the 200-day average.")
    r20, r60 = m.get("ret_20d"), m.get("ret_60d")
    if r20 is not None and r60 is not None:
        sub = _clip(0.5 + 0.5 * math.tanh(4 * (0.4 * r20 + 0.6 * r60)))
        add("momentum", 0.25, sub, {"ret_20d": r20, "ret_60d": r60},
            f"20-day return {r20:+.1%}, 60-day return {r60:+.1%}.")
    else:
        add("momentum", 0.25, None, None, "Insufficient history for momentum.")
    rsi = m.get("rsi14")
    if rsi is not None:
        sub = 1.0 if 45 <= rsi <= 68 else 0.6 if 68 < rsi <= 75 or 38 <= rsi < 45 else 0.2
        tag = "overbought" if rsi > 75 else "stretched" if rsi > 68 else "weak" if rsi < 38 else "constructive"
        add("rsi", 0.10, sub, rsi, f"RSI(14) {rsi:.0f}: {tag}.")
    mh = m.get("macd_hist")
    if mh is not None:
        add("macd", 0.10, 1.0 if mh > 0 else 0.2, mh, f"MACD histogram {'positive' if mh > 0 else 'negative'}.")
    rv, r1 = m.get("rvol"), m.get("ret_1d")
    if rv is not None and r1 is not None:
        sub = 0.9 if (rv >= 1.2 and r1 > 0) else 0.3 if (rv >= 1.5 and r1 < 0) else 0.6
        add("volume", 0.10, sub, rv, f"Relative volume {rv:.2f}x on a {r1:+.2%} day.")
    ap = m.get("atr_pct")
    if ap is not None:
        sub = 1.0 if ap < 0.025 else 0.75 if ap < 0.04 else 0.4 if ap < 0.06 else 0.1
        add("volatility", 0.10, sub, ap, f"Average true range is {ap:.1%} of price per day.")
    dh = m.get("dist_from_high_52w")
    if dh is not None:
        sub = 1.0 if dh > -0.10 else 0.6 if dh > -0.25 else 0.3
        add("52w_high_proximity", 0.05, sub, dh, f"{abs(dh):.0%} below the 52-week high.")
    known = [f for f in factors if f["sub_score"] is not None]
    wsum = sum(f["weight"] for f in known)
    base = sum(f["weight"] * f["sub_score"] for f in known) / wsum if wsum else 0.0
    adj = 0.0
    if news_tone is not None:
        adj = 0.05 * max(-1.0, min(1.0, news_tone))
        factors.append({"name": "news_tone", "weight": 0.05, "sub_score": round(0.5 + adj * 10, 3), "value": news_tone,
                        "explanation": f"Average lexicon tone of recent headlines {news_tone:+.2f} (tone only)."})
    completeness = wsum / 1.0
    for f in known:
        f["contribution"] = round(f["weight"] * f["sub_score"] / wsum, 4) if wsum else 0.0
    return {"score": round(_clip(base + adj), 4), "completeness": round(completeness, 3), "factors": factors,
            "method": "rules: weighted trend / momentum / RSI / MACD / volume / volatility / 52w-high factors"}
