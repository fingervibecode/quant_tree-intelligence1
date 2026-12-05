"""Feature engineering for the hourly settlement research contract.

Research target: for each UTC hour window [H, H+1h), the reference price is the window's opening price.
At each 5-minute decision time t inside the window we ask: will the price at window close be ABOVE the
reference? (P(UP)); P(DOWN) = 1 - P(UP). Exact ties are dropped.

All features at t use only bars that closed at or before t (no look-ahead). Order-book imbalance and spread
are not available historically from free providers; they are recorded live (book_snapshots) and reported
alongside predictions, and are excluded from training until enough history exists (documented limitation).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.services.regime import REGIMES, regime_frame

BAR_MIN = 5
WINDOW_MIN = 60
FEATURES = [
    "dist_ref", "z_dist", "tau_min", "vol_1h", "vol_1d", "vol_ratio", "mom_5m", "mom_15m", "mom_1h",
    "rel_volume", "bar_range", "vol_pct", "trend_t", "hour_sin", "hour_cos",
] + [f"regime_{r}" for r in REGIMES]


def build_frame(c5: pd.DataFrame, window_min: int = WINDOW_MIN, with_target: bool = True) -> pd.DataFrame:
    """c5: 5m OHLCV indexed by bar open time (UTC). Returns one row per decision time."""
    df = c5.copy().sort_index()
    df = df[~df.index.duplicated()]
    close = df["close"]
    r = np.log(close).diff()
    reg = regime_frame(close)
    out = pd.DataFrame(index=df.index)
    decision_time = df.index + pd.Timedelta(minutes=BAR_MIN)  # bar close
    out["decision_time"] = decision_time
    win_start = decision_time.floor(f"{window_min}min")
    # A decision exactly on the boundary belongs to the next window as its (uninformative) first look: skip it.
    out["window_start"] = win_start
    out["window_end"] = win_start + pd.Timedelta(minutes=window_min)
    # Reference = open price of the window = open of the bar starting at window_start.
    open_by_ts = df["open"]
    out["ref"] = open_by_ts.reindex(win_start).to_numpy()
    out["price"] = close.to_numpy()
    out["tau_min"] = (out["window_end"] - decision_time).dt.total_seconds().to_numpy() / 60
    out["dist_ref"] = np.log(out["price"] / out["ref"])
    out["vol_1h"] = r.rolling(12, min_periods=12).std()
    out["vol_1d"] = r.rolling(288, min_periods=144).std()
    out["vol_ratio"] = out["vol_1h"] / out["vol_1d"]
    tau_bars = out["tau_min"] / BAR_MIN
    out["z_dist"] = out["dist_ref"] / (out["vol_1d"] * np.sqrt(tau_bars.clip(lower=1e-9)))
    out["mom_5m"] = r
    out["mom_15m"] = np.log(close / close.shift(3))
    out["mom_1h"] = np.log(close / close.shift(12))
    out["rel_volume"] = df["volume"] / df["volume"].rolling(288, min_periods=144).mean().shift(1)
    out["bar_range"] = (df["high"] - df["low"]) / close
    out["vol_pct"] = reg["vol_pct"]
    out["trend_t"] = reg["trend_t"]
    out["regime"] = reg["regime"]
    hours = decision_time.hour + decision_time.minute / 60
    out["hour_sin"] = np.sin(2 * np.pi * hours / 24)
    out["hour_cos"] = np.cos(2 * np.pi * hours / 24)
    for name in REGIMES:
        out[f"regime_{name}"] = (out["regime"] == name).astype(float)
    out = out[(out["tau_min"] > 0) & (out["tau_min"] < window_min)]
    if with_target:
        # Settlement price = close of the last bar inside the window (bar opening at window_end - 5m).
        last_bar = out["window_end"] - pd.Timedelta(minutes=BAR_MIN)
        settle = close.reindex(last_bar).to_numpy()
        out["settle_price"] = settle
        out["y"] = np.where(settle > out["ref"], 1.0, np.where(settle < out["ref"], 0.0, np.nan))
        out = out.dropna(subset=["y"])
    out = out.dropna(subset=[f for f in FEATURES if f != "regime"] + ["ref"])
    return out


def statistical_p_up(z_dist: np.ndarray) -> np.ndarray:
    """Driftless random-walk baseline: P(S_T > ref) = Phi(ln(S/ref) / (sigma * sqrt(tau)))."""
    from scipy.stats import norm

    return np.asarray(norm.cdf(z_dist))


def p_above_strike(price: float, strike: float, sigma_per_bar: float, tau_min: float) -> float:
    """Same baseline for an arbitrary strike (used for external research contracts)."""
    from scipy.stats import norm

    if tau_min <= 0:
        return 1.0 if price > strike else 0.0
    z = np.log(price / strike) / (sigma_per_bar * np.sqrt(tau_min / BAR_MIN))
    return float(norm.cdf(z))
