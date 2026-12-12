"""Liquidity map from OHLCV bars: where resting orders are COMMONLY ASSUMED to sit, and which levels were already taken.

Nothing here sees real orders. Buy-side liquidity (above highs) and sell-side liquidity (below lows) are estimates
based on where traders typically place stops and breakout orders: obvious swing highs/lows, equal highs/lows, the
previous day's and week's high and low. A level counts as "swept" only when bars actually traded through it.

Each zone carries: layer, side, price range, a 0-100 strength estimate (how obvious/confluent the level is - not a
probability), timeframe, detection time, status (untapped / swept / broken) and an explanation."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.services import indicators as ind

NY = "America/New_York"
LAYERS = {
    "swing_high": "Previous swing high", "swing_low": "Previous swing low", "equal_highs": "Equal highs",
    "equal_lows": "Equal lows", "pdh": "Previous day high", "pdl": "Previous day low", "pwh": "Previous week high",
    "pwl": "Previous week low", "stop_cluster": "Possible stop cluster",
}
BASE_STRENGTH = {"swing_high": 35, "swing_low": 35, "equal_highs": 55, "equal_lows": 55, "pdh": 45, "pdl": 45,
                 "pwh": 55, "pwl": 55, "stop_cluster": 65}


def _r(x: float) -> float:
    return float(round(float(x), 6))


def _session_extremes(df: pd.DataFrame, tf: str) -> dict[str, tuple[float, int] | None]:
    """Previous day / week high and low relative to the session of the last bar (New York dates)."""
    out: dict[str, tuple[float, int] | None] = {"pdh": None, "pdl": None, "pwh": None, "pwl": None}
    idx = df.index.tz_convert(NY) if df.index.tz is not None else df.index.tz_localize("UTC").tz_convert(NY)
    d = df.assign(_date=idx.date, _week=idx.tz_localize(None).to_period("W-FRI"), _t=[int(x.timestamp()) for x in df.index])
    if tf != "1w":
        days = d.groupby("_date")
        if days.ngroups >= 2:
            prev = list(days.groups.keys())[-2]
            g = days.get_group(prev)
            out["pdh"] = (float(g["high"].max()), int(g["_t"].iloc[int(g["high"].to_numpy().argmax())]))
            out["pdl"] = (float(g["low"].min()), int(g["_t"].iloc[int(g["low"].to_numpy().argmin())]))
    weeks = d.groupby("_week")
    if weeks.ngroups >= 2:
        prev = list(weeks.groups.keys())[-2]
        g = weeks.get_group(prev)
        out["pwh"] = (float(g["high"].max()), int(g["_t"].iloc[int(g["high"].to_numpy().argmax())]))
        out["pwl"] = (float(g["low"].min()), int(g["_t"].iloc[int(g["low"].to_numpy().argmin())]))
    return out


def _status(df: pd.DataFrame, t_formed: int, level: float, side: str) -> dict[str, Any]:
    """untapped: never traded through; swept: traded through but closed back (stop run); broken: closed beyond."""
    ts = np.array([int(x.timestamp()) for x in df.index])
    m = ts > t_formed
    hi, lo, cl = df["high"].to_numpy()[m], df["low"].to_numpy()[m], df["close"].to_numpy()[m]
    tt = ts[m]
    through = np.where(hi > level)[0] if side == "buy" else np.where(lo < level)[0]
    if len(through) == 0:
        return {"status": "untapped", "swept_t": None}
    j = int(through[0])
    closed_beyond = (cl[j] > level) if side == "buy" else (cl[j] < level)
    return {"status": "broken" if closed_beyond else "swept", "swept_t": int(tt[j])}


def build(df: pd.DataFrame, tf: str, swings: list[dict[str, Any]], trend: str | None = None) -> dict[str, Any]:
    df = df[~df.index.duplicated()].sort_index()
    if len(df) < 30:
        return {"zones": [], "targets": None, "warnings": [f"Only {len(df)} bars: not enough for a liquidity map."]}
    atr_s = ind.atr(df)
    atr = float(atr_s.iloc[-1]) if len(df) > 15 and atr_s.iloc[-1] > 0 else float((df["high"] - df["low"]).mean())
    price = float(df["close"].iloc[-1])
    tol = max(0.15 * atr, price * 0.0008)
    pad = 0.12 * atr
    vol = df["volume"].to_numpy(dtype=float) if "volume" in df else np.zeros(len(df))
    avg_vol = pd.Series(vol).rolling(20, min_periods=5).mean().to_numpy()
    zones: list[dict[str, Any]] = []

    def add(layer: str, side: str, level: float, t: int, touches: int, why: str, extra: float = 0.0,
            low: float | None = None, high: float | None = None) -> None:
        st = _status(df, t, level, side)
        lo_ = low if low is not None else (level if side == "buy" else level - pad)
        hi_ = high if high is not None else (level + pad if side == "buy" else level)
        zones.append({"id": f"{layer}-{t}-{round(level, 4)}", "layer": layer, "label": LAYERS[layer], "side": side,
                      "level": _r(level), "low": _r(lo_), "high": _r(hi_), "t": t, "touches": touches,
                      "timeframe": tf, "basis": "estimated", **st,
                      "strength": BASE_STRENGTH[layer] + 5 * max(0, touches - 1) + extra,
                      "explanation": why, "confluence": []})

    highs = [s for s in swings if s["kind"] == "high"][-25:]
    lows = [s for s in swings if s["kind"] == "low"][-25:]
    for s in highs + lows:
        side = "buy" if s["kind"] == "high" else "sell"
        i = s.get("i")
        rv = (vol[i] / avg_vol[i - 1]) if i and i > 0 and avg_vol[i - 1] > 0 else None
        add("swing_high" if side == "buy" else "swing_low", side, s["price"], s["t"], 1,
            (f"Swing {'high' if side == 'buy' else 'low'} at {s['price']:.2f}: stops of "
             + ("short sellers and breakout buy orders are commonly placed just above it."
                if side == "buy" else "long positions and breakdown sell orders are commonly placed just below it.")),
            extra=5 if rv and rv >= 1.5 else 0)
    for group, layer, side in ((highs, "equal_highs", "buy"), (lows, "equal_lows", "sell")):
        used: set[int] = set()
        for a in range(len(group)):
            if a in used:
                continue
            cl = [group[a]]
            for b in range(a + 1, len(group)):
                if b not in used and abs(group[b]["price"] - group[a]["price"]) <= tol:
                    cl.append(group[b])
                    used.add(b)
            if len(cl) < 2:
                continue
            used.add(a)
            ps = [x["price"] for x in cl]
            lvl = max(ps) if side == "buy" else min(ps)
            add(layer, side, lvl, max(x["t"] for x in cl), len(cl),
                f"{len(cl)} swing {'highs' if side == 'buy' else 'lows'} within {max(ps) - min(ps):.2f} of each other "
                f"({', '.join(f'{p:.2f}' for p in ps)}): a widely visible level where stop orders tend to accumulate.",
                low=min(ps) - (0 if side == "buy" else pad), high=max(ps) + (pad if side == "buy" else 0))
    for key, (layer, side) in {"pdh": ("pdh", "buy"), "pdl": ("pdl", "sell"), "pwh": ("pwh", "buy"),
                               "pwl": ("pwl", "sell")}.items():
        v = _session_extremes(df, tf)[key]
        if v is None:
            continue
        add(layer, side, v[0], v[1], 1, f"{LAYERS[layer]} {v[0]:.2f}: a reference level many traders mark; "
                                        f"{'buy stops' if side == 'buy' else 'sell stops'} often rest beyond it.")
    # confluence: overlapping zones on the same side reinforce each other
    for z in zones:
        for o in zones:
            if o is z or o["side"] != z["side"]:
                continue
            if o["low"] <= z["high"] + tol and o["high"] >= z["low"] - tol and o["layer"] != z["layer"]:
                z["confluence"].append(o["label"])
        z["confluence"] = sorted(set(z["confluence"]))
        z["strength"] += 6 * len(z["confluence"])
    # possible stop clusters: only where there is evidence (equal levels with >= 3 touches, or equal levels that
    # coincide with the previous day/week extreme)
    for z in [z for z in zones if z["layer"] in ("equal_highs", "equal_lows") and z["status"] == "untapped"]:
        ref = {"Previous day high", "Previous day low", "Previous week high", "Previous week low"} & set(z["confluence"])
        if z["touches"] >= 3 or ref:
            side = z["side"]
            evidence = (f"{z['touches']} equal touches" if z["touches"] >= 3 else "") + \
                       (f"{' and ' if z['touches'] >= 3 else ''}coincides with the {', '.join(sorted(ref)).lower()}" if ref else "")
            zones.append({**z, "id": f"stop_cluster-{z['t']}-{z['level']}", "layer": "stop_cluster",
                          "label": LAYERS["stop_cluster"], "strength": z["strength"] + 10,
                          "low": _r(z["level"] if side == "buy" else z["level"] - 0.3 * atr),
                          "high": _r(z["level"] + 0.3 * atr if side == "buy" else z["level"]),
                          "explanation": f"Possible stop cluster {'above' if side == 'buy' else 'below'} {z['level']:.2f}: "
                                         f"{evidence}. This is an inference from price structure, not observed orders."})
    for z in zones:
        z["strength"] = int(max(5, min(95, round(z["strength"] - (20 if z["status"] != "untapped" else 0)))))
    # dedupe identical layer/level pairs, keep the most recent
    uniq: dict[tuple[str, float], dict[str, Any]] = {}
    for z in sorted(zones, key=lambda x: x["t"]):
        uniq[(z["layer"], round(z["level"], 4))] = z
    zones = sorted(uniq.values(), key=lambda z: abs(z["level"] - price))
    untapped = [z for z in zones if z["status"] == "untapped"]
    swept = [z for z in zones if z["status"] != "untapped"]
    zones = untapped[:24] + sorted(swept, key=lambda z: -(z["swept_t"] or 0))[:12]
    return {"zones": zones, "targets": targets(zones, price, atr, trend, tf), "price": _r(price), "atr": _r(atr),
            "layers": LAYERS, "warnings": [] if len(df) >= 100 else [f"{len(df)} bars: few swing levels are available."],
            "note": "Estimated liquidity from price structure only. No order-book, footprint or institutional order data "
                    "is used; actual resting orders are not visible here."}


def targets(zones: list[dict[str, Any]], price: float, atr: float, trend: str | None, tf: str) -> dict[str, Any]:
    """'Where is price most likely to seek liquidity?' - a transparent ranking, not a probability."""
    above = [z for z in zones if z["status"] == "untapped" and z["side"] == "buy" and z["level"] > price]
    below = [z for z in zones if z["status"] == "untapped" and z["side"] == "sell" and z["level"] < price]

    def rank(z: dict[str, Any]) -> float:
        dist = abs(z["level"] - price) / max(atr, 1e-9)
        bias = 1.15 if (trend == "bullish" and z["side"] == "buy") or (trend == "bearish" and z["side"] == "sell") else 1.0
        return z["strength"] * bias / (1 + 0.35 * dist)

    def view(z: dict[str, Any] | None) -> dict[str, Any] | None:
        if z is None:
            return None
        dist = (z["level"] - price) / max(atr, 1e-9)
        return {"id": z["id"], "label": z["label"], "level": z["level"], "low": z["low"], "high": z["high"],
                "side": z["side"], "strength": z["strength"], "distance_atr": round(dist, 2),
                "distance_pct": round(z["level"] / price - 1, 4), "confluence": z["confluence"]}

    na = max(above, key=rank, default=None)
    nb = max(below, key=rank, default=None)
    near_a = min(above, key=lambda z: z["level"] - price, default=None)
    near_b = min(below, key=lambda z: price - z["level"], default=None)
    primary = None
    if na and nb:
        primary = na if rank(na) >= rank(nb) else nb
    else:
        primary = na or nb
    reasons = []
    if primary:
        reasons.append(f"{primary['label']} at {primary['level']:.2f} is {abs(primary['level'] - price) / atr:.1f} ATR away "
                       f"with strength {primary['strength']}/100"
                       + (f" and confluence with {', '.join(primary['confluence'])}" if primary["confluence"] else "") + ".")
        if trend in ("bullish", "bearish"):
            aligned = (trend == "bullish") == (primary["side"] == "buy")
            reasons.append(f"Market structure on {tf} is {trend}, which {'favors' if aligned else 'works against'} this side.")
        other = nb if primary is na else na
        if other:
            reasons.append(f"The opposite pool ({other['label']} at {other['level']:.2f}, strength {other['strength']}) is the "
                           "alternative if price turns.")
    else:
        reasons.append("No untapped liquidity levels were found near the current price on this timeframe.")
    return {
        "primary": view(primary), "best_above": view(na), "best_below": view(nb),
        "nearest_above": view(near_a), "nearest_below": view(near_b), "reasons": reasons,
        "why_it_matters": "Untapped highs and lows attract price because stops and breakout orders are assumed to rest "
                          "there; sweeps of these levels often precede reversals, while acceptance beyond them often "
                          "continues the move.",
        "method": "Untapped zones ranked by strength x structure alignment / (1 + 0.35 x distance in ATR). This is a "
                  "transparent heuristic, not a probability, and no order data is used.",
    }
