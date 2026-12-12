"""Advanced chart analysis computed from OHLCV bars only.

Market structure (swings, HH/HL/LH/LL, BOS, CHOCH), support/resistance zones, trendlines, liquidity estimates (equal
highs/lows, untested swing pools, sweeps), Smart Money Concepts (fair value gaps / imbalances, order blocks, breakers,
mitigation, premium/discount), candlestick patterns and volume (VWAP, RVOL, spikes, volume profile).

IMPORTANT: no order-book or order-flow data is used. Liquidity "pools" and "stop clusters" are ESTIMATES of where
resting orders commonly sit (beyond obvious highs/lows); actual institutional orders are not visible here. Every
object carries `basis` = "observed" (directly in the bars) or "estimated" (an inference from price structure)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from app.services import indicators as ind

PIVOT_K = {"1m": 3, "5m": 3, "15m": 3, "1h": 3, "4h": 3, "1d": 3, "1w": 2}


def _t(ix: pd.Timestamp) -> int:
    return int(ix.timestamp())


def _r(x: float) -> float:
    return float(round(x, 6))


def swings(df: pd.DataFrame, k: int) -> list[dict[str, Any]]:
    """Confirmed pivots: a high (low) that is the extreme of k bars on each side. Labeled vs the previous pivot."""
    hi, lo = df["high"].to_numpy(), df["low"].to_numpy()
    out: list[dict[str, Any]] = []
    last_h = last_l = None
    for i in range(k, len(df) - k):
        if hi[i] == hi[i - k:i + k + 1].max() and (hi[i] > hi[i - k:i]).all():
            lab = None if last_h is None else ("HH" if hi[i] > last_h else "LH")
            out.append({"i": i, "t": _t(df.index[i]), "price": _r(hi[i]), "kind": "high", "label": lab})
            last_h = hi[i]
        if lo[i] == lo[i - k:i + k + 1].min() and (lo[i] < lo[i - k:i]).all():
            lab = None if last_l is None else ("HL" if lo[i] > last_l else "LL")
            out.append({"i": i, "t": _t(df.index[i]), "price": _r(lo[i]), "kind": "low", "label": lab})
            last_l = lo[i]
    return out


def trend_from_swings(sw: list[dict[str, Any]]) -> dict[str, Any]:
    highs = [s for s in sw if s["kind"] == "high"][-2:]
    lows = [s for s in sw if s["kind"] == "low"][-2:]
    if len(highs) < 2 or len(lows) < 2:
        return {"trend": "undetermined", "explanation": "Not enough confirmed swing points."}
    hh, hl = highs[1]["price"] > highs[0]["price"], lows[1]["price"] > lows[0]["price"]
    if hh and hl:
        return {"trend": "bullish", "explanation": "Higher high and higher low: bullish market structure."}
    if not hh and not hl:
        return {"trend": "bearish", "explanation": "Lower high and lower low: bearish market structure."}
    return {"trend": "range", "explanation": "Mixed swings (e.g. higher low with lower high): ranging / contracting."}


def structure_breaks(df: pd.DataFrame, sw: list[dict[str, Any]], k: int, tf: str) -> list[dict[str, Any]]:
    """BOS = close beyond the last swing in the trend's direction; CHOCH = first close beyond the opposite swing."""
    close = df["close"].to_numpy()
    by_confirm: dict[int, list[dict[str, Any]]] = {}
    for s in sw:
        by_confirm.setdefault(s["i"] + k, []).append(s)  # a pivot is only known k bars later
    last_high = last_low = None
    state = 0  # +1 bullish, -1 bearish
    events: list[dict[str, Any]] = []
    for i in range(len(df)):
        for s in by_confirm.get(i, []):
            if s["kind"] == "high":
                last_high = s
            else:
                last_low = s
        if last_high is not None and close[i] > last_high["price"]:
            typ = "CHOCH" if state == -1 else "BOS"
            events.append({"type": typ, "direction": "bullish", "t": _t(df.index[i]), "price": last_high["price"],
                           "from_t": last_high["t"], "i": i, "timeframe": tf, "basis": "observed",
                           "explanation": (f"Close {close[i]:.2f} broke above the swing high {last_high['price']:.2f}. "
                                           + ("First break against the prior bearish structure: change of character."
                                              if typ == "CHOCH" else "Continuation of bullish structure."))})
            state, last_high = 1, None
        elif last_low is not None and close[i] < last_low["price"]:
            typ = "CHOCH" if state == 1 else "BOS"
            events.append({"type": typ, "direction": "bearish", "t": _t(df.index[i]), "price": last_low["price"],
                           "from_t": last_low["t"], "i": i, "timeframe": tf, "basis": "observed",
                           "explanation": (f"Close {close[i]:.2f} broke below the swing low {last_low['price']:.2f}. "
                                           + ("First break against the prior bullish structure: change of character."
                                              if typ == "CHOCH" else "Continuation of bearish structure."))})
            state, last_low = -1, None
    return events


