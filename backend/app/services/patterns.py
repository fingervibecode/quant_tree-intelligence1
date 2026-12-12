"""Pattern recognition engine: candlestick, chart and market-structure patterns from OHLCV bars.

Every detection is produced by explicit geometric rules on real bars (no visual guessing):
* Candlesticks use body/wick/range ratios, ATR-relative size and the preceding move as context.
* Chart patterns use *confirmed* swing pivots (a pivot is only known k bars after it formed), level tolerances
  expressed in ATR, minimum durations and line fits through the pivots.
* Structure patterns use the BOS/CHOCH engine of chart_analysis plus range/volume rules.

Each item reports: name, bias, status (developing / awaiting_confirmation / confirmed / failed), timeframe, detection
time, a rule-based confidence (0-100; the quality of the geometric fit and its confirmation - NOT a probability of
success), the price levels involved, why it was detected and what confirmation is still required."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from app.services import indicators as ind

NAMES = {
    "bullish_engulfing": "Bullish Engulfing", "bearish_engulfing": "Bearish Engulfing", "hammer": "Hammer",
    "inverted_hammer": "Inverted Hammer", "shooting_star": "Shooting Star", "morning_star": "Morning Star",
    "evening_star": "Evening Star", "doji": "Doji", "piercing_line": "Piercing Line", "dark_cloud_cover": "Dark Cloud Cover",
    "three_white_soldiers": "Three White Soldiers", "three_black_crows": "Three Black Crows",
    "head_and_shoulders": "Head and Shoulders", "inverse_head_and_shoulders": "Inverse Head and Shoulders",
    "double_top": "Double Top", "double_bottom": "Double Bottom", "triple_top": "Triple Top",
    "triple_bottom": "Triple Bottom", "ascending_triangle": "Ascending Triangle",
    "descending_triangle": "Descending Triangle", "symmetrical_triangle": "Symmetrical Triangle",
    "bull_flag": "Bull Flag", "bear_flag": "Bear Flag", "rising_wedge": "Rising Wedge", "falling_wedge": "Falling Wedge",
    "bullish_rectangle": "Bullish Rectangle", "bearish_rectangle": "Bearish Rectangle", "cup_and_handle": "Cup and Handle",
    "bos": "Break of Structure (BOS)", "choch": "Change of Character (CHOCH)",
    "hh_hl": "Higher Highs and Higher Lows", "lh_ll": "Lower Highs and Lower Lows", "trend_reversal": "Trend Reversal",
    "consolidation": "Consolidation", "breakout": "Breakout", "false_breakout": "False Breakout",
}
CANDLES = {k for k in NAMES if k in ("bullish_engulfing", "bearish_engulfing", "hammer", "inverted_hammer", "shooting_star",
                                     "morning_star", "evening_star", "doji", "piercing_line", "dark_cloud_cover",
                                     "three_white_soldiers", "three_black_crows")}
PIVOT_K = {"1m": 3, "5m": 3, "15m": 3, "1h": 3, "4h": 3, "1d": 3, "1w": 2}


def _r(x: float) -> float:
    return float(round(float(x), 6))


def _t(ix: pd.Timestamp) -> int:
    return int(ix.timestamp())


class Ctx:
    """Arrays and helpers shared by all detectors."""

    def __init__(self, df: pd.DataFrame, tf: str):
        self.df, self.tf = df, tf
        self.o, self.h, self.l, self.c = (df[x].to_numpy(dtype=float) for x in ("open", "high", "low", "close"))
        self.v = df["volume"].to_numpy(dtype=float) if "volume" in df else np.zeros(len(df))
        atr = ind.atr(df).to_numpy(dtype=float) if len(df) > 15 else np.full(len(df), np.nan)
        fallback = float(np.nanmean(self.h - self.l)) or 1e-9
        self.atr = np.where(np.isnan(atr) | (atr <= 0), fallback, atr)
        self.avg_vol = pd.Series(self.v).rolling(20, min_periods=5).mean().to_numpy()
        self.n = len(df)
        self.last_atr = float(self.atr[-1])

    def ts(self, i: int) -> int:
        return _t(self.df.index[i])

    def iso(self, i: int) -> str:
        return datetime.fromtimestamp(self.ts(i), tz=UTC).isoformat()

    def rvol(self, i: int) -> float | None:
        a = self.avg_vol[i - 1] if i > 0 else np.nan
        if self.v[i] <= 0 or np.isnan(a) or a <= 0:
            return None
        return float(self.v[i] / a)

    def prior_move(self, i: int, n: int = 5) -> float:
        """Move into bar i (close[i-1] - close[i-1-n]) in ATRs: >0.5 uptrend context, <-0.5 downtrend context."""
        j = max(0, i - 1 - n)
        if i - 1 <= j:
            return 0.0
        return float((self.c[i - 1] - self.c[j]) / self.atr[i - 1])


def _item(ctx: Ctx, typ: str, category: str, bias: str, status: str, i: int, confidence: float, explanation: str,
          confirmation: str, levels: list[dict[str, Any]], *, t_start: int | None = None,
          invalidation: float | None = None, topic: str | None = None, price: float | None = None) -> dict[str, Any]:
    return {
        "id": f"{typ}-{ctx.ts(i)}", "type": typ, "name": NAMES[typ], "category": category, "bias": bias, "status": status,
        "timeframe": ctx.tf, "t": ctx.ts(i), "detected_at": ctx.iso(i), "t_start": t_start if t_start is not None else ctx.ts(i),
        "bars_ago": ctx.n - 1 - i, "confidence": int(max(5, min(95, round(confidence)))),
        "price": _r(price if price is not None else ctx.c[i]),
        "levels": [{"label": x["label"], "price": _r(x["price"])} for x in levels],
        "invalidation": _r(invalidation) if invalidation is not None else None,
        "explanation": explanation, "confirmation": confirmation, "basis": "observed",
        "topic": topic or typ,
    }


# ------------------------------------------------------------------ candlesticks
def _follow_through(ctx: Ctx, i: int, bias: str, hi: float, lo: float) -> tuple[str, str]:
    """Reversal candles need a follow-through close. Returns (status, confirmation text)."""
    after = ctx.c[i + 1:i + 4]
    if bias == "bullish":
        if any(after > hi):
            return "confirmed", f"Confirmed: a later candle closed above the pattern high {hi:.2f}."
        if any(after < lo):
            return "failed", f"Failed: a later candle closed below the pattern low {lo:.2f}."
        return "awaiting_confirmation", f"Needs a close above {hi:.2f} (pattern high) to confirm; a close below {lo:.2f} invalidates it."
    if bias == "bearish":
        if any(after < lo):
            return "confirmed", f"Confirmed: a later candle closed below the pattern low {lo:.2f}."
        if any(after > hi):
            return "failed", f"Failed: a later candle closed above the pattern high {hi:.2f}."
        return "awaiting_confirmation", f"Needs a close below {lo:.2f} (pattern low) to confirm; a close above {hi:.2f} invalidates it."
    return "awaiting_confirmation", "Indecision only: the direction of the next decisive close matters."


def candlesticks(ctx: Ctx, lookback: int = 40) -> list[dict[str, Any]]:
    o, h, lo, c, atr = ctx.o, ctx.h, ctx.l, ctx.c, ctx.atr
    out: list[dict[str, Any]] = []

    def add(i: int, typ: str, bias: str, first: int, conf: float, why: str) -> None:
        hi_, lo_ = float(h[first:i + 1].max()), float(lo[first:i + 1].min())
        status, confirm = _follow_through(ctx, i, bias, hi_, lo_)
        rv = ctx.rvol(i)
        if rv is not None and rv >= 1.5:
            conf += 8
            why += f" Volume {rv:.1f}x its 20-bar average adds weight."
        if status == "confirmed":
            conf += 10
        elif status == "failed":
            conf -= 25
        if i == ctx.n - 1:
            confirm += " (Latest candle: on intraday or live data it may still be forming.)"
        out.append(_item(ctx, typ, "candlestick", bias, status, i, conf, why, confirm,
                         [{"label": "pattern high", "price": hi_}, {"label": "pattern low", "price": lo_}],
                         t_start=ctx.ts(first), invalidation=lo_ if bias == "bullish" else hi_ if bias == "bearish" else None))

    for i in range(max(6, ctx.n - lookback), ctx.n):
        rng = h[i] - lo[i]
        a = atr[i - 1]
        if rng <= 0 or rng < 0.3 * a:
            continue  # tiny bars carry no information
        body = abs(c[i] - o[i])
        upper, lower = h[i] - max(c[i], o[i]), min(c[i], o[i]) - lo[i]
        mv = ctx.prior_move(i)
        down, up = mv < -0.5, mv > 0.5
        ctx_bonus = min(15.0, abs(mv) * 4)
        size_bonus = min(15.0, (rng / a) * 8)
        pb = abs(c[i - 1] - o[i - 1])
        if body <= 0.1 * rng and rng >= 0.5 * a:
            add(i, "doji", "neutral", i, 35 + ctx_bonus / 2,
                f"Open {o[i]:.2f} and close {c[i]:.2f} are within 10% of the bar's range: indecision"
                + (" after a decline." if down else " after an advance." if up else "."))
        small_tail = max(0.25 * body, 0.1 * rng)
        if down and body >= 0.05 * rng and lower >= 2 * body and upper <= small_tail:
            add(i, "hammer", "bullish", i, 45 + ctx_bonus + size_bonus / 2,
                f"Lower wick {lower:.2f} is {lower / max(body, 1e-9):.1f}x the body after a {mv:.1f} ATR decline: "
                "sellers pushed price down but buyers closed it near the high.")
        if body >= 0.05 * rng and upper >= 2 * body and lower <= small_tail:
            if down:
                add(i, "inverted_hammer", "bullish", i, 38 + ctx_bonus + size_bonus / 2,
                    f"Long upper wick ({upper:.2f}) after a {mv:.1f} ATR decline: buyers tested higher prices. Weaker than "
                    "a hammer and needs confirmation.")
            elif up:
                add(i, "shooting_star", "bearish", i, 45 + ctx_bonus + size_bonus / 2,
                    f"Long upper wick ({upper:.2f}, {upper / max(body, 1e-9):.1f}x the body) after a {mv:.1f} ATR advance: "
                    "higher prices were rejected.")
        po, pc = o[i - 1], c[i - 1]
        if down and pc < po and c[i] > o[i] and o[i] <= pc and c[i] >= po and body > pb:
            add(i, "bullish_engulfing", "bullish", i - 1, 50 + ctx_bonus + size_bonus / 2,
                f"The up candle's body ({o[i]:.2f} -> {c[i]:.2f}) fully engulfs the previous down candle's body "
                f"({po:.2f} -> {pc:.2f}) after a decline.")
        if up and pc > po and c[i] < o[i] and o[i] >= pc and c[i] <= po and body > pb:
            add(i, "bearish_engulfing", "bearish", i - 1, 50 + ctx_bonus + size_bonus / 2,
                f"The down candle's body ({o[i]:.2f} -> {c[i]:.2f}) fully engulfs the previous up candle's body "
                f"({po:.2f} -> {pc:.2f}) after an advance.")
        mid_prev = (po + pc) / 2
        if down and pc < po and pb >= 0.6 * a and o[i] < pc and c[i] > o[i] and mid_prev < c[i] < po:
            add(i, "piercing_line", "bullish", i - 1, 45 + ctx_bonus,
                f"After a long down candle, price opened lower ({o[i]:.2f}) but closed above the prior body's midpoint "
                f"({mid_prev:.2f}).")
        if up and pc > po and pb >= 0.6 * a and o[i] > pc and c[i] < o[i] and po < c[i] < mid_prev:
            add(i, "dark_cloud_cover", "bearish", i - 1, 45 + ctx_bonus,
                f"After a long up candle, price opened higher ({o[i]:.2f}) but closed below the prior body's midpoint "
                f"({mid_prev:.2f}).")
        o2, c2 = o[i - 2], c[i - 2]
        b2, b1 = abs(c2 - o2), abs(c[i - 1] - o[i - 1])
        mv2 = ctx.prior_move(i - 2)
        if mv2 < -0.5 and c2 < o2 and b2 >= 0.6 * a and b1 <= 0.35 * b2 and max(o[i - 1], c[i - 1]) <= c2 + 0.2 * a \
                and c[i] > o[i] and c[i] > (o2 + c2) / 2:
            add(i, "morning_star", "bullish", i - 2, 55 + min(15, abs(mv2) * 4),
                "Long down candle, a small-bodied candle near its low, then an up candle closing above the first "
                f"candle's midpoint ({(o2 + c2) / 2:.2f}).")
        if mv2 > 0.5 and c2 > o2 and b2 >= 0.6 * a and b1 <= 0.35 * b2 and min(o[i - 1], c[i - 1]) >= c2 - 0.2 * a \
                and c[i] < o[i] and c[i] < (o2 + c2) / 2:
            add(i, "evening_star", "bearish", i - 2, 55 + min(15, abs(mv2) * 4),
                "Long up candle, a small-bodied candle near its high, then a down candle closing below the first "
                f"candle's midpoint ({(o2 + c2) / 2:.2f}).")
        idx = (i - 2, i - 1, i)
        if all(c[x] > o[x] and abs(c[x] - o[x]) >= 0.5 * atr[x - 1] and (h[x] - c[x]) <= 0.35 * abs(c[x] - o[x])
               for x in idx) and c[i] > c[i - 1] > c[i - 2] and o[i - 1] >= o[i - 2] and o[i] >= o[i - 1] \
                and o[i - 1] <= c[i - 2] and o[i] <= c[i - 1]:
            add(i, "three_white_soldiers", "bullish", i - 2, 55 + (10 if mv2 < 0 else 0),
                "Three consecutive strong up candles, each opening inside the prior body and closing near its high.")
        if all(c[x] < o[x] and abs(c[x] - o[x]) >= 0.5 * atr[x - 1] and (c[x] - lo[x]) <= 0.35 * abs(c[x] - o[x])
               for x in idx) and c[i] < c[i - 1] < c[i - 2] and o[i - 1] <= o[i - 2] and o[i] <= o[i - 1] \
                and o[i - 1] >= c[i - 2] and o[i] >= c[i - 1]:
            add(i, "three_black_crows", "bearish", i - 2, 55 + (10 if mv2 > 0 else 0),
                "Three consecutive strong down candles, each opening inside the prior body and closing near its low.")
    return out


# ------------------------------------------------------------------ swing helpers
def swings(ctx: Ctx, k: int) -> list[dict[str, Any]]:
    """Confirmed pivots, then compressed so highs and lows alternate (keeping the more extreme of repeats)."""
    h, lo = ctx.h, ctx.l
    raw: list[dict[str, Any]] = []
    for i in range(k, ctx.n - k):
        if h[i] == h[i - k:i + k + 1].max() and (h[i] > h[i - k:i]).all():
            raw.append({"i": i, "price": float(h[i]), "kind": "high"})
        if lo[i] == lo[i - k:i + k + 1].min() and (lo[i] < lo[i - k:i]).all():
            raw.append({"i": i, "price": float(lo[i]), "kind": "low"})
    raw.sort(key=lambda s: (s["i"], s["kind"] == "low"))
    alt: list[dict[str, Any]] = []
    for s in raw:
        if alt and alt[-1]["kind"] == s["kind"]:
            better = s["price"] > alt[-1]["price"] if s["kind"] == "high" else s["price"] < alt[-1]["price"]
            if better:
                alt[-1] = s
        else:
            alt.append(s)
    return alt


def _const(x: float) -> Callable[[int], float]:
    """A level function that returns the same price for every bar."""
    return lambda _i: float(x)


def _close_beyond(ctx: Ctx, start: int, level_fn: Callable[[int], float], above: bool, margin: float) -> int | None:
    """First bar index >= start whose close is beyond level_fn(i) +/- margin."""
    for i in range(start, ctx.n):
        lv = level_fn(i)
        if (above and ctx.c[i] > lv + margin) or (not above and ctx.c[i] < lv - margin):
            return i
    return None


def _prior_trend(ctx: Ctx, i: int, n: int = 20) -> float:
    j = max(0, i - n)
    return float((ctx.c[i] - ctx.c[j]) / ctx.atr[i]) if i > j else 0.0


# ------------------------------------------------------------------ chart patterns
def _tops_bottoms(ctx: Ctx, sw: list[dict[str, Any]], tol: float, recent: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    used: set[tuple[int, ...]] = set()
    for kind in ("high", "low"):
        top = kind == "high"
        for n_peaks in (3, 2):
            name = ("triple_top" if top else "triple_bottom") if n_peaks == 3 else ("double_top" if top else "double_bottom")
            span = 2 * n_peaks - 1
            for s in range(len(sw) - span, -1, -1):
                seq = sw[s:s + span]
                if seq[0]["kind"] != kind or seq[-1]["i"] < ctx.n - recent:
                    continue
                peaks, troughs = seq[0::2], seq[1::2]
                key = tuple(p["i"] for p in peaks)
                if any(set(key) <= set(u) for u in used):
                    continue
                pv = [p["price"] for p in peaks]
                if max(pv) - min(pv) > tol * (1.3 if n_peaks == 3 else 1.0):
                    continue
                depth = (min(pv) - max(t["price"] for t in troughs)) if top else (min(t["price"] for t in troughs) - max(pv))
                if depth < 1.5 * ctx.atr[seq[-1]["i"]] or peaks[-1]["i"] - peaks[0]["i"] < 5 * (n_peaks - 1):
                    continue
                neck = min(t["price"] for t in troughs) if top else max(t["price"] for t in troughs)
                extreme = max(pv) if top else min(pv)
                pt = _prior_trend(ctx, peaks[0]["i"])
                if (top and pt < 0.5) or (not top and pt > -0.5):
                    continue  # a reversal pattern needs a trend to reverse
                last = peaks[-1]["i"]
                brk = _close_beyond(ctx, last + 1, _const(neck), above=not top, margin=0.1 * ctx.last_atr)
                fail = _close_beyond(ctx, last + 1, _const(extreme), above=top, margin=0.25 * ctx.last_atr)
                height = abs(extreme - neck)
                target = neck - height if top else neck + height
                if fail is not None and (brk is None or fail < brk):
                    status, conf_add = "failed", -25
                    confirm = f"Failed: price closed {'above' if top else 'below'} the {'peaks' if top else 'troughs'} ({extreme:.2f})."
                elif brk is not None:
                    status, conf_add = "confirmed", 12
                    confirm = (f"Confirmed: close {'below' if top else 'above'} the neckline {neck:.2f}. Measured objective "
                               f"{target:.2f} (pattern height projected; not a forecast).")
                else:
                    status, conf_add = "developing", 0
                    confirm = (f"Needs a close {'below' if top else 'above'} the neckline {neck:.2f}; a close "
                               f"{'above' if top else 'below'} {extreme:.2f} invalidates it.")
                fit = 1 - (max(pv) - min(pv)) / max(tol, 1e-9)
                rv = ctx.rvol(brk) if brk is not None else None
                conf = 50 + 15 * fit + min(10, abs(pt)) + conf_add + (8 if rv and rv >= 1.3 else 0) + (5 if n_peaks == 3 else 0)
                i_det = brk if brk is not None else last
                levels = [{"label": f"{'peak' if top else 'trough'} {j + 1}", "price": p} for j, p in enumerate(pv)]
                levels += [{"label": "neckline", "price": neck}, {"label": "measured objective", "price": target}]
                out.append(_item(ctx, name, "chart", "bearish" if top else "bullish", status, i_det, conf,
                                 f"{n_peaks} swing {'highs' if top else 'lows'} at {', '.join(f'{p:.2f}' for p in pv)} "
                                 f"(within {max(pv) - min(pv):.2f}, tolerance {tol:.2f}) after a "
                                 f"{'rise' if top else 'decline'} of {abs(pt):.1f} ATR, with a "
                                 f"{'trough' if top else 'peak'} at {neck:.2f} between them.",
                                 confirm, levels, t_start=ctx.ts(peaks[0]["i"]), invalidation=extreme))
                used.add(key)
                break  # most recent instance per type
    return out


def _head_shoulders(ctx: Ctx, sw: list[dict[str, Any]], tol: float, recent: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for kind, name in (("high", "head_and_shoulders"), ("low", "inverse_head_and_shoulders")):
        top = kind == "high"
        for s in range(len(sw) - 5, -1, -1):
            seq = sw[s:s + 5]
            if seq[0]["kind"] != kind or seq[-1]["i"] < ctx.n - recent:
                continue
            ls, t1, hd, t2, rs = seq
            sgn = 1 if top else -1
            if not (sgn * (hd["price"] - ls["price"]) > 0.5 * tol and sgn * (hd["price"] - rs["price"]) > 0.5 * tol):
                continue
            if abs(ls["price"] - rs["price"]) > 1.5 * tol:
                continue
            pt = _prior_trend(ctx, ls["i"])
            if (top and pt < 0.5) or (not top and pt > -0.5):
                continue
            slope = (t2["price"] - t1["price"]) / max(1, t2["i"] - t1["i"])

            def neck_at(i: int, a: dict[str, Any] = t1, m: float = slope) -> float:
                return a["price"] + m * (i - a["i"])

            brk = _close_beyond(ctx, rs["i"] + 1, neck_at, above=not top, margin=0.1 * ctx.last_atr)
            fail = _close_beyond(ctx, rs["i"] + 1, _const(hd["price"]), above=top, margin=0.1 * ctx.last_atr)
            height = abs(hd["price"] - neck_at(hd["i"]))
            ref = brk if brk is not None else ctx.n - 1
            target = neck_at(ref) - sgn * height
            if fail is not None and (brk is None or fail < brk):
                status, add_, confirm = "failed", -25, f"Failed: price closed beyond the head ({hd['price']:.2f})."
            elif brk is not None:
                status, add_ = "confirmed", 12
                confirm = (f"Confirmed: close through the neckline ({neck_at(brk):.2f} at that bar). Measured objective "
                           f"{target:.2f} (head height projected; not a forecast).")
            else:
                status, add_ = "developing", 0
                confirm = (f"Needs a close {'below' if top else 'above'} the neckline (now {neck_at(ctx.n - 1):.2f}); a close "
                           f"{'above' if top else 'below'} the head {hd['price']:.2f} invalidates it.")
            sym = 1 - abs(ls["price"] - rs["price"]) / max(1.5 * tol, 1e-9)
            conf = 52 + 15 * sym + min(10, abs(pt)) + add_
            out.append(_item(ctx, name, "chart", "bearish" if top else "bullish", status, brk if brk is not None else rs["i"],
                             conf,
                             f"Left shoulder {ls['price']:.2f}, head {hd['price']:.2f}, right shoulder {rs['price']:.2f}: the "
                             f"head is the {'highest' if top else 'lowest'} swing and the shoulders are within "
                             f"{abs(ls['price'] - rs['price']):.2f} of each other; neckline through {t1['price']:.2f} and "
                             f"{t2['price']:.2f}.",
                             confirm,
                             [{"label": "left shoulder", "price": ls["price"]}, {"label": "head", "price": hd["price"]},
                              {"label": "right shoulder", "price": rs["price"]},
                              {"label": "neckline (now)", "price": neck_at(ctx.n - 1)},
                              {"label": "measured objective", "price": target}],
                             t_start=ctx.ts(ls["i"]), invalidation=hd["price"]))
            break
    return out


def _fit(points: list[dict[str, Any]]) -> tuple[float, float]:
    x = np.array([p["i"] for p in points], dtype=float)
    y = np.array([p["price"] for p in points], dtype=float)
    if len(points) < 2 or np.ptp(x) == 0:
        return 0.0, float(y.mean())
    m, b = np.polyfit(x, y, 1)
    return float(m), float(b)


def _converging(ctx: Ctx, sw: list[dict[str, Any]], tol: float, recent: int) -> list[dict[str, Any]]:
    """Triangles, wedges and rectangles from the last 4-6 alternating pivots."""
    out: list[dict[str, Any]] = []
    for n_piv in (6, 5, 4):
        if len(sw) < n_piv:
            continue
        seq = sw[-n_piv:]
        if seq[-1]["i"] < ctx.n - recent:
            return out
        highs = [p for p in seq if p["kind"] == "high"]
        lows = [p for p in seq if p["kind"] == "low"]
        if len(highs) < 2 or len(lows) < 2:
            continue
        start, end = seq[0]["i"], seq[-1]["i"]
        span = end - start
        if span < 12:
            continue
        mh, bh = _fit(highs)
        ml, bl = _fit(lows)
        dh, dl = mh * span, ml * span  # total drift of each line over the pattern

        def upper(i: int, m: float = mh, b: float = bh) -> float:
            return m * i + b

        def lower(i: int, m: float = ml, b: float = bl) -> float:
            return m * i + b

        w0, w1 = upper(start) - lower(start), upper(end) - lower(end)
        if w0 < 1.5 * ctx.atr[end] or w1 <= 0:
            continue
        # every pivot must sit near its line (otherwise it is not a clean pattern)
        resid = [abs(p["price"] - (upper(p["i"]) if p["kind"] == "high" else lower(p["i"]))) for p in seq]
        if max(resid) > 0.8 * tol:
            continue
        flat_h, flat_l = abs(dh) <= 0.6 * tol, abs(dl) <= 0.6 * tol
        pt = _prior_trend(ctx, start)
        name = None
        if flat_h and dl > tol:
            name, bias = "ascending_triangle", "bullish"
        elif flat_l and dh < -tol:
            name, bias = "descending_triangle", "bearish"
        elif dh < -0.6 * tol and dl > 0.6 * tol:
            name, bias = "symmetrical_triangle", "bullish" if pt > 0.5 else "bearish" if pt < -0.5 else "neutral"
        elif dh > 0.6 * tol and dl > dh + 0.3 * tol and w1 < 0.85 * w0:
            name, bias = "rising_wedge", "bearish"
        elif dl < -0.6 * tol and dh < dl - 0.3 * tol and w1 < 0.85 * w0:
            name, bias = "falling_wedge", "bullish"
        elif flat_h and flat_l and pt > 1:
            name, bias = "bullish_rectangle", "bullish"
        elif flat_h and flat_l and pt < -1:
            name, bias = "bearish_rectangle", "bearish"
        if name is None:
            continue
        up = _close_beyond(ctx, end + 1, upper, above=True, margin=0.2 * ctx.last_atr)
        dn = _close_beyond(ctx, end + 1, lower, above=False, margin=0.2 * ctx.last_atr)
        first = min((x for x in (up, dn) if x is not None), default=None)
        direction = None if first is None else ("up" if first == up else "down")
        expected = {"bullish": "up", "bearish": "down"}.get(bias)
        if direction is None:
            status, add_ = "developing", 0
            confirm = (f"Needs a close above the upper line (now {upper(ctx.n - 1):.2f}) or below the lower line "
                       f"(now {lower(ctx.n - 1):.2f}); the expected break is {expected or 'either way'}.")
        elif expected is None or direction == expected:
            status, add_ = "confirmed", 12
            confirm = f"Confirmed: close {'above' if direction == 'up' else 'below'} the pattern boundary."
        else:
            status, add_ = "failed", -20
            confirm = f"Broke {'up' if direction == 'up' else 'down'}, against the pattern's usual resolution."
        rv = ctx.rvol(first) if first is not None else None
        fit_q = 1 - max(resid) / max(0.8 * tol, 1e-9)
        conf = 48 + 15 * fit_q + 2 * min(5, len(seq) - 4) + add_ + (8 if rv and rv >= 1.3 else 0)
        i_det = first if first is not None else end
        out.append(_item(ctx, name, "chart", bias, status, i_det, conf,
                         f"{len(highs)} swing highs on a line drifting {dh:+.2f} and {len(lows)} swing lows drifting {dl:+.2f} "
                         f"over {span} bars (flat = within {0.6 * tol:.2f}); the range narrowed from {w0:.2f} to {w1:.2f}.",
                         confirm,
                         [{"label": "upper line (now)", "price": upper(ctx.n - 1)},
                          {"label": "lower line (now)", "price": lower(ctx.n - 1)}],
                         t_start=ctx.ts(start),
                         invalidation=lower(ctx.n - 1) if bias == "bullish" else upper(ctx.n - 1) if bias == "bearish" else None))
        return out  # one geometric pattern per pivot window
    return out


def _flag_window(ctx: Ctx, pe: int, pole: float, bull: bool) -> tuple[int, int] | None:
    """Consecutive bars after the pole that stay inside the consolidation: closes no further than 0.25 ATR beyond the
    pole's extreme and no deeper than a 50% retracement. Returns (first, last) bar of the flag."""
    a = ctx.atr[pe]
    ext = ctx.h[pe] if bull else ctx.l[pe]
    j = pe + 1
    while j < ctx.n and j - pe <= 20:
        cj = ctx.c[j]
        inside = (cj <= ext + 0.25 * a and cj >= ctx.c[pe] - 0.5 * pole) if bull else \
                 (cj >= ext - 0.25 * a and cj <= ctx.c[pe] + 0.5 * pole)
        if not inside:
            break
        j += 1
    last = j - 1
    return (pe + 1, last) if last - pe >= 4 else None


