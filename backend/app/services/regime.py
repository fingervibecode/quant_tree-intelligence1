"""Market regime detection with transparent statistics.

Regimes per bar (multi-label, using only past data):
  * volatility level: low / normal / high by rolling percentile of realized vol over a long lookback
  * vol expansion: short-window vol / long-window vol > 1.5
  * trend vs sideways: |t-statistic| of the slope of log-price on time over the trend window (> 2 => trending)
  * unusual: |latest return| > 4 robust z-scores (median/MAD)
  * liquidity deterioration (live only): current spread / median recorded spread > 2 or depth < 0.5x median
A primary label is derived for display and per-regime model evaluation.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

REGIMES = ["low_vol_sideways", "low_vol_trending", "high_vol_sideways", "high_vol_trending", "vol_expansion", "unusual"]


def rolling_trend_t(logp: pd.Series, n: int) -> pd.Series:
    """t-stat of OLS slope of log-price on time index, rolling, vectorized."""
    x = np.arange(n, dtype=float)
    xm = x.mean()
    sxx = ((x - xm) ** 2).sum()
    def tstat(y: np.ndarray) -> float:
        ym = y.mean()
        b = ((x - xm) * (y - ym)).sum() / sxx
        resid = y - (ym + b * (x - xm))
        s2 = (resid**2).sum() / (n - 2)
        se = np.sqrt(s2 / sxx) if s2 > 0 else np.nan
        return float(b / se) if se and se > 0 else 0.0
    return logp.rolling(n, min_periods=n).apply(tstat, raw=True)


def regime_frame(close: pd.Series, short: int = 12, long: int = 288, trend_n: int = 36, pct_lookback: int = 2016) -> pd.DataFrame:
    r = np.log(close).diff()
    vs = r.rolling(short, min_periods=short).std()
    vl = r.rolling(long, min_periods=long // 2).std()
    pct = vl.rolling(pct_lookback, min_periods=long).rank(pct=True)
    t = rolling_trend_t(np.log(close), trend_n)
    med = r.rolling(long, min_periods=long // 2).median()
    mad = (r - med).abs().rolling(long, min_periods=long // 2).median() * 1.4826
    z = (r - med) / mad.replace(0, np.nan)
    df = pd.DataFrame({"vol_short": vs, "vol_long": vl, "vol_pct": pct, "trend_t": t, "ret_z": z}, index=close.index)
    df["vol_ratio"] = df["vol_short"] / df["vol_long"]
    hi = df["vol_pct"] > 0.66
    trending = df["trend_t"].abs() > 2.0
    label = np.where(hi, np.where(trending, "high_vol_trending", "high_vol_sideways"),
                     np.where(trending, "low_vol_trending", "low_vol_sideways"))
    label = np.where(df["vol_ratio"] > 1.5, "vol_expansion", label)
    label = np.where(df["ret_z"].abs() > 4, "unusual", label)
    df["regime"] = pd.Series(label, index=df.index).where(df["vol_pct"].notna() & df["trend_t"].notna())
    return df


def describe_current(df: pd.DataFrame, liquidity: dict[str, Any] | None = None) -> dict[str, Any]:
    last = df.dropna(subset=["regime"]).iloc[-1] if df["regime"].notna().any() else None
    if last is None:
        return {"regime": None, "reason": "insufficient history"}
    flags: dict[str, Any] = {
        "volatility_level": "high" if last.vol_pct > 0.66 else "low" if last.vol_pct < 0.33 else "normal",
        "trend": "trending_up" if last.trend_t > 2 else "trending_down" if last.trend_t < -2 else "sideways",
        "vol_expansion": bool(last.vol_ratio > 1.5),
        "unusual_move": bool(abs(last.ret_z) > 4),
    }
    if liquidity:
        flags["liquidity_deterioration"] = liquidity.get("deteriorated")
    return {
        "regime": last.regime,
        "flags": flags,
        "stats": {
            "vol_percentile": float(last.vol_pct), "trend_t": float(last.trend_t),
            "vol_ratio_short_long": float(last.vol_ratio), "return_robust_z": float(last.ret_z),
        },
        "liquidity": liquidity,
    }


def liquidity_state(current_spread_bps: float, current_depth: float, hist_spreads: list[float], hist_depths: list[float]) -> dict[str, Any]:
    if len(hist_spreads) < 20:
        return {"deteriorated": None, "reason": f"only {len(hist_spreads)} recorded book snapshots (need 20)"}
    ms, md = float(np.median(hist_spreads)), float(np.median(hist_depths))
    det = current_spread_bps > 2 * ms or (md > 0 and current_depth < 0.5 * md)
    return {
        "deteriorated": bool(det), "spread_vs_median": current_spread_bps / ms if ms else None,
        "depth_vs_median": current_depth / md if md else None, "n_snapshots": len(hist_spreads),
    }