def sr_zones(sw: list[dict[str, Any]], atr: float, price: float, tf: str) -> list[dict[str, Any]]:
    pts = sorted(sw, key=lambda s: s["price"])
    tol = max(atr * 0.5, price * 0.002)
    clusters: list[list[dict[str, Any]]] = []
    for p in pts:
        if clusters and p["price"] - clusters[-1][-1]["price"] <= tol:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    zones = []
    for c in clusters:
        if len(c) < 2:
            continue
        lo, hi = min(x["price"] for x in c), max(x["price"] for x in c)
        mid = (lo + hi) / 2
        zones.append({"type": "support" if mid < price else "resistance", "low": _r(lo), "high": _r(hi), "touches": len(c),
                      "last_t": max(x["t"] for x in c), "timeframe": tf, "basis": "observed",
                      "explanation": f"{len(c)} swing points between {lo:.2f} and {hi:.2f}; price reacted here before."})
    zones.sort(key=lambda z: abs((z["low"] + z["high"]) / 2 - price))
    return zones[:8]


def trendlines(df: pd.DataFrame, sw: list[dict[str, Any]], tf: str) -> list[dict[str, Any]]:
    out = []
    last_t = _t(df.index[-1])
    for kind, name in (("low", "rising support trendline"), ("high", "falling resistance trendline")):
        pts = [s for s in sw if s["kind"] == kind][-2:]
        if len(pts) < 2 or pts[1]["t"] == pts[0]["t"]:
            continue
        a, b = pts
        slope = (b["price"] - a["price"]) / (b["i"] - a["i"])
        if (kind == "low" and slope <= 0) or (kind == "high" and slope >= 0):
            continue
        end_price = b["price"] + slope * (len(df) - 1 - b["i"])
        out.append({"type": name, "points": [{"t": a["t"], "price": a["price"]}, {"t": last_t, "price": _r(end_price)}],
                    "timeframe": tf, "basis": "observed",
                    "explanation": f"Line through the last two swing {kind}s ({a['price']:.2f} -> {b['price']:.2f}), "
                                   f"projected to {end_price:.2f} at the last bar."})
    return out


def liquidity(df: pd.DataFrame, sw: list[dict[str, Any]], atr: float, tf: str) -> dict[str, list[dict[str, Any]]]:
    hi, lo, close = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    tol = max(atr * 0.1, close[-1] * 0.0005)
    highs = [s for s in sw if s["kind"] == "high"]
    lows = [s for s in sw if s["kind"] == "low"]
    eq: list[dict[str, Any]] = []
    for group, side in ((highs, "equal_highs"), (lows, "equal_lows")):
        for a_i in range(len(group)):
            for b_i in range(a_i + 1, len(group)):
                a, b = group[a_i], group[b_i]
                if abs(a["price"] - b["price"]) <= tol:
                    eq.append({"type": side, "price": _r((a["price"] + b["price"]) / 2), "t1": a["t"], "t2": b["t"],
                               "timeframe": tf, "basis": "observed",
                               "explanation": f"Two swing {'highs' if side == 'equal_highs' else 'lows'} within {tol:.2f} "
                                              "of each other: a level many traders watch."})
    pools, sweeps = [], []
    for s in highs + lows:
        after_hi, after_lo, after_c = hi[s["i"] + 1:], lo[s["i"] + 1:], close[s["i"] + 1:]
        if s["kind"] == "high":
            breached = np.where(after_hi > s["price"])[0]
        else:
            breached = np.where(after_lo < s["price"])[0]
        if len(breached) == 0:
            pools.append({"type": "buy_side_liquidity" if s["kind"] == "high" else "sell_side_liquidity",
                          "price": s["price"], "t": s["t"], "timeframe": tf, "basis": "estimated",
                          "explanation": ("Untested swing high: stop orders of short sellers and breakout buy orders are "
                                          "commonly placed just above such levels (estimate - no order data)."
                                          if s["kind"] == "high" else
                                          "Untested swing low: long stop-losses and breakdown sell orders are commonly "
                                          "placed just below such levels (estimate - no order data).")})
        else:
            j = int(breached[0])
            closed_back = (after_c[j] < s["price"]) if s["kind"] == "high" else (after_c[j] > s["price"])
            if closed_back:
                sweeps.append({"type": "buy_side_sweep" if s["kind"] == "high" else "sell_side_sweep", "price": s["price"],
                               "t": _t(df.index[s["i"] + 1 + j]), "timeframe": tf, "basis": "observed",
                               "explanation": f"Price traded {'above' if s['kind'] == 'high' else 'below'} the swing at "
                                              f"{s['price']:.2f} but closed back inside: a liquidity sweep / stop run."})
    pools.sort(key=lambda p: abs(p["price"] - close[-1]))
    return {"equal_levels": eq[-10:], "pools": pools[:10], "sweeps": sweeps[-10:]}