def _flags(ctx: Ctx, recent: int = 35) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    c, h, lo = ctx.c, ctx.h, ctx.l
    for bull in (True, False):
        found = None
        for pe in range(ctx.n - 5, max(20, ctx.n - recent) - 1, -1):  # pole end, newest first
            if (bull and c[pe] < c[pe - 1]) or (not bull and c[pe] > c[pe - 1]):
                continue  # the pole ends on a bar moving in its direction
            for plen in range(4, 16):
                ps = pe - plen
                if ps < 1:
                    break
                move = c[pe] - c[ps]
                a = ctx.atr[pe]
                if (bull and move < 3 * a) or (not bull and move > -3 * a):
                    continue
                pole = abs(move)
                win = _flag_window(ctx, pe, pole, bull)
                if win is None:
                    continue
                fs, fe = win
                fh, fl = h[fs:fe + 1], lo[fs:fe + 1]
                retr = (c[pe] - fl.min()) / pole if bull else (fh.max() - c[pe]) / pole
                if retr > 0.5 or fh.max() - fl.min() > 0.6 * pole:
                    continue
                mids = (fh + fl) / 2
                slope = float(np.polyfit(np.arange(len(mids)), mids, 1)[0]) * len(mids)
                if (bull and slope > 0.15 * pole) or (not bull and slope < -0.15 * pole):
                    continue  # a flag drifts against (or sideways to) the pole
                found = (ps, pe, fs, fe, pole, retr, float(fh.max()), float(fl.min()))
                break
            if found:
                break
        if not found:
            continue
        ps, pe, fs, fe, pole, retr, fhi, flo = found
        after = fe + 1
        brk_up = _close_beyond(ctx, after, _const(fhi), above=True, margin=0.1 * ctx.last_atr) if after < ctx.n else None
        brk_dn = _close_beyond(ctx, after, _const(flo), above=False, margin=0.1 * ctx.last_atr) if after < ctx.n else None
        good, bad = (brk_up, brk_dn) if bull else (brk_dn, brk_up)
        if good is not None and (bad is None or good < bad):
            status, add_, i_det = "confirmed", 12, good
            confirm = f"Confirmed: close {'above' if bull else 'below'} the flag ({fhi if bull else flo:.2f})."
        elif bad is not None:
            status, add_, i_det = "failed", -25, bad
            confirm = f"Failed: price left the flag {'downward' if bull else 'upward'} (beyond {flo if bull else fhi:.2f})."
        else:
            status, add_, i_det = "developing", 0, fe
            confirm = (f"Needs a close {'above' if bull else 'below'} {fhi if bull else flo:.2f}; "
                       f"a close {'below' if bull else 'above'} {flo if bull else fhi:.2f} invalidates it.")
        target = (fhi + pole) if bull else (flo - pole)
        conf = 50 + 15 * (1 - retr / 0.5) + add_
        name = "bull_flag" if bull else "bear_flag"
        out.append(_item(ctx, name, "chart", "bullish" if bull else "bearish", status, i_det, conf,
                         f"Pole of {pole:.2f} ({pole / ctx.atr[pe]:.1f} ATR) in {pe - ps} bars, then a {fe - fs + 1}-bar "
                         f"consolidation between {flo:.2f} and {fhi:.2f} that retraced {retr:.0%} of the pole.",
                         confirm, [{"label": "flag high", "price": fhi}, {"label": "flag low", "price": flo},
                                   {"label": "measured objective", "price": target}],
                         t_start=ctx.ts(ps), invalidation=flo if bull else fhi, topic=name))
    return out


