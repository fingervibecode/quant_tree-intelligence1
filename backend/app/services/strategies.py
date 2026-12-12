"""Strategy library: explicit, testable rules for 23 strategies, a costed bar-by-bar simulator, performance metrics
and walk-forward validation.

Rules are expressed as named conditions (setup + trigger). An entry signal at bar i requires every condition at i and
is filled at the OPEN of bar i+1 with slippage and fees. Exits: protective stop and target in ATR multiples set at
entry (if a bar touches both, the stop is assumed first - conservative), a rule-based exit signal (filled at the next
open), the end of the session for intraday-only tactics, or a time limit. Short setups are the mirror image of the
long rules (see strategy_features.mirror)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from app.services.strategy_features import Feats, gt, lt, mirror

VERSION = "1.0"


@dataclass
class Cond:
    name: str
    arr: np.ndarray
    kind: str  # setup | trigger
    text: Callable[[int], str]


@dataclass
class Rules:
    conds: list[Cond]
    exit: np.ndarray | None = None


@dataclass
class Strategy:
    key: str
    name: str
    category: str
    build: Callable[[Feats, dict[str, Any]], Rules]
    variants: list[dict[str, Any]]
    stop_atr: float
    target_atr: float | None
    max_bars: int
    what: str
    why: str
    fails: str
    recognize: str
    confirm: str
    entry: str
    exit_text: str
    sides: tuple[str, ...] = ("long", "short")
    intraday_only: bool = False
    needs_bench: bool = False
    session_exit: bool = False
    timeframes: tuple[str, ...] = ("1d", "1h", "15m")
    version: str = VERSION
    params_doc: str = ""
    tags: list[str] = field(default_factory=list)


def jsonable(o: Any) -> Any:
    """Plain JSON types only: numpy scalars converted, NaN/inf -> None."""
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, list | tuple):
        return [jsonable(v) for v in o]
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, float | np.floating):
        x = float(o)
        return x if np.isfinite(x) else None
    return o


def P(x: float) -> str:
    return f"{abs(x):.2f}" if np.isfinite(x) else "n/a"


# ====================================================================== builders (long rules; shorts are mirrored)
def b_ma_cross(f: Feats, p: dict[str, Any]) -> Rules:
    fa, sl = f.sma[p["fast"]], f.sma[p["slow"]]
    return Rules([
        Cond(f"Price {{above}} the {p['slow']}-bar average", gt(f.c, sl), "setup", lambda i: f"close {P(f.c[i])} vs SMA{p['slow']} {P(sl[i])}"),
        Cond(f"SMA{p['fast']} crosses {{above}} SMA{p['slow']}", f.cross_up(fa, sl), "trigger", lambda i: f"SMA{p['fast']} {P(fa[i])} vs SMA{p['slow']} {P(sl[i])}"),
    ], exit=f.cross_up(sl, fa))


def b_ema_trend(f: Feats, p: dict[str, Any]) -> Rules:
    e1, e2, e3 = f.ema[p["e1"]], f.ema[p["e2"]], f.ema[p["e3"]]
    stacked = gt(e1, e2) & gt(e2, e3)
    return Rules([
        Cond(f"EMAs stacked {{bullish}} (EMA{p['e1']} {{>}} EMA{p['e2']} {{>}} EMA{p['e3']})", stacked, "setup",
             lambda i: f"EMA{p['e1']} {P(e1[i])} / EMA{p['e2']} {P(e2[i])} / EMA{p['e3']} {P(e3[i])}"),
        Cond(f"Close back {{above}} EMA{p['e1']} after a dip to it", f.cross_up(f.c, e1) & gt(f.c, e2), "trigger",
             lambda i: f"close {P(f.c[i])} vs EMA{p['e1']} {P(e1[i])}"),
    ], exit=lt(f.c, e3))


def b_adx(f: Feats, p: dict[str, Any]) -> Rules:
    rising = gt(f.adx, np.r_[np.full(3, np.nan), f.adx[:-3]])
    return Rules([
        Cond(f"ADX {{>}} {p['level']} and rising (strong trend)", gt(f.adx, p["level"]) & rising, "setup", lambda i: f"ADX {f.adx[i]:.1f}"),
        Cond("+DI {above} -DI (buyers dominate)", gt(f.pdi, f.mdi), "setup", lambda i: f"+DI {f.pdi[i]:.1f} vs -DI {f.mdi[i]:.1f}"),
        Cond("Close breaks the 20-bar {high}", gt(f.c, f.hh20), "trigger", lambda i: f"close {P(f.c[i])} vs 20-bar {{high}} {P(f.hh20[i])}"),
    ], exit=gt(f.mdi, f.pdi) | lt(f.adx, 20))


def b_pullback(f: Feats, p: dict[str, Any]) -> Rules:
    e = f.ema[p["ema"]]
    touched = f.recent(f.l <= e * 1.0 + 0.1 * f.atr, 3)
    return Rules([
        Cond("Uptrend: price {above} SMA50 and SMA50 {above} SMA200", gt(f.c, f.sma[50]) & gt(f.sma[50], f.sma[200]), "setup",
             lambda i: f"close {P(f.c[i])}, SMA50 {P(f.sma[50][i])}, SMA200 {P(f.sma[200][i])}"),
        Cond(f"Pullback reached EMA{p['ema']} in the last 3 bars", touched, "setup", lambda i: f"EMA{p['ema']} {P(e[i])}, low {P(f.l[i])}"),
        Cond("Momentum reset: RSI14 dipped {below} 50", f.recent(lt(f.rsi14, 50), 3), "setup", lambda i: f"RSI14 {f.rsi14[i]:.1f}"),
        Cond("Confirmation: close {above} the previous bar's {high}", gt(f.c, np.r_[np.nan, f.h[:-1]]) & gt(f.c, e), "trigger",
             lambda i: f"close {P(f.c[i])} vs previous {{high}} {P(f.h[i - 1])}"),
    ])


def b_rsi_mom(f: Feats, p: dict[str, Any]) -> Rules:
    return Rules([
        Cond("Price {above} SMA50 (trend filter)", gt(f.c, f.sma[50]), "setup", lambda i: f"close {P(f.c[i])} vs SMA50 {P(f.sma[50][i])}"),
        Cond(f"RSI14 crosses {{above}} {p['level']}", f.cross_up(f.rsi14, p["level"]), "trigger", lambda i: f"RSI14 {f.rsi14[i]:.1f}"),
    ], exit=lt(f.rsi14, 100 - p["level"]))


def b_macd(f: Feats, p: dict[str, Any]) -> Rules:
    conds = [Cond("Price {above} SMA50", gt(f.c, f.sma[50]), "setup", lambda i: f"close {P(f.c[i])} vs SMA50 {P(f.sma[50][i])}"),
             Cond("MACD crosses {above} its signal line", f.cross_up(f.macd, f.macd_sig), "trigger", lambda i: f"MACD hist {f.macd_hist[i]:+.3f}")]
    if p.get("zero"):
        conds.insert(1, Cond("MACD line {above} zero", gt(f.macd, 0), "setup", lambda i: f"MACD {f.macd[i]:+.3f}"))
    return Rules(conds, exit=lt(f.macd_hist, 0))


def b_mom_breakout(f: Feats, p: dict[str, Any]) -> Rules:
    return Rules([
        Cond("Price {above} SMA50", gt(f.c, f.sma[50]), "setup", lambda i: f"close {P(f.c[i])} vs SMA50 {P(f.sma[50][i])}"),
        Cond(f"10-bar momentum {{>}} {p['mom']} ATR", gt(f.mom10, p["mom"]), "setup", lambda i: f"10-bar move {f.mom10[i]:+.1f} ATR"),
        Cond("Close breaks the 20-bar {high}", gt(f.c, f.hh20), "trigger", lambda i: f"close {P(f.c[i])} vs 20-bar {{high}} {P(f.hh20[i])}"),
    ], exit=lt(f.c, f.ll10))


def b_rel_strength(f: Feats, p: dict[str, Any]) -> Rules:
    if f.rs is None:
        z = np.zeros(f.n, bool)
        return Rules([Cond("Benchmark data", z, "setup", lambda i: "no benchmark")])
    return Rules([
        Cond("Price {above} SMA50", gt(f.c, f.sma[50]), "setup", lambda i: f"close {P(f.c[i])} vs SMA50 {P(f.sma[50][i])}"),
        Cond("Relative strength vs benchmark crosses {above} its 50-bar average", f.cross_up(f.rs, f.rs_sma), "trigger",
             lambda i: f"RS {f.rs[i]:+.3f} vs avg {f.rs_sma[i]:+.3f}"),  # type: ignore[index]
    ], exit=lt(f.rs, f.rs_sma))


def b_rsi_rev(f: Feats, p: dict[str, Any]) -> Rules:
    return Rules([
        Cond("Long-term uptrend: price {above} SMA200", gt(f.c, f.sma[200]), "setup", lambda i: f"close {P(f.c[i])} vs SMA200 {P(f.sma[200][i])}"),
        Cond(f"Short-term oversold: RSI2 {{<}} {p['lvl']}", lt(f.rsi2, p["lvl"]), "trigger", lambda i: f"RSI2 {f.rsi2[i]:.1f}"),
    ], exit=gt(f.c, f.sma[5]))


def b_bb_rev(f: Feats, p: dict[str, Any]) -> Rules:
    prev_below = np.r_[False, lt(f.c[:-1], f.bb_lo[:-1])]
    return Rules([
        Cond(f"Range conditions: ADX {{<}} {p['adx']}", lt(f.adx, p["adx"]), "setup", lambda i: f"ADX {f.adx[i]:.1f}"),
        Cond("Previous close was outside the {lower} Bollinger band", prev_below, "setup", lambda i: f"{{lower}} band {P(f.bb_lo[i])}"),
        Cond("Close back inside the band", gt(f.c, f.bb_lo), "trigger", lambda i: f"close {P(f.c[i])} vs {{lower}} band {P(f.bb_lo[i])}"),
    ], exit=gt(f.c, f.bb_mid))


def b_vwap_rev(f: Feats, p: dict[str, Any]) -> Rules:
    return Rules([
        Cond("No strong trend: ADX {<} 25", lt(f.adx, 25), "setup", lambda i: f"ADX {f.adx[i]:.1f}"),
        Cond(f"Price stretched {p['k']} ATR {{below}} VWAP", lt(f.c, f.vwap - p["k"] * f.atr), "setup",
             lambda i: f"close {P(f.c[i])} vs VWAP {P(f.vwap[i])} ({(f.c[i] - f.vwap[i]) / f.atr[i]:+.1f} ATR)"),
        Cond("Reversal candle (close {above} open)", gt(f.c, f.o), "trigger", lambda i: f"open {P(f.o[i])} close {P(f.c[i])}"),
    ], exit=gt(f.c, f.vwap))


def b_overext(f: Feats, p: dict[str, Any]) -> Rules:
    return Rules([
        Cond(f"Overextended: {p['z']} std-devs {{below}} the 20-bar average", lt(f.z20, -p["z"]) | f.recent(lt(f.z20, -p["z"]), 2), "setup",
             lambda i: f"z-score {f.z20[i]:+.2f}"),
        Cond("Reversal: close {above} the previous bar's {high}", gt(f.c, np.r_[np.nan, f.h[:-1]]), "trigger",
             lambda i: f"close {P(f.c[i])} vs previous {{high}} {P(f.h[i - 1])}"),
    ], exit=gt(f.c, f.sma[20]))


def b_orb(f: Feats, p: dict[str, Any]) -> Rules:
    early = (f.bar_in_session >= 1) & (f.bar_in_session <= p["window"])
    first = f.cross_up(f.c, f.or_high)
    return Rules([
        Cond("Opening range complete; still early in the session", early & ~np.isnan(f.or_high), "setup",
             lambda i: f"opening range {P(f.or_low[i])}-{P(f.or_high[i])}"),
        Cond("Price {above} session VWAP", gt(f.c, f.vwap), "setup", lambda i: f"VWAP {P(f.vwap[i])}"),
        Cond("Close breaks the opening-range {high}", first, "trigger", lambda i: f"close {P(f.c[i])} vs OR {{high}} {P(f.or_high[i])}"),
    ])


def b_pdh(f: Feats, p: dict[str, Any]) -> Rules:
    return Rules([
        Cond("Price {above} session VWAP", gt(f.c, f.vwap), "setup", lambda i: f"VWAP {P(f.vwap[i])}"),
        Cond("Close breaks the previous day's {high}", f.cross_up(f.c, f.prev_day_high), "trigger",
             lambda i: f"close {P(f.c[i])} vs previous-day {{high}} {P(f.prev_day_high[i])}"),
    ])


def b_sr(f: Feats, p: dict[str, Any]) -> Rules:
    held = (np.arange(f.n) - f.sh1_i) >= p["held"]
    lvl = f.sh1 + 0.1 * f.atr
    return Rules([
        Cond(f"Resistance: last swing {{high}} held for {p['held']}+ bars", held & ~np.isnan(f.sh1), "setup", lambda i: f"level {P(f.sh1[i])}"),
        Cond("Close breaks the resistance by 0.1 ATR", f.cross_up(f.c, lvl), "trigger", lambda i: f"close {P(f.c[i])} vs {P(lvl[i])}"),
    ])


def b_vol_breakout(f: Feats, p: dict[str, Any]) -> Rules:
    return Rules([
        Cond("Price {above} SMA50", gt(f.c, f.sma[50]), "setup", lambda i: f"close {P(f.c[i])} vs SMA50 {P(f.sma[50][i])}"),
        Cond("Close breaks the 20-bar {high}", gt(f.c, f.hh20), "trigger", lambda i: f"close {P(f.c[i])} vs 20-bar {{high}} {P(f.hh20[i])}"),
        Cond(f"Volume {p['rvol']}x+ the 20-bar average", gt(f.rvol, p["rvol"]), "trigger", lambda i: f"relative volume {f.rvol[i]:.2f}x"),
    ], exit=lt(f.c, f.ll10))


def b_vol_exp(f: Feats, p: dict[str, Any]) -> Rules:
    return Rules([
        Cond("Bollinger squeeze in the last 5 bars (width in lowest 20%)", f.recent(lt(f.bb_w_pct, 0.2), 5), "setup",
             lambda i: f"band-width percentile {f.bb_w_pct[i]:.2f}"),
        Cond("Close {above} the {upper} band", gt(f.c, f.bb_up), "trigger", lambda i: f"close {P(f.c[i])} vs band {P(f.bb_up[i])}"),
        Cond(f"Expansion bar: range {{>}} {p['tr']} ATR", gt(f.tr, p["tr"] * np.r_[np.nan, f.atr[:-1]]), "trigger",
             lambda i: f"true range {f.tr[i] / f.atr[i - 1]:.1f} ATR"),
    ], exit=lt(f.c, f.bb_mid))


def b_sweep(f: Feats, p: dict[str, Any]) -> Rules:
    return Rules([
        Cond("Swept the 20-bar {low} (stops below were taken)", lt(f.l, f.ll20), "setup", lambda i: f"{{low}} {P(f.l[i])} vs 20-bar {{low}} {P(f.ll20[i])}"),
        Cond("Closed back {above} the swept level", gt(f.c, f.ll20), "trigger", lambda i: f"close {P(f.c[i])} vs level {P(f.ll20[i])}"),
        Cond("Bullish rejection candle (close in the {upper} half)", gt(f.c, (f.h + f.l) / 2), "trigger", lambda i: f"close {P(f.c[i])} in range {P(f.l[i])}-{P(f.h[i])}"),
    ])


def b_fvg(f: Feats, p: dict[str, Any]) -> Rules:
    fresh = f.fvg_age <= p["age"]
    tap = lt(f.l, f.fvg_top + 0.01 * f.atr) & gt(f.c, f.fvg_bot)
    return Rules([
        Cond("Trend filter: price {above} SMA50", gt(f.c, f.sma[50]), "setup", lambda i: f"SMA50 {P(f.sma[50][i])}"),
        Cond(f"Unfilled bullish fair value gap formed in the last {p['age']} bars", fresh & ~np.isnan(f.fvg_top), "setup",
             lambda i: f"gap {P(f.fvg_bot[i])}-{P(f.fvg_top[i])}"),
        Cond("Price retraced into the gap and closed {above} its bottom", tap, "trigger", lambda i: f"{{low}} {P(f.l[i])}, close {P(f.c[i])}"),
        Cond("Bullish reaction candle", gt(f.c, f.o), "trigger", lambda i: f"open {P(f.o[i])} close {P(f.c[i])}"),
    ])


def b_ob(f: Feats, p: dict[str, Any]) -> Rules:
    fresh = f.ob_age <= p["age"]
    tap = lt(f.l, f.ob_hi) & gt(f.c, f.ob_lo)
    return Rules([
        Cond(f"Active bullish order block from the last {p['age']} bars", fresh & ~np.isnan(f.ob_hi), "setup",
             lambda i: f"block {P(f.ob_lo[i])}-{P(f.ob_hi[i])}"),
        Cond("Price returned into the block and held", tap, "trigger", lambda i: f"{{low}} {P(f.l[i])}, close {P(f.c[i])}"),
        Cond("Bullish reaction candle", gt(f.c, f.o), "trigger", lambda i: f"open {P(f.o[i])} close {P(f.c[i])}"),
    ])


def b_bos(f: Feats, p: dict[str, Any]) -> Rules:
    return Rules([
        Cond("Bullish structure: higher highs and higher lows", f.struct_bull, "setup", lambda i: f"swing {{highs}} {P(f.sh2[i])}->{P(f.sh1[i])}, {{lows}} {P(f.sl2[i])}->{P(f.sl1[i])}"),
        Cond("Close breaks the last swing {high} (BOS)", f.cross_up(f.c, f.sh1), "trigger", lambda i: f"close {P(f.c[i])} vs swing {{high}} {P(f.sh1[i])}"),
    ], exit=lt(f.c, f.sl1))


def b_choch(f: Feats, p: dict[str, Any]) -> Rules:
    return Rules([
        Cond("Prior bearish structure: lower highs and lower lows", f.recent(f.struct_bear, p["lookback"]), "setup",
             lambda i: f"swing {{highs}} {P(f.sh2[i])}->{P(f.sh1[i])}"),
        Cond("First close {above} the last swing {high} (CHOCH)", f.cross_up(f.c, f.sh1), "trigger", lambda i: f"close {P(f.c[i])} vs swing {{high}} {P(f.sh1[i])}"),
    ], exit=lt(f.c, f.sl1))


def b_flag(f: Feats, p: dict[str, Any]) -> Rules:
    n = f.n
    setup = np.zeros(n, bool)
    hi_arr = np.full(n, np.nan)
    for i in range(30, n):
        a = f.atr[i]
        for fl in range(3, p["flag"] + 1):  # flag length
            pe = i - fl  # pole end
            ps = pe - p["pole"]
            if ps < 0:
                break
            pole = f.c[pe] - f.c[ps]
            if pole < 3 * a:
                continue
            seg_h, seg_l = f.h[pe + 1:i], f.l[pe + 1:i]
            if len(seg_h) < 2:
                continue
            if seg_h.max() - seg_l.min() <= 0.5 * pole and f.c[pe] - seg_l.min() <= 0.5 * pole and seg_h.max() <= f.h[pe] + 0.25 * a:
                setup[i] = True
                hi_arr[i] = seg_h.max()
                break
    return Rules([
        Cond(f"Pole of 3+ ATR in {p['pole']} bars followed by a tight flag", setup, "setup", lambda i: f"flag {{high}} {P(hi_arr[i])}"),
        Cond("Close breaks {above} the flag", gt(f.c, hi_arr), "trigger", lambda i: f"close {P(f.c[i])} vs flag {{high}} {P(hi_arr[i])}"),
    ])


# ====================================================================== the library
def S(**kw: Any) -> Strategy:
    return Strategy(**kw)


LIBRARY: list[Strategy] = [
    S(key="ma_cross", name="Moving Average Crossover", category="Trend following", build=b_ma_cross,
      variants=[{"fast": 20, "slow": 50}, {"fast": 10, "slow": 50}, {"fast": 50, "slow": 200}], stop_atr=3.0, target_atr=None, max_bars=150,
      what="Buys when a faster moving average crosses above a slower one while price is above the slow average.",
      why="Trends persist: crossovers catch the middle of sustained moves and stay in until the trend turns.",
      fails="Sideways markets produce repeated false crossovers (whipsaws); entries are late after sharp reversals.",
      recognize="Price above both averages with the fast average turning up through the slow one.",
      confirm="The crossover bar must close with price above the slow average.",
      entry="Next bar's open after the crossover.", exit_text="Fast average crosses back below the slow one, or a 3 ATR stop."),
    S(key="ema_trend", name="EMA Trend Following", category="Trend following", build=b_ema_trend,
      variants=[{"e1": 9, "e2": 21, "e3": 50}, {"e1": 12, "e2": 26, "e3": 100}], stop_atr=2.5, target_atr=None, max_bars=120,
      what="Trades in the direction of stacked exponential averages after price re-takes the fastest one.",
      why="Stacked EMAs define an orderly trend; re-entries after shallow dips join it at better prices.",
      fails="Late in mature trends and in choppy markets where the EMAs flatten and tangle.",
      recognize="EMA9 > EMA21 > EMA50 and price dips to EMA9/21.",
      confirm="A close back above EMA9.", entry="Next bar's open.", exit_text="Close below the slowest EMA, or a 2.5 ATR stop."),
    S(key="adx_trend", name="ADX Trend Strength", category="Trend following", build=b_adx,
      variants=[{"level": 25}, {"level": 30}], stop_atr=2.5, target_atr=None, max_bars=100,
      what="Enters breakouts only when ADX says a strong, rising trend is under way.",
      why="ADX filters out weak, directionless markets where breakouts usually fail.",
      fails="ADX lags: by the time it is high the move may be late; spikes can reverse quickly.",
      recognize="ADX above 25 and rising with +DI above -DI.", confirm="Close above the 20-bar high.",
      entry="Next bar's open.", exit_text="-DI crosses above +DI or ADX falls below 20, or a 2.5 ATR stop."),
    S(key="trend_pullback", name="Trend Pullback", category="Trend following", build=b_pullback,
      variants=[{"ema": 21}, {"ema": 50}], stop_atr=1.5, target_atr=3.0, max_bars=30,
      what="Buys a dip to a rising average inside an established uptrend once price turns back up.",
      why="Pullbacks offer a tighter stop than breakouts while the larger trend supplies the push.",
      fails="When the pullback is the start of a reversal; in downtrends the filter keeps it out.",
      recognize="Price above SMA50 > SMA200, a dip to the EMA, RSI resetting below 50.",
      confirm="Close above the previous bar's high.", entry="Next bar's open.", exit_text="Target 3 ATR, stop 1.5 ATR, max 30 bars."),
    S(key="rsi_momentum", name="RSI Momentum", category="Momentum", build=b_rsi_mom,
      variants=[{"level": 55}, {"level": 60}], stop_atr=2.0, target_atr=4.0, max_bars=40,
      what="Joins moves when RSI pushes into bullish territory with price above its 50-bar average.",
      why="RSI holding above 50-60 reflects persistent buying pressure.",
      fails="In ranges RSI oscillates around 50 and produces losses on both sides.",
      recognize="RSI rising through 55-60 with price above SMA50.", confirm="The RSI cross on a closed bar.",
      entry="Next bar's open.", exit_text="RSI back below 45 (or 40), target 4 ATR, stop 2 ATR."),
    S(key="macd_momentum", name="MACD Momentum", category="Momentum", build=b_macd,
      variants=[{"zero": False}, {"zero": True}], stop_atr=2.0, target_atr=4.0, max_bars=40,
      what="Buys MACD signal-line crossovers in the direction of the trend.",
      why="MACD crossovers mark a fresh acceleration of momentum.",
      fails="Lags at turning points; many small losses in flat markets.",
      recognize="MACD crossing up through its signal line, price above SMA50.", confirm="The crossover on a closed bar.",
      entry="Next bar's open.", exit_text="MACD histogram turns negative, target 4 ATR, stop 2 ATR."),
    S(key="momentum_breakout", name="Momentum Breakout", category="Momentum", build=b_mom_breakout,
      variants=[{"mom": 1.0}, {"mom": 2.0}], stop_atr=2.0, target_atr=None, max_bars=60,
      what="Buys a break of the 20-bar high when the last 10 bars already show strong momentum.",
      why="Momentum begets momentum: breakouts with prior thrust follow through more often.",
      fails="Exhausted moves and false breakouts near major resistance.",
      recognize="Rising prices (10-bar move > 1-2 ATR) approaching the 20-bar high.", confirm="Close above the 20-bar high.",
      entry="Next bar's open.", exit_text="Close below the 10-bar low, or a 2 ATR stop."),
    S(key="relative_strength", name="Relative Strength", category="Momentum", build=b_rel_strength,
      variants=[{}], stop_atr=2.5, target_atr=None, max_bars=80, sides=("long",), needs_bench=True,
      what="Buys an asset when it starts outperforming its benchmark (SPY for stocks/gold, BTC for other crypto).",
      why="Leadership tends to persist for weeks to months (cross-sectional momentum).",
      fails="Sharp leadership rotations; benchmark crashes drag leaders down too.",
      recognize="The asset/benchmark ratio turning up through its 50-bar average.", confirm="Ratio cross on a closed bar with price above SMA50.",
      entry="Next bar's open.", exit_text="Ratio back below its average, or a 2.5 ATR stop."),
    S(key="rsi_reversion", name="RSI Mean Reversion", category="Mean reversion", build=b_rsi_rev,
      variants=[{"lvl": 10}, {"lvl": 5}, {"lvl": 15}], stop_atr=2.5, target_atr=None, max_bars=10,
      what="Buys short-term oversold dips (2-period RSI) inside a long-term uptrend.",
      why="Short-term extremes in an uptrend often snap back within days.",
      fails="When the long-term trend breaks; in crashes 'oversold' keeps getting more oversold.",
      recognize="Price above SMA200 and RSI2 below 10.", confirm="Only the closing RSI2 reading counts.",
      entry="Next bar's open.", exit_text="Close above the 5-bar average, a 2.5 ATR stop, or 10 bars."),
    S(key="bollinger_reversion", name="Bollinger Band Reversion", category="Mean reversion", build=b_bb_rev,
      variants=[{"adx": 25}, {"adx": 20}], stop_atr=1.5, target_atr=None, max_bars=20,
      what="Buys when price closes back inside the lower Bollinger band in a non-trending market.",
      why="In ranges, excursions outside the bands tend to revert toward the middle band.",
      fails="Trending markets 'walk the band'; the ADX filter tries to avoid them.",
      recognize="ADX low, a close below the lower band.", confirm="The next close back inside the band.",
      entry="Next bar's open.", exit_text="Close at/above the middle band, or a 1.5 ATR stop."),
    S(key="vwap_reversion", name="VWAP Reversion", category="Mean reversion", build=b_vwap_rev,
      variants=[{"k": 1.5}, {"k": 2.0}], stop_atr=1.5, target_atr=None, max_bars=16,
      what="Buys a stretch far below VWAP once a reversal candle appears; targets a return to VWAP.",
      why="VWAP is where most volume traded; stretched prices away from it attract mean-reversion flows.",
      fails="News-driven trend days that keep moving away from VWAP.",
      recognize="Price 1.5-2 ATR below VWAP with ADX below 25.", confirm="A bullish close.",
      entry="Next bar's open.", exit_text="Close back above VWAP, a 1.5 ATR stop, or the time limit. Daily bars use a 20-bar rolling VWAP.",
      timeframes=("1h", "15m", "1d")),
    S(key="overextension_reversal", name="Overextension Reversal", category="Mean reversion", build=b_overext,
      variants=[{"z": 2.5}, {"z": 2.0}], stop_atr=2.0, target_atr=None, max_bars=15,
      what="Fades extreme moves more than 2-2.5 standard deviations from the 20-bar average once price reverses.",
      why="Extreme stretches are often followed by a snap back as forced selling ends.",
      fails="Capitulations that continue; strong news trends.",
      recognize="20-bar z-score below -2.5.", confirm="Close above the previous bar's high.",
      entry="Next bar's open.", exit_text="Close back above the 20-bar average, a 2 ATR stop, or 15 bars."),
    S(key="opening_range_breakout", name="Opening Range Breakout", category="Breakout", build=b_orb,
      variants=[{"window": 6}, {"window": 12}], stop_atr=1.2, target_atr=2.4, max_bars=26, intraday_only=True, session_exit=True,
      timeframes=("15m", "1h"),
      what="Trades the first break of the session's opening range in the direction of VWAP.",
      why="The opening range captures overnight information; its break often sets the day's direction.",
      fails="Low-volume, range-bound sessions where both sides of the range get tested.",
      recognize="Opening range set (first 30-60 minutes), price above VWAP.", confirm="A close above the range high early in the session.",
      entry="Next bar's open.", exit_text="Target 2.4 ATR, stop 1.2 ATR, always flat at the session close."),
    S(key="pdh_breakout", name="Previous Day High/Low Breakout", category="Breakout", build=b_pdh,
      variants=[{}], stop_atr=1.2, target_atr=2.4, max_bars=26, intraday_only=True, session_exit=True, timeframes=("15m", "1h"),
      what="Buys the first close above yesterday's high (sells below yesterday's low) with VWAP agreement.",
      why="Prior-day extremes hold resting orders; acceptance beyond them often extends the move.",
      fails="Quick rejections (liquidity sweeps) back into yesterday's range.",
      recognize="Price above VWAP approaching the previous-day high.", confirm="A close beyond the level.",
      entry="Next bar's open.", exit_text="Target 2.4 ATR, stop 1.2 ATR, flat at the session close."),
    S(key="sr_breakout", name="Support/Resistance Breakout", category="Breakout", build=b_sr,
      variants=[{"held": 10}, {"held": 20}], stop_atr=1.5, target_atr=3.0, max_bars=40,
      what="Buys a decisive close above a swing high that has capped price for 10-20 bars.",
      why="Old resistance concentrates supply and stops; once absorbed, price often travels.",
      fails="False breakouts that close back below the level within a few bars.",
      recognize="A confirmed swing high that has held, price pressing against it.", confirm="A close 0.1 ATR above it.",
      entry="Next bar's open.", exit_text="Target 3 ATR, stop 1.5 ATR, max 40 bars."),
    S(key="volume_breakout", name="Volume-Confirmed Breakout", category="Breakout", build=b_vol_breakout,
      variants=[{"rvol": 1.5}, {"rvol": 2.0}], stop_atr=2.0, target_atr=None, max_bars=60,
      what="Breaks of the 20-bar high only when volume is at least 1.5-2x normal.",
      why="Volume shows participation; unconfirmed breakouts fail more often.",
      fails="Climactic volume at the end of a move.",
      recognize="Price near the 20-bar high with rising volume.", confirm="The breakout bar's relative volume.",
      entry="Next bar's open.", exit_text="Close below the 10-bar low, or a 2 ATR stop."),
    S(key="volatility_expansion", name="Volatility Expansion", category="Breakout", build=b_vol_exp,
      variants=[{"tr": 1.5}, {"tr": 1.2}], stop_atr=2.0, target_atr=None, max_bars=40,
      what="After a Bollinger squeeze, buys the first wide-range close outside the upper band.",
      why="Volatility clusters: quiet periods tend to end in expansion moves.",
      fails="Expansion bars that immediately reverse (head fakes).",
      recognize="Band width in its lowest 20% within the last 5 bars.", confirm="A close outside the band on a 1.2-1.5 ATR range bar.",
      entry="Next bar's open.", exit_text="Close below the middle band, or a 2 ATR stop."),
    S(key="liquidity_sweep_reversal", name="Liquidity Sweep Reversal", category="Price action", build=b_sweep,
      variants=[{}], stop_atr=1.5, target_atr=3.0, max_bars=20,
      what="Buys when price runs the stops below the 20-bar low and then closes back above it.",
      why="Stop runs that fail show that sellers were absorbed; trapped shorts fuel the bounce.",
      fails="Genuine breakdowns where the close back above does not hold.",
      recognize="A low below the 20-bar low.", confirm="A close back above that level in the upper half of the bar.",
      entry="Next bar's open.", exit_text="Target 3 ATR, stop 1.5 ATR, max 20 bars. Liquidity is estimated from price, not order data."),
    S(key="fvg_retracement", name="Fair Value Gap Retracement", category="Price action", build=b_fvg,
      variants=[{"age": 20}, {"age": 10}], stop_atr=1.5, target_atr=3.0, max_bars=30,
      what="In an uptrend, buys the first retracement into an unfilled bullish fair value gap.",
      why="Gaps left by one-sided moves often act as support on the first retest.",
      fails="When the gap is fully filled - the imbalance is then gone.",
      recognize="Price above SMA50 and an open bullish gap below price.", confirm="A bullish close inside/above the gap.",
      entry="Next bar's open.", exit_text="Target 3 ATR, stop 1.5 ATR, max 30 bars."),
    S(key="order_block", name="Order Block Reaction", category="Price action", build=b_ob,
      variants=[{"age": 30}, {"age": 15}], stop_atr=1.5, target_atr=3.0, max_bars=30,
      what="Buys the first return to the last bearish candle before a strong bullish displacement.",
      why="Traders watch these zones; first retests often see a reaction.",
      fails="Second and later tests, and zones in downtrends. Institutional orders are not visible: this is a price heuristic.",
      recognize="A displacement bar (>2 ATR) and its preceding bearish candle.", confirm="Price trades into the zone and closes bullish.",
      entry="Next bar's open.", exit_text="Target 3 ATR, stop 1.5 ATR, max 30 bars."),
    S(key="break_of_structure", name="Break of Structure", category="Price action", build=b_bos,
      variants=[{}], stop_atr=2.0, target_atr=None, max_bars=60,
      what="In a higher-high/higher-low structure, buys the close above the latest swing high.",
      why="BOS confirms trend continuation from objective swing points.",
      fails="Late in trends and in ranges with overlapping swings.",
      recognize="Rising swing highs and lows.", confirm="A close above the last confirmed swing high.",
      entry="Next bar's open.", exit_text="Close below the last swing low, or a 2 ATR stop."),
    S(key="change_of_character", name="Change of Character", category="Price action", build=b_choch,
      variants=[{"lookback": 10}, {"lookback": 20}], stop_atr=2.0, target_atr=None, max_bars=60,
      what="After a downtrend, buys the first close above the last swing high (early reversal).",
      why="The first break against the prevailing structure often marks the turn.",
      fails="Frequently a false signal: many CHOCHs are just pauses before the trend resumes.",
      recognize="Lower highs and lower lows recently.", confirm="A close above the last swing high.",
      entry="Next bar's open.", exit_text="Close below the last swing low, or a 2 ATR stop."),
    S(key="flag", name="Bull / Bear Flag", category="Price action", build=b_flag,
      variants=[{"pole": 8, "flag": 10}, {"pole": 12, "flag": 15}], stop_atr=1.5, target_atr=3.0, max_bars=30,
      what="After a sharp pole (3+ ATR), trades the break of the tight consolidation that follows.",
      why="Shallow pauses after strong moves usually resolve in the direction of the move.",
      fails="Deep or long consolidations: the momentum has gone.",
      recognize="A 3 ATR pole and a flag retracing at most half of it.", confirm="A close beyond the flag.",
      entry="Next bar's open.", exit_text="Target 3 ATR, stop 1.5 ATR, max 30 bars."),
]
BY_KEY = {s.key: s for s in LIBRARY}

WORDS = {"long": {}, "short": {"above": "below", "below": "above", "high": "low", "low": "high", "highs": "lows", "lows": "highs",
                                "upper": "lower", "lower": "upper", "bullish": "bearish", ">": "<", "<": ">"}}


def words(text: str, side: str) -> str:
    rep = WORDS[side]
    keys = ["above", "below", "highs", "lows", "high", "low", "upper", "lower", "bullish", ">", "<"]
    out = text
    for k in keys:
        out = out.replace("{" + k + "}", rep.get(k, k))
    out = out.replace("bullish", "bearish").replace("Bullish", "Bearish").replace("buyers", "sellers").replace("Uptrend", "Downtrend") \
        .replace("uptrend", "downtrend") if side == "short" else out
    return out


# ====================================================================== simulator
@dataclass
class Trade:
    side: str
    entry_i: int
    exit_i: int
    entry: float
    exit: float
    gross: float
    net: float
    r: float
    bars: int
    reason: str


def entries(rules: Rules) -> np.ndarray:
    e = np.ones(len(rules.conds[0].arr), bool)
    for c in rules.conds:
        e &= np.asarray(c.arr, bool)
    return e


def simulate(f: Feats, rules: Rules, s: Strategy, side: str, cost: float, warmup: int = 50) -> list[Trade]:
    """Long-only simulation on (possibly mirrored) features. `cost` = one-way fee + slippage as a fraction."""
    sig = entries(rules)
    ex = rules.exit if rules.exit is not None else np.zeros(f.n, bool)
    out: list[Trade] = []
    idx = np.flatnonzero(sig)
    i_next_free = warmup
    for i in idx:
        if i < i_next_free or i + 1 >= f.n:
            continue
        j0 = i + 1
        a = f.atr[i]
        if not np.isfinite(a) or a <= 0:
            continue
        entry = f.o[j0]
        stop = entry - s.stop_atr * a
        target = entry + s.target_atr * a if s.target_atr else np.inf
        exit_px, reason, j = None, "", j0
        for j in range(j0, min(f.n, j0 + s.max_bars)):
            if f.l[j] <= stop:
                exit_px, reason = min(f.o[j], stop) if j > j0 else stop, "stop"
                break
            if f.h[j] >= target:
                exit_px, reason = max(f.o[j], target) if j > j0 else target, "target"
                break
            if s.session_exit and f.session_end[j]:
                exit_px, reason = f.c[j], "session close"
                break
            if ex[j] and j + 1 < f.n:
                exit_px, reason, j = f.o[j + 1], "exit rule", j + 1
                break
        if exit_px is None:
            if j0 + s.max_bars <= f.n:
                j = j0 + s.max_bars - 1
                exit_px, reason = f.c[j], "time limit"
            else:
                break  # still open at the end of the data: not counted as a completed trade
        gross = (exit_px - entry) / abs(entry)
        net = gross - 2 * cost
        risk = s.stop_atr * a / abs(entry)
        out.append(Trade(side, i, j, entry, exit_px, gross, net, net / risk if risk > 0 else 0.0, j - j0 + 1, reason))
        i_next_free = j + 1
    return out


COSTS = {"equity": 0.0005, "etf": 0.0003, "index": 0.0003, "gold": 0.0003, "crypto": 0.0015}
COST_NOTE = ("One-way cost (fee + slippage): stocks 0.05%, ETFs/index/gold 0.03%, crypto 0.15% (taker fee on a liquid "
             "exchange plus slippage). Fills at the next bar's open; stops assumed before targets when both are touched.")


def metrics(trades: list[Trade], years: float) -> dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {"n": 0}
    net = np.array([t.net for t in trades])
    gross = np.array([t.gross for t in trades])
    wins, losses = net[net > 0], net[net <= 0]
    eq = np.cumprod(1 + net)
    dd = float((eq / np.maximum.accumulate(eq) - 1).min())
    streak_w = streak_l = cw = cl = 0
    for x in net:
        cw, cl = (cw + 1, 0) if x > 0 else (0, cl + 1)
        streak_w, streak_l = max(streak_w, cw), max(streak_l, cl)
    tpy = n / years if years > 0 else n
    sd = net.std(ddof=1) if n > 1 else 0.0
    pf = float(wins.sum() / -losses.sum()) if losses.sum() < 0 else (float("inf") if wins.sum() > 0 else 0.0)
    return {
        "n": n, "win_rate": float(len(wins) / n), "avg_win": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss": float(losses.mean()) if len(losses) else 0.0, "profit_factor": pf if np.isfinite(pf) else 99.0,
        "expectancy": float(net.mean()), "expectancy_r": float(np.mean([t.r for t in trades])),
        "gross_expectancy": float(gross.mean()), "total_return": float(eq[-1] - 1), "max_drawdown": dd,
        "sharpe": float(net.mean() / sd * np.sqrt(tpy)) if sd > 0 else None,
        "avg_bars": float(np.mean([t.bars for t in trades])),
        "reward_risk": float(wins.mean() / -losses.mean()) if len(wins) and len(losses) and losses.mean() < 0 else None,
        "max_consec_wins": streak_w, "max_consec_losses": streak_l, "trades_per_year": float(tpy),
        "cost_drag": float(gross.mean() - net.mean()),
        "exit_reasons": {r: int(sum(1 for t in trades if t.reason == r)) for r in {t.reason for t in trades}},
    }


def reliability(n: int) -> str:
    return "insufficient" if n < 30 else "limited" if n < 100 else "adequate"


# ====================================================================== condition tagging
def tags_at(f: Feats, i: int, vix: pd.Series | None) -> dict[str, str]:
    t: dict[str, str] = {}
    a = f.adx[i]
    t["trend"] = "trending" if a >= 25 else "sideways" if a < 20 else "mixed" if np.isfinite(a) else "unknown"
    ref = f.sma[200][i] if np.isfinite(f.sma[200][i]) else f.sma[50][i]
    if np.isfinite(ref):
        t["direction"] = "bullish" if f.c[i] > ref else "bearish"
    vp = f.atr_pct[i]
    if np.isfinite(vp):
        t["volatility"] = "high volatility" if vp > 0.7 else "low volatility" if vp < 0.3 else "normal volatility"
    rv = f.rvol[i]
    if np.isfinite(rv):
        t["volume"] = "high volume" if rv >= 1.5 else "normal volume"
    if f.intraday:
        ts = f.idx[i]
        if f.asset_class == "crypto":
            hr = ts.tz_convert("UTC").hour
            t["session"] = "Asia (00-08 UTC)" if hr < 8 else "Europe (08-14 UTC)" if hr < 14 else "US (14-21 UTC)" if hr < 21 else "late US (21-24 UTC)"
        else:
            ny = ts.tz_convert("America/New_York")
            mins = ny.hour * 60 + ny.minute
            t["session"] = "market open (first hour)" if mins < 10 * 60 + 30 else "market close (last hour)" if mins >= 15 * 60 else "midday"
    if vix is not None and f.asset_class != "crypto":
        d = f.idx[i].tz_convert("America/New_York").normalize().tz_localize(None)
        v = vix.asof(d - pd.Timedelta(days=1))  # previous close only (no look-ahead)
        if v is not None and np.isfinite(v):
            t["vix"] = "VIX < 16" if v < 16 else "VIX 16-20" if v < 20 else "VIX 20-25" if v < 25 else "VIX > 25"
    return t


def condition_stats(trades: list[Trade], tags: list[dict[str, str]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    groups: dict[tuple[str, str], list[float]] = {}
    for t, tg in zip(trades, tags, strict=True):
        for k, v in tg.items():
            groups.setdefault((k, v), []).append(t.net)
    for (k, v), xs in sorted(groups.items()):
        a = np.array(xs)
        w, lo = a[a > 0].sum(), -a[a <= 0].sum()
        out.setdefault(k, []).append({"value": v, "n": len(a), "win_rate": float((a > 0).mean()), "expectancy": float(a.mean()),
                                      "profit_factor": float(w / lo) if lo > 0 else None})
    return out


# ====================================================================== research for one dataset
def _features(df: pd.DataFrame, tf: str, asset_class: str, bench: pd.Series | None) -> dict[str, Feats]:
    out = {"long": Feats(df, tf, asset_class, bench)}
    out["short"] = Feats(mirror(df), tf, asset_class, bench)
    return out


def research(df: pd.DataFrame, tf: str, asset_class: str, strategies: list[Strategy] | None = None,
             bench: pd.Series | None = None, vix: pd.Series | None = None, folds: int = 5) -> list[dict[str, Any]]:
    """Walk-forward test of every applicable strategy on one asset/timeframe.

    The data is split into `folds` equal time blocks. For each block k >= 1 the parameter variant with the best
    expectancy over blocks 0..k-1 (minimum 10 trades, otherwise the default variant) is chosen and its trades
    entering in block k are recorded as out-of-sample. Reported headline statistics are these out-of-sample trades
    only. A full-period run of the default variant is reported separately for reference."""
    if len(df) < 300:
        return []
    feats = _features(df, tf, asset_class, bench)
    n = len(df)
    edges = [int(n * k / folds) for k in range(folds + 1)]
    years = (df.index[-1] - df.index[0]).total_seconds() / (365.25 * 86400)
    cost = COSTS.get(asset_class, 0.0005)
    results = []
    for s in strategies or LIBRARY:
        if (s.intraday_only and not feats["long"].intraday) or tf not in s.timeframes:
            continue
        if s.needs_bench and bench is None:
            continue
        side_res = {}
        for side in s.sides:
            f = feats[side]
            per_variant = [simulate(f, s.build(f, p), s, side, cost) for p in s.variants]
            oos: list[Trade] = []
            chosen = []
            fold_stats = []
            for k in range(1, folds):
                lo, hi = edges[k], edges[k + 1]
                best, best_e = 0, -np.inf
                for vi, tr in enumerate(per_variant):
                    ins = [t.net for t in tr if t.entry_i < lo]
                    if len(ins) >= 10 and np.mean(ins) > best_e:
                        best, best_e = vi, float(np.mean(ins))
                chosen.append(best)
                fold_tr = [t for t in per_variant[best] if lo <= t.entry_i < hi]
                oos += fold_tr
                fold_stats.append({"fold": k, "start": df.index[lo].isoformat(), "end": df.index[hi - 1].isoformat(),
                                   "variant": s.variants[best], "n": len(fold_tr),
                                   "expectancy": float(np.mean([t.net for t in fold_tr])) if fold_tr else None})
            oos_years = years * (folds - 1) / folds
            m = metrics(oos, oos_years)
            full = metrics(per_variant[0], years)
            tags = [tags_at(f, t.entry_i, vix) for t in oos]
            pos_folds = sum(1 for fs in fold_stats if fs["expectancy"] is not None and fs["expectancy"] > 0)
            side_res[side] = {
                "oos": m, "full_default": full, "folds": fold_stats, "positive_folds": pos_folds, "fold_count": folds - 1,
                "conditions": condition_stats(oos, tags), "reliability": reliability(m.get("n", 0)),
                "examples": [{"side": side, "entry_t": df.index[t.entry_i + 1].isoformat(), "exit_t": df.index[t.exit_i].isoformat(),
                              "entry": abs(t.entry), "exit": abs(t.exit), "net": t.net, "r": t.r, "bars": t.bars, "reason": t.reason}
                             for t in oos[-6:]],
                "equity": [{"t": df.index[t.exit_i].isoformat(), "net": t.net} for t in oos],
            }
        results.append({"strategy": s.key, "version": s.version, "sides": jsonable(side_res),
                        "period_start": df.index[0].isoformat(), "period_end": df.index[-1].isoformat(),
                        "oos_start": df.index[edges[1]].isoformat(), "bars": n})
    return results


def score_result(side: dict[str, Any]) -> float:
    """Ranking used to compare tests: expectancy-weighted by consistency and sample size (never win rate alone)."""
    m = side["oos"]
    if m.get("n", 0) < 30:
        return -1e9
    pf = min(m["profit_factor"], 5.0)
    return float(m["expectancy_r"] * np.sqrt(min(m["n"], 400)) * (0.5 + side["positive_folds"] / max(1, side["fold_count"])) * (1 if pf > 1 else 0.5))