def fvgs(df: pd.DataFrame, tf: str) -> list[dict[str, Any]]:
    hi, lo = df["high"].to_numpy(), df["low"].to_numpy()
    out = []
    for i in range(2, len(df)):
        for direction, cond, top, bot in (("bullish", lo[i] > hi[i - 2], lo[i], hi[i - 2]),
                                          ("bearish", hi[i] < lo[i - 2], lo[i - 2], hi[i])):
            if not cond:
                continue
            later_lo, later_hi = lo[i + 1:], hi[i + 1:]
            if direction == "bullish":
                touched, filled = (later_lo < top).any(), (later_lo <= bot).any()
            else:
                touched, filled = (later_hi > bot).any(), (later_hi >= top).any()
            state = "filled" if filled else "mitigated" if touched else "open"
            out.append({"type": "fair_value_gap", "direction": direction, "low": _r(bot), "high": _r(top),
                        "t": _t(df.index[i - 1]), "state": state, "timeframe": tf, "basis": "observed",
                        "explanation": f"{direction.capitalize()} 3-candle imbalance: no overlap between candle 1 and "
                                       f"candle 3 ({bot:.2f}-{top:.2f}); {state}."})
    return [g for g in out if g["state"] != "filled"][-12:]


def order_blocks(df: pd.DataFrame, breaks: list[dict[str, Any]], tf: str) -> list[dict[str, Any]]:
    o, c, hi, lo = (df[x].to_numpy() for x in ("open", "close", "high", "low"))
    out = []
    for b in breaks:
        i = b["i"]
        start = max(0, i - 15)
        j = None
        for x in range(i - 1, start - 1, -1):
            if (b["direction"] == "bullish" and c[x] < o[x]) or (b["direction"] == "bearish" and c[x] > o[x]):
                j = x
                break
        if j is None:
            continue
        top, bot = hi[j], lo[j]
        later_c, later_lo, later_hi = c[i + 1:], lo[i + 1:], hi[i + 1:]
        if b["direction"] == "bullish":
            broken = (later_c < bot).any()
            mitigated = (later_lo <= top).any()
        else:
            broken = (later_c > top).any()
            mitigated = (later_hi >= bot).any()
        kind = "breaker_block" if broken else "order_block"
        out.append({"type": kind, "direction": b["direction"] if not broken else
                    ("bearish" if b["direction"] == "bullish" else "bullish"),
                    "low": _r(bot), "high": _r(top), "t": _t(df.index[j]), "mitigated": bool(mitigated),
                    "timeframe": tf, "basis": "estimated",
                    "explanation": (f"Last opposite candle before the {b['type']} at {b['price']:.2f}. "
                                    + ("Price later closed through it, so it is treated as a breaker (flipped role)."
                                       if broken else ("Price has returned into it (mitigated)." if mitigated
                                                       else "Price has not returned to it yet.")))})
    return out[-10:]


def premium_discount(sw: list[dict[str, Any]], price: float, tf: str) -> dict[str, Any] | None:
    highs = [s for s in sw if s["kind"] == "high"][-3:]
    lows = [s for s in sw if s["kind"] == "low"][-3:]
    if not highs or not lows:
        return None
    top, bot = max(h["price"] for h in highs), min(lo["price"] for lo in lows)
    if top <= bot:
        return None
    eq = (top + bot) / 2
    pos = (price - bot) / (top - bot)
    return {"range_high": _r(top), "range_low": _r(bot), "equilibrium": _r(eq), "position": _r(pos),
            "zone": "premium" if price > eq else "discount", "timeframe": tf, "basis": "observed",
            "explanation": f"Price sits at {pos:.0%} of the recent dealing range {bot:.2f}-{top:.2f}: "
                           f"{'premium (upper half)' if price > eq else 'discount (lower half)'}."}


