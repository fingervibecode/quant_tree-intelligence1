"""Causal feature arrays for the strategy research engine.

Every array value at index i uses only bars 0..i (swing pivots are confirmed k bars after they form), so a signal at
bar i can be traded at the open of bar i+1 without look-ahead. Short setups are evaluated on a *mirrored* series
(o, h, l, c) -> (-o, -l, -h, -c): every bullish rule then reads as its exact bearish counterpart, so long and short
rules are guaranteed to be symmetric. Prices in mirrored features are negative; text uses absolute values."""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.services import indicators as ind

INTRADAY = {"5m", "15m", "30m", "1h", "4h"}


def mirror(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"open": -df["open"], "high": -df["low"], "low": -df["high"], "close": -df["close"],
                         "volume": df["volume"]}, index=df.index)


def adx(df: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    h, lo, c = df["high"], df["low"], df["close"]
    up, dn = h.diff(), -lo.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = pd.concat([h - lo, (h - c.shift()).abs(), (lo - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / n, adjust=False).mean()
    pdi = 100 * pd.Series(plus_dm, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / atr
    mdi = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return pd.DataFrame({"adx": dx.ewm(alpha=1 / n, adjust=False).mean(), "pdi": pdi, "mdi": mdi})


def session_keys(idx: pd.DatetimeIndex, asset_class: str) -> np.ndarray:
    """Trading-day key per bar: New York date for exchange-traded assets, UTC date for 24h crypto."""
    if asset_class == "crypto":
        return np.asarray(idx.tz_convert("UTC").date)
    return np.asarray(idx.tz_convert("America/New_York").date)


class Feats:
    def __init__(self, df: pd.DataFrame, tf: str, asset_class: str, bench: pd.Series | None = None, k: int = 3):
        self.df, self.tf, self.asset_class = df, tf, asset_class
        self.idx = df.index
        o, h, lo, c, v = (df[x].astype(float) for x in ("open", "high", "low", "close", "volume"))
        self.n = len(df)
        self.o, self.h, self.l, self.c, self.v = (s.to_numpy() for s in (o, h, lo, c, v))
        self.atr = ind.atr(df, 14).bfill().to_numpy()
        self.sma = {n: ind.sma(c, n).to_numpy() for n in (5, 10, 20, 50, 100, 200)}
        self.ema = {n: ind.ema(c, n).to_numpy() for n in (9, 12, 21, 26, 50, 100)}
        self.rsi14 = ind.rsi(c, 14).to_numpy()
        self.rsi2 = ind.rsi(c, 2).to_numpy()
        m = ind.macd(c)
        self.macd, self.macd_sig, self.macd_hist = (m.iloc[:, j].to_numpy() for j in range(3))
        bb = ind.bollinger(c, 20, 2.0)
        self.bb_mid, self.bb_up, self.bb_lo = bb["mid"].to_numpy(), bb["upper"].to_numpy(), bb["lower"].to_numpy()
        self.bb_w = (self.bb_up - self.bb_lo) / np.where(self.atr > 0, self.atr, np.nan)  # width in ATR (mirror-safe)
        self.bb_w_pct = pd.Series(self.bb_w).rolling(120, min_periods=60).rank(pct=True).to_numpy()
        a = adx(df)
        self.adx, self.pdi, self.mdi = a["adx"].to_numpy(), a["pdi"].to_numpy(), a["mdi"].to_numpy()
        avg_v = v.rolling(20, min_periods=10).mean().shift(1)
        self.rvol = (v / avg_v.replace(0, np.nan)).to_numpy()
        self.hh20 = h.rolling(20).max().shift(1).to_numpy()
        self.ll20 = lo.rolling(20).min().shift(1).to_numpy()
        self.ll10 = lo.rolling(10).min().shift(1).to_numpy()
        std20 = c.rolling(20).std()
        self.z20 = ((c - ind.sma(c, 20)) / std20.replace(0, np.nan)).to_numpy()
        self.mom10 = (c - c.shift(10)).to_numpy() / np.where(self.atr > 0, self.atr, np.nan)  # ATR units
        self.mom20 = (c - c.shift(20)).to_numpy() / np.where(self.atr > 0, self.atr, np.nan)
        self.tr = pd.concat([h - lo, (h - c.shift()).abs(), (lo - c.shift()).abs()], axis=1).max(axis=1).to_numpy()
        self.atr_pct = pd.Series(self.atr / np.abs(self.c)).rolling(250, min_periods=60).rank(pct=True).to_numpy()
        self.intraday = tf in INTRADAY
        tp = (h + lo + c) / 3
        if self.intraday:
            keys = session_keys(self.idx, asset_class)
            g = pd.Series(keys, index=df.index)
            pv = (tp * v).groupby(g.values).cumsum()
            vv = v.groupby(g.values).cumsum().replace(0, np.nan)
            self.vwap = (pv / vv).to_numpy()
            self.session = keys
            self._sessions(keys)
        else:
            self.vwap = ((tp * v).rolling(20).sum() / v.rolling(20).sum().replace(0, np.nan)).to_numpy()
            self.session = None  # type: ignore[assignment]
            self.bar_in_session = np.zeros(self.n, int)
            self.session_end = np.zeros(self.n, bool)
            self.prev_day_high = np.r_[np.nan, self.h[:-1]]
            self.prev_day_low = np.r_[np.nan, self.l[:-1]]
            self.or_high = self.or_low = np.full(self.n, np.nan)
        self._pivots(k)
        self._fvg()
        self._order_blocks()
        self.rs = None
        if bench is not None:
            b = bench.reindex(df.index).ffill()
            lr = np.log(np.abs(c)) - np.log(b.astype(float))  # relative strength as log ratio
            if (c < 0).any():
                lr = -lr  # mirrored series: weaker relative strength becomes "stronger"
            self.rs = lr.to_numpy()
            self.rs_sma = lr.rolling(50, min_periods=30).mean().to_numpy()

    # ------------------------------------------------------------------ sessions
    def _sessions(self, keys: np.ndarray) -> None:
        n = self.n
        self.bar_in_session = np.zeros(n, int)
        self.session_end = np.zeros(n, bool)
        self.prev_day_high = np.full(n, np.nan)
        self.prev_day_low = np.full(n, np.nan)
        self.or_high = np.full(n, np.nan)
        self.or_low = np.full(n, np.nan)
        or_bars = {"5m": 6, "15m": 2, "30m": 1, "1h": 1, "4h": 1}.get(self.tf, 1)
        start = 0
        prev_hi = prev_lo = np.nan
        for i in range(1, n + 1):
            if i == n or keys[i] != keys[start]:
                seg = slice(start, i)
                self.bar_in_session[seg] = np.arange(i - start)
                self.session_end[i - 1] = True
                self.prev_day_high[seg] = prev_hi
                self.prev_day_low[seg] = prev_lo
                if i - start > or_bars:
                    orh, orl = self.h[start:start + or_bars].max(), self.l[start:start + or_bars].min()
                    self.or_high[start + or_bars:i] = orh  # known only once the opening range is complete
                    self.or_low[start + or_bars:i] = orl
                prev_hi, prev_lo = self.h[seg].max(), self.l[seg].min()
                start = i

    # ------------------------------------------------------------------ structure
    def _pivots(self, k: int) -> None:
        """Swing highs/lows confirmed k bars later; arrays hold the latest two confirmed pivots known at each bar."""
        n, h, lo = self.n, self.h, self.l
        self.sh1 = np.full(n, np.nan)
        self.sh2 = np.full(n, np.nan)
        self.sl1 = np.full(n, np.nan)
        self.sl2 = np.full(n, np.nan)
        self.sh1_i = np.full(n, -1)
        self.sl1_i = np.full(n, -1)
        a1 = a2 = b1 = b2 = np.nan
        ai = bi = -1
        for i in range(n):
            j = i - k
            if j >= k:
                w = slice(j - k, j + k + 1)
                if h[j] == h[w].max():
                    a2, a1, ai = a1, h[j], j
                if lo[j] == lo[w].min():
                    b2, b1, bi = b1, lo[j], j
            self.sh1[i], self.sh2[i], self.sl1[i], self.sl2[i] = a1, a2, b1, b2
            self.sh1_i[i], self.sl1_i[i] = ai, bi
        self.struct_bull = (self.sh1 > self.sh2) & (self.sl1 > self.sl2)
        self.struct_bear = (self.sh1 < self.sh2) & (self.sl1 < self.sl2)

    def _fvg(self) -> None:
        """Most recent unfilled bullish fair value gap (bar i-2 high < bar i low) known at each bar."""
        n = self.n
        self.fvg_top = np.full(n, np.nan)
        self.fvg_bot = np.full(n, np.nan)
        self.fvg_age = np.full(n, 9999)
        top = bot = np.nan
        born = -1
        for i in range(n):
            if not np.isnan(bot) and self.l[i] < bot:  # fully filled -> gone
                top = bot = np.nan
            if i >= 2 and self.l[i] > self.h[i - 2] and (self.l[i] - self.h[i - 2]) > 0.25 * self.atr[i]:
                top, bot, born = self.l[i], self.h[i - 2], i
            if not np.isnan(top) and i > born:
                self.fvg_top[i], self.fvg_bot[i], self.fvg_age[i] = top, bot, i - born

    def _order_blocks(self) -> None:
        """Bullish order block: last bearish candle before a displacement bar (range > 2 ATR, close above that
        candle's high). Active until price closes below it; 'tested' once price trades back into it."""
        n = self.n
        self.ob_hi = np.full(n, np.nan)
        self.ob_lo = np.full(n, np.nan)
        self.ob_age = np.full(n, 9999)
        hi = lo_ = np.nan
        born = -1
        last_bear = -1
        for i in range(n):
            if not np.isnan(lo_) and self.c[i] < lo_:
                hi = lo_ = np.nan
            if last_bear >= 0 and (self.h[i] - self.l[i]) > 2 * self.atr[i] and self.c[i] > self.h[last_bear] \
                    and self.c[i] > self.o[i] and i - last_bear <= 3:
                hi, lo_, born = self.h[last_bear], self.l[last_bear], i
            if self.c[i] < self.o[i]:
                last_bear = i
            if not np.isnan(hi) and i > born:
                self.ob_hi[i], self.ob_lo[i], self.ob_age[i] = hi, lo_, i - born

    # ------------------------------------------------------------------ helpers
    def cross_up(self, a: np.ndarray, b: np.ndarray | float) -> np.ndarray:
        b_arr: np.ndarray = np.full(self.n, b) if np.isscalar(b) else np.asarray(b)
        prev_a, prev_b = np.r_[np.nan, a[:-1]], np.r_[np.nan, b_arr[:-1]]
        with np.errstate(invalid="ignore"):
            return (a > b_arr) & (prev_a <= prev_b)

    def recent(self, x: np.ndarray, bars: int) -> np.ndarray:
        """True if x was true on any of the last `bars` bars (including this one)."""
        s = pd.Series(x.astype(float)).rolling(bars, min_periods=1).max().to_numpy()
        return s > 0


def gt(a: np.ndarray, b: np.ndarray | float) -> np.ndarray:
    with np.errstate(invalid="ignore"):
        return np.asarray(a > b) & ~np.isnan(a) & ~np.isnan(np.asarray(b, dtype=float))


def lt(a: np.ndarray, b: np.ndarray | float) -> np.ndarray:
    with np.errstate(invalid="ignore"):
        return np.asarray(a < b) & ~np.isnan(a) & ~np.isnan(np.asarray(b, dtype=float))