def _cup_handle(ctx: Ctx, sw: list[dict[str, Any]], recent: int) -> list[dict[str, Any]]:
    highs = [s for s in sw if s["kind"] == "high"]
    min_cup = 15 if ctx.tf in ("1d", "1w") else 25
    for b in range(len(highs) - 1, 0, -1):
        rr = highs[b]
        if rr["i"] < ctx.n - recent:
            break
        for a in range(b - 1, -1, -1):
            lr = highs[a]
            span = rr["i"] - lr["i"]
            if span < min_cup:
                continue
            seg_lo = ctx.l[lr["i"]:rr["i"] + 1]
            bot_i = lr["i"] + int(seg_lo.argmin())
            bottom = float(seg_lo.min())
            rim = min(lr["price"], rr["price"])
            depth = rim - bottom
            if depth < 3 * ctx.atr[rr["i"]] or depth / rim > 0.5 or depth / rim < 0.08:
                continue
            if abs(lr["price"] - rr["price"]) > max(0.05 * rim, 1.0 * ctx.atr[rr["i"]]):
                continue
            pos = (bot_i - lr["i"]) / span
            low_third = (seg_lo < bottom + depth / 3).mean()
            if not 0.25 <= pos <= 0.75 or low_third < 0.2:
                continue  # V-shapes are not cups
            after = slice(rr["i"] + 1, ctx.n)
            if after.start >= ctx.n:
                continue
            h_lo = float(ctx.l[after].min())
            pull = (rr["price"] - h_lo) / depth
            brk = _close_beyond(ctx, rr["i"] + 1, _const(rr["price"]), above=True, margin=0.1 * ctx.last_atr)
            fail = _close_beyond(ctx, rr["i"] + 1, _const(bottom + depth / 2), above=False, margin=0)
            if fail is not None and (brk is None or fail < brk):
                status, add_ = "failed", -25
                confirm = f"Failed: price fell below the cup's midpoint ({bottom + depth / 2:.2f})."
            elif brk is not None:
                status, add_ = "confirmed", 12
                confirm = f"Confirmed: close above the right rim {rr['price']:.2f}."
            elif ctx.n - 1 - rr["i"] < 3:
                status, add_ = "developing", -5
                confirm = f"Handle not formed yet; a shallow pullback then a close above {rr['price']:.2f} would complete it."
            else:
                status, add_ = "developing", 0
                confirm = (f"Handle forming (pullback {pull:.0%} of cup depth); needs a close above the rim "
                           f"{rr['price']:.2f}. A drop below {bottom + depth / 2:.2f} invalidates it.")
            if pull > 0.5 and status != "confirmed":
                continue
            conf = 50 + 15 * (1 - abs(pos - 0.5) * 2) + 10 * min(1.0, low_third / 0.4) + add_
            return [_item(ctx, "cup_and_handle", "chart", "bullish", status, brk if brk is not None else rr["i"], conf,
                          f"Rounded base over {span} bars: rims {lr['price']:.2f} / {rr['price']:.2f}, bottom {bottom:.2f} "
                          f"({depth / rim:.0%} deep) near the middle of the cup, {low_third:.0%} of bars in its lower third.",
                          confirm, [{"label": "left rim", "price": lr["price"]}, {"label": "cup bottom", "price": bottom},
                                    {"label": "right rim", "price": rr["price"]},
                                    {"label": "measured objective", "price": rr["price"] + depth}],
                          t_start=ctx.ts(lr["i"]), invalidation=bottom + depth / 2)]
    return []