def candle_patterns(df: pd.DataFrame, tf: str, lookback: int = 60) -> list[dict[str, Any]]:
    o, h, lo, c = (df[x].to_numpy() for x in ("open", "high", "low", "close"))
    out = []
    start = max(2, len(df) - lookback)
    sma20 = df["close"].rolling(20).mean().to_numpy()

    def add(i: int, name: str, bias: str, why: str) -> None:
        out.append({"type": name, "bias": bias, "t": _t(df.index[i]), "price": _r(c[i]), "timeframe": tf,
                    "basis": "observed", "explanation": why})

    for i in range(start, len(df)):
        rng = h[i] - lo[i]
        if rng <= 0:
            continue
        body = abs(c[i] - o[i])
        upper, lower = h[i] - max(c[i], o[i]), min(c[i], o[i]) - lo[i]
        down_ctx = not math.isnan(sma20[i]) and c[i] < sma20[i]
        up_ctx = not math.isnan(sma20[i]) and c[i] > sma20[i]
        if body <= 0.1 * rng:
            add(i, "doji", "neutral", "Open and close nearly equal: indecision.")
        elif lower >= 2 * body and upper <= 0.3 * body + 0.1 * rng and down_ctx:
            add(i, "hammer", "bullish", "Long lower wick after weakness: buyers rejected lower prices.")
        elif upper >= 2 * body and lower <= 0.3 * body + 0.1 * rng and up_ctx:
            add(i, "shooting_star", "bearish", "Long upper wick after strength: sellers rejected higher prices.")
        po, pc = o[i - 1], c[i - 1]
        if c[i] > o[i] and pc < po and c[i] >= po and o[i] <= pc and body > abs(pc - po):
            add(i, "bullish_engulfing", "bullish", "Up candle's body engulfs the prior down candle's body.")
        if c[i] < o[i] and pc > po and c[i] <= po and o[i] >= pc and body > abs(pc - po):
            add(i, "bearish_engulfing", "bearish", "Down candle's body engulfs the prior up candle's body.")
        if h[i] < h[i - 1] and lo[i] > lo[i - 1]:
            add(i, "inside_bar", "neutral", "Range fully inside the previous candle: contraction before expansion.")
        o2, c2 = o[i - 2], c[i - 2]
        mid_small = abs(c[i - 1] - o[i - 1]) < 0.3 * abs(c2 - o2)
        if c2 < o2 and mid_small and c[i] > o[i] and c[i] > (o2 + c2) / 2:
            add(i, "morning_star", "bullish", "Down candle, small indecision candle, then a strong up close.")
        if c2 > o2 and mid_small and c[i] < o[i] and c[i] < (o2 + c2) / 2:
            add(i, "evening_star", "bearish", "Up candle, small indecision candle, then a strong down close.")
        if all(c[x] > o[x] for x in (i - 2, i - 1, i)) and c[i] > c[i - 1] > c[i - 2]:
            add(i, "three_white_soldiers", "bullish", "Three consecutive higher up-closes.")
        if all(c[x] < o[x] for x in (i - 2, i - 1, i)) and c[i] < c[i - 1] < c[i - 2]:
            add(i, "three_black_crows", "bearish", "Three consecutive lower down-closes.")
    return out[-25:]


