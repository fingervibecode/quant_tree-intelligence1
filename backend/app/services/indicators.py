"""Technical indicators (pure pandas, no look-ahead: every value at t uses data up to and including t)."""

from __future__ import annotations

import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """Wilder's RSI."""
    d = close.diff()
    gain = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = gain / loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.where(loss != 0, 100.0).where(gain.notna())


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = ema(close, fast) - ema(close, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return pd.DataFrame({"macd": line, "signal": sig, "hist": line - sig})


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    m = sma(close, n)
    sd = close.rolling(n, min_periods=n).std(ddof=0)
    return pd.DataFrame({"mid": m, "upper": m + k * sd, "lower": m - k * sd, "pct_b": (close - (m - k * sd)) / (2 * k * sd)})


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def log_returns(close: pd.Series) -> pd.Series:
    return np.log(close).diff()


def realized_vol(close: pd.Series, n: int, periods_per_year: float) -> pd.Series:
    """Annualized close-to-close volatility."""
    return log_returns(close).rolling(n, min_periods=n).std() * np.sqrt(periods_per_year)


def relative_volume(volume: pd.Series, n: int = 20) -> pd.Series:
    return volume / volume.rolling(n, min_periods=n).mean().shift(1)


def momentum(close: pd.Series, n: int) -> pd.Series:
    return close / close.shift(n) - 1


def full_panel(df: pd.DataFrame, periods_per_year: float) -> pd.DataFrame:
    c = df["close"]
    out = pd.DataFrame(index=df.index)
    out["rsi14"] = rsi(c)
    m = macd(c)
    out[["macd", "macd_signal", "macd_hist"]] = m.values
    for n in (20, 50, 200):
        out[f"sma{n}"] = sma(c, n)
    for n in (9, 21, 50):
        out[f"ema{n}"] = ema(c, n)
    b = bollinger(c)
    out[["bb_mid", "bb_upper", "bb_lower", "bb_pct_b"]] = b.values
    out["atr14"] = atr(df)
    out["rel_volume"] = relative_volume(df["volume"])
    out["mom10"] = momentum(c, 10)
    out["hv20"] = realized_vol(c, 20, periods_per_year)
    return out


def summarize_signals(df: pd.DataFrame, panel: pd.DataFrame) -> dict[str, object]:
    """Descriptive state of indicators at the last bar (descriptive only, not a recommendation)."""
    last = panel.iloc[-1]
    c = float(df["close"].iloc[-1])
    def f(x: object) -> float | None:
        try:
            v = float(x)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None
        return None if np.isnan(v) else v
    r = f(last["rsi14"])
    return {
        "close": c,
        "rsi14": r,
        "rsi_state": None if r is None else "overbought(>70)" if r > 70 else "oversold(<30)" if r < 30 else "neutral",
        "macd_hist": f(last["macd_hist"]),
        "above_sma50": None if f(last["sma50"]) is None else c > float(last["sma50"]),
        "above_sma200": None if f(last["sma200"]) is None else c > float(last["sma200"]),
        "bb_pct_b": f(last["bb_pct_b"]),
        "atr14": f(last["atr14"]),
        "rel_volume": f(last["rel_volume"]),
        "hv20": f(last["hv20"]),
        "mom10": f(last["mom10"]),
    }