# ------------------------------------------------------------------ structure
def structure(ctx: Ctx, sw: list[dict[str, Any]], breaks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    highs = [s for s in sw if s["kind"] == "high"][-2:]
    lows = [s for s in sw if s["kind"] == "low"][-2:]
    if len(highs) == 2 and len(lows) == 2:
        hh, hl = highs[1]["price"] > highs[0]["price"], lows[1]["price"] > lows[0]["price"]
        last = max(highs[1]["i"], lows[1]["i"])
        lv = [{"label": "last high", "price": highs[1]["price"]}, {"label": "last low", "price": lows[1]["price"]}]
        if hh and hl:
            out.append(_item(ctx, "hh_hl", "structure", "bullish", "confirmed", last, 62,
                             f"Swing highs {highs[0]['price']:.2f} -> {highs[1]['price']:.2f} and lows {lows[0]['price']:.2f} "
                             f"-> {lows[1]['price']:.2f} are both rising.",
                             f"The structure stays bullish while price holds above the last higher low {lows[1]['price']:.2f}.",
                             lv, t_start=ctx.ts(min(highs[0]["i"], lows[0]["i"])), invalidation=lows[1]["price"],
                             topic="hh_hl"))
        elif not hh and not hl:
            out.append(_item(ctx, "lh_ll", "structure", "bearish", "confirmed", last, 62,
                             f"Swing highs {highs[0]['price']:.2f} -> {highs[1]['price']:.2f} and lows {lows[0]['price']:.2f} "
                             f"-> {lows[1]['price']:.2f} are both falling.",
                             f"The structure stays bearish while price holds below the last lower high {highs[1]['price']:.2f}.",
                             lv, t_start=ctx.ts(min(highs[0]["i"], lows[0]["i"])), invalidation=highs[1]["price"],
                             topic="lh_ll"))
    for b in breaks[-3:]:
        typ = b["type"].lower()
        out.append(_item(ctx, typ, "structure", b["direction"], "confirmed", b["i"], 58 if typ == "bos" else 55,
                         b["explanation"],
                         "Confirmed on a close. Follow-through (a new swing in the same direction) strengthens it."
                         if typ == "bos" else "A CHOCH is an early warning; a BOS in the same direction confirms a reversal.",
                         [{"label": "broken level", "price": b["price"]}], topic=typ))
    # trend reversal: CHOCH followed by a BOS in the same direction
    for j in range(len(breaks) - 1, 0, -1):
        if breaks[j]["type"] == "BOS" and breaks[j - 1]["type"] == "CHOCH" and breaks[j]["direction"] == breaks[j - 1]["direction"]:
            if breaks[j]["i"] >= ctx.n - 60:
                d = breaks[j]["direction"]
                out.append(_item(ctx, "trend_reversal", "structure", d, "confirmed", breaks[j]["i"], 66,
                                 f"Change of character at {breaks[j - 1]['price']:.2f} followed by a break of structure at "
                                 f"{breaks[j]['price']:.2f} in the same ({d}) direction.",
                                 "Reversal confirmed by CHOCH + BOS; it fails if price closes back through the CHOCH level.",
                                 [{"label": "CHOCH level", "price": breaks[j - 1]["price"]},
                                  {"label": "BOS level", "price": breaks[j]["price"]}],
                                 t_start=breaks[j - 1]["t"], invalidation=breaks[j - 1]["price"], topic="trend_reversal"))
            break
    if breaks and breaks[-1]["type"] == "CHOCH" and breaks[-1]["i"] >= ctx.n - 30:
        b = breaks[-1]
        out.append(_item(ctx, "trend_reversal", "structure", b["direction"], "awaiting_confirmation", b["i"], 45,
                         f"Change of character ({b['direction']}) at {b['price']:.2f}: the first break against the prior trend.",
                         f"Potential reversal: needs a break of structure in the {b['direction']} direction to confirm.",
                         [{"label": "CHOCH level", "price": b["price"]}], topic="trend_reversal"))
    out += _range_events(ctx)
    return out


def _range_events(ctx: Ctx, win: int = 20) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if ctx.n < win + 30:
        return out
    c, h, lo = ctx.c, ctx.h, ctx.l
    # consolidation: tight recent range and contracting ATR
    rh, rl = float(h[-win:].max()), float(lo[-win:].min())
    atr_now, atr_ref = float(ctx.atr[-1]), float(np.nanmean(ctx.atr[-80:-win])) if ctx.n > 80 else float(np.nanmean(ctx.atr))
    if (rh - rl) <= 4 * atr_ref and atr_now < 0.85 * atr_ref:
        out.append(_item(ctx, "consolidation", "structure", "neutral", "developing", ctx.n - 1,
                         50 + 20 * (1 - atr_now / max(atr_ref, 1e-9)),
                         f"The last {win} bars stayed between {rl:.2f} and {rh:.2f} ({(rh - rl) / atr_ref:.1f}x the earlier ATR) "
                         f"and ATR contracted to {atr_now / atr_ref:.0%} of its earlier level.",
                         f"A close above {rh:.2f} or below {rl:.2f} with rising volume would end the consolidation.",
                         [{"label": "range high", "price": rh}, {"label": "range low", "price": rl}],
                         t_start=ctx.ts(ctx.n - win), topic="consolidation"))
    # breakout / false breakout over the last 8 bars versus the prior range
    for i in range(ctx.n - 8, ctx.n):
        ref_h, ref_l = float(h[i - win:i].max()), float(lo[i - win:i].min())
        up, dn = c[i] > ref_h + 0.1 * ctx.atr[i], c[i] < ref_l - 0.1 * ctx.atr[i]
        if not (up or dn):
            continue
        lvl = ref_h if up else ref_l
        back = [j for j in range(i + 1, min(ctx.n, i + 4)) if (up and c[j] < lvl) or (dn and c[j] > lvl)]
        rv = ctx.rvol(i)
        vol_txt = f" on {rv:.1f}x average volume" if rv else ""
        if back:
            out.append(_item(ctx, "false_breakout", "structure", "bearish" if up else "bullish", "confirmed", back[0], 58,
                             f"Close {c[i]:.2f} broke {'above' if up else 'below'} the {win}-bar range "
                             f"({lvl:.2f}){vol_txt}, but {back[0] - i} bar(s) later price closed back inside.",
                             "A failed break often traps traders on the wrong side; the opposite side of the range becomes "
                             "the next reference.",
                             [{"label": "range high", "price": ref_h}, {"label": "range low", "price": ref_l}],
                             t_start=ctx.ts(i), topic="false_breakout"))
        else:
            ok_vol = rv is not None and rv >= 1.3
            out.append(_item(ctx, "breakout", "structure", "bullish" if up else "bearish",
                             "confirmed" if ok_vol else "awaiting_confirmation", i, 55 + (12 if ok_vol else 0),
                             f"Close {c[i]:.2f} broke {'above' if up else 'below'} the prior {win}-bar range ({lvl:.2f}){vol_txt}.",
                             ("Volume confirms the break; it fails on a close back " + ("below" if up else "above") + f" {lvl:.2f}.")
                             if ok_vol else f"Volume did not confirm (needs >= 1.3x average); a close back "
                                            f"{'below' if up else 'above'} {lvl:.2f} would make it a false breakout.",
                             [{"label": "broken level", "price": lvl}], t_start=ctx.ts(i - win),
                             invalidation=lvl, topic="breakout"))
        break
    return out


def _mark_objectives(ctx: Ctx, items: list[dict[str, Any]]) -> None:
    """A confirmed chart pattern whose measured objective was already traded is mostly spent."""
    ts = ctx.df.index.map(lambda x: int(x.timestamp())).to_numpy()
    for it in items:
        if it["category"] != "chart" or it["status"] != "confirmed":
            continue
        obj = next((lv["price"] for lv in it["levels"] if lv["label"] == "measured objective"), None)
        if obj is None:
            continue
        after = ts > it["t"]
        hit = (ctx.h[after] >= obj).any() if it["bias"] == "bullish" else (ctx.l[after] <= obj).any()
        if hit:
            it["status"] = "objective_reached"
            it["confirmation"] = (f"Completed: price already reached the measured objective {obj:.2f}; the pattern has "
                                  "largely played out.")


# ------------------------------------------------------------------ interpretation
CAT_WEIGHT = {"chart": 1.0, "structure": 0.8, "candlestick": 0.45}
STATUS_WEIGHT = {"confirmed": 1.0, "developing": 0.55, "awaiting_confirmation": 0.45, "failed": 0.0,
                 "objective_reached": 0.25}


def interpret(items: list[dict[str, Any]], n_bars: int) -> dict[str, Any]:
    """Combine detections into one reading; conflicts are reported, never hidden."""
    bull: list[tuple[float, dict[str, Any]]] = []
    bear: list[tuple[float, dict[str, Any]]] = []
    for it in items:
        if it["bias"] not in ("bullish", "bearish") or it["status"] == "failed":
            continue
        half_life = 10 if it["category"] == "candlestick" else 30
        w = CAT_WEIGHT[it["category"]] * STATUS_WEIGHT[it["status"]] * it["confidence"] / 100 * \
            math.exp(-it["bars_ago"] / half_life * math.log(2))
        if w < 0.03:
            continue
        (bull if it["bias"] == "bullish" else bear).append((w, it))
    # A failed pattern is itself information about the opposite side.
    failed = [it for it in items if it["status"] == "failed" and it["bars_ago"] <= 30 and it["category"] == "chart"]
    for it in failed:
        w = 0.3 * math.exp(-it["bars_ago"] / 30 * math.log(2))
        (bear if it["bias"] == "bullish" else bull).append((w, {**it, "name": f"Failed {it['name']}"}))
    b, s = sum(w for w, _ in bull), sum(w for w, _ in bear)
    tot = b + s
    net = (b - s) / (tot + 0.5)
    if net >= 0.45 and b >= 1.0:
        label = "strongly_bullish"
    elif net >= 0.15:
        label = "moderately_bullish"
    elif net <= -0.45 and s >= 1.0:
        label = "strongly_bearish"
    elif net <= -0.15:
        label = "moderately_bearish"
    else:
        label = "neutral"
    bull.sort(key=lambda x: -x[0])
    bear.sort(key=lambda x: -x[0])
    conflict = None
    if b > 0.15 and s > 0.15 and min(b, s) >= 0.35 * max(b, s):
        conflict = (f"Conflicting signals: bullish evidence ({', '.join(x['name'] for _, x in bull[:3])}) and bearish "
                    f"evidence ({', '.join(x['name'] for _, x in bear[:3])}) carry similar weight. The chart does not give "
                    "a clean directional read; waiting for one side to be confirmed or invalidated is the cautious reading.")
    elif b > 0.15 and s > 0.15:
        minor = bear if b > s else bull
        conflict = (f"Minor opposing signals: {', '.join(x['name'] for _, x in minor[:3])} point the other way and are "
                    "outweighed for now.")
    texts = {
        "strongly_bullish": "Several confirmed bullish patterns and structure agree.",
        "moderately_bullish": "Bullish evidence outweighs bearish evidence, but not decisively.",
        "neutral": "No side dominates: signals are weak, unconfirmed or offset each other.",
        "moderately_bearish": "Bearish evidence outweighs bullish evidence, but not decisively.",
        "strongly_bearish": "Several confirmed bearish patterns and structure agree.",
    }
    if not bull and not bear:
        texts["neutral"] = "No active patterns on this timeframe: there is nothing to interpret, which is itself neutral."
    return {
        "label": label, "net": round(net, 3), "bullish_weight": round(b, 3), "bearish_weight": round(s, 3),
        "summary": texts[label], "conflict": conflict,
        "bullish": [x["name"] for _, x in bull[:6]], "bearish": [x["name"] for _, x in bear[:6]],
        "method": "Weighted sum of active detections: category weight (chart 1.0, structure 0.8, candle 0.45) x status "
                  "(confirmed 1.0, developing 0.55, awaiting 0.45, failed 0) x confidence x recency half-life (candles 10 "
                  "bars, others 30). Failed chart patterns count 0.3 for the opposite side.",
    }


def detect_all(df: pd.DataFrame, tf: str, breaks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Run every detector. `breaks` = chart_analysis.structure_breaks output (with bar index `i`)."""
    df = df[~df.index.duplicated()].sort_index()
    if len(df) < 30:
        return {"items": [], "interpretation": interpret([], len(df)),
                "warnings": [f"Only {len(df)} bars: at least 30 are needed for pattern detection."]}
    ctx = Ctx(df, tf)
    k = PIVOT_K.get(tf, 3)
    sw = swings(ctx, k)
    tol = 0.75 * ctx.last_atr
    recent = max(40, min(120, ctx.n // 3))
    if breaks is None:
        from app.services.chart_analysis import structure_breaks
        from app.services.chart_analysis import swings as ca_swings
        breaks = structure_breaks(df, ca_swings(df, k), k, tf)
    items = candlesticks(ctx)
    items += _tops_bottoms(ctx, sw, tol, recent) + _head_shoulders(ctx, sw, tol, recent)
    items += _converging(ctx, sw, tol, recent) + _flags(ctx) + _cup_handle(ctx, sw, recent)
    items += structure(ctx, sw, breaks)
    _mark_objectives(ctx, items)
    # newest first; keep the latest 3 per candlestick type
    items.sort(key=lambda x: (x["bars_ago"], -x["confidence"]))
    seen: dict[str, int] = {}
    kept = []
    for it in items:
        seen[it["type"]] = seen.get(it["type"], 0) + 1
        if it["category"] == "candlestick" and seen[it["type"]] > 3:
            continue
        kept.append(it)
    warnings = []
    if ctx.n < 120:
        warnings.append(f"{ctx.n} bars: chart patterns need a longer history to be reliable; few may be found.")
    if not (ctx.v > 0).any():
        warnings.append("No volume data: volume confirmation is unavailable.")
    return {"items": kept, "interpretation": interpret(kept, ctx.n), "swings_used": len(sw), "tolerance": _r(tol),
            "warnings": warnings,
            "notes": ["Confidence is a 0-100 rule score for the quality of the geometric fit and confirmation; it is not a "
                      "probability that the pattern will work.",
                      "Chart patterns use confirmed swing pivots only, so the most recent bars cannot yet form pivots."]}