def volume_analysis(df: pd.DataFrame, tf: str, bins: int = 30) -> dict[str, Any]:
    v = df["volume"].fillna(0)
    if v.sum() <= 0:
        return {"available": False, "reason": "The provider reports no volume for this instrument (e.g. an index)."}
    tp = (df["high"] + df["low"] + df["close"]) / 3
    intraday = tf in ("1m", "5m", "15m", "1h", "4h")
    if intraday:
        day = df.index.tz_convert("America/New_York").date if df.index.tz is not None else df.index.date
        grp = pd.Series(day, index=df.index)
        vwap = (tp * v).groupby(grp).cumsum() / v.groupby(grp).cumsum().replace(0, np.nan)
        vwap_kind = "session VWAP (resets each New York trading day)"
    else:
        start = max(0, len(df) - 60)
        seg_v, seg_tp = v.iloc[start:], tp.iloc[start:]
        vwap = pd.Series(np.nan, index=df.index)
        vwap.iloc[start:] = (seg_tp * seg_v).cumsum() / seg_v.cumsum().replace(0, np.nan)
        vwap_kind = f"VWAP anchored {len(seg_v)} bars back"
    rvol = ind.relative_volume(v)
    spikes = [{"t": _t(ix), "rvol": _r(r), "price": _r(df["close"].loc[ix]), "timeframe": tf, "basis": "observed",
               "explanation": f"Volume {r:.1f}x its 20-bar average."}
              for ix, r in rvol.items() if not math.isnan(r) and r >= 2.0][-15:]
    lo, hi = float(df["low"].min()), float(df["high"].max())
    edges = np.linspace(lo, hi, bins + 1)
    prof = np.zeros(bins)
    for blo, bhi, vol in zip(df["low"].to_numpy(), df["high"].to_numpy(), v.to_numpy(), strict=True):
        if vol <= 0:
            continue
        a = np.searchsorted(edges, blo, side="right") - 1
        b = np.searchsorted(edges, bhi, side="left")
        a, b = max(0, a), min(bins, max(b, a + 1))
        prof[a:b] += vol / (b - a)
    poc_i = int(prof.argmax())
    order = np.argsort(prof)[::-1]
    acc, va = 0.0, []
    for k in order:
        va.append(k)
        acc += prof[k]
        if acc >= 0.7 * prof.sum():
            break
    return {
        "available": True, "vwap_kind": vwap_kind,
        "vwap": [{"t": _t(ix), "value": _r(x)} for ix, x in vwap.items() if not math.isnan(x)],
        "rvol_last": _r(rvol.iloc[-1]) if not math.isnan(rvol.iloc[-1]) else None,
        "spikes": spikes,
        "profile": [{"low": _r(edges[i]), "high": _r(edges[i + 1]), "volume": _r(prof[i])} for i in range(bins)],
        "poc": _r((edges[poc_i] + edges[poc_i + 1]) / 2),
        "value_area_high": _r(edges[max(va) + 1]), "value_area_low": _r(edges[min(va)]),
        "explanation": "Volume profile spreads each bar's volume evenly across its high-low range (an approximation: "
                       "true volume-at-price needs tick data). POC = price bin with the most volume; value area = 70%.",
    }


def analyze(df: pd.DataFrame, tf: str) -> dict[str, Any]:
    if len(df) < 30:
        raise ValueError(f"need at least 30 bars for chart analysis, have {len(df)}")
    df = df[~df.index.duplicated()].sort_index()
    k = PIVOT_K.get(tf, 3)
    atr = float(ind.atr(df).iloc[-1]) if len(df) > 15 else float((df["high"] - df["low"]).mean())
    if math.isnan(atr) or atr <= 0:
        atr = float((df["high"] - df["low"]).mean())
    price = float(df["close"].iloc[-1])
    sw = swings(df, k)
    breaks = structure_breaks(df, sw, k, tf)
    trend = trend_from_swings(sw)
    from app.services import liquidity as liq_mod
    from app.services import patterns as pat_mod

    pat = pat_mod.detect_all(df, tf, breaks)
    liq = liq_mod.build(df, tf, sw, trend["trend"])
    liq["sweeps"] = [x for x in liquidity(df, sw, atr, tf)["sweeps"]]
    for s in sw:
        s["timeframe"], s["basis"] = tf, "observed"
    res = {
        "timeframe": tf, "bars": len(df), "last_t": _t(df.index[-1]), "price": price, "atr": _r(atr),
        "structure": {**trend, "swings": [{k2: v for k2, v in s.items() if k2 != "i"} for s in sw[-40:]],
                      "breaks": [{k2: v for k2, v in b.items() if k2 != "i"} for b in breaks[-15:]]},
        "support_resistance": sr_zones(sw, atr, price, tf),
        "trendlines": trendlines(df, sw, tf),
        "liquidity": liq,
        "smc": {"fair_value_gaps": fvgs(df, tf), "order_blocks": order_blocks(df, breaks, tf),
                "premium_discount": premium_discount(sw, price, tf)},
        "patterns": pat["items"],
        "pattern_analysis": {k2: v for k2, v in pat.items() if k2 != "items"},
        "volume": volume_analysis(df, tf),
        "data_notes": [
            "All objects are computed from OHLCV bars of the selected timeframe.",
            "No order-book, footprint or order-flow data is used. Liquidity pools and order blocks are estimates of "
            "where orders commonly rest - actual institutional orders are not visible.",
            "Swing points need confirmation bars, so the most recent bars cannot yet be swing points.",
        ],
    }
    return res
