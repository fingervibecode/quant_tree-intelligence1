"""Chart Scanner, Entry Timer and Exit Planner.

Rules re-implemented from trader-scanner/scan.py (find_setups, orb_hit), trader-entry/entry.py and
trader-exit/exit.py of github.com/Jakeschincariol/day-trader-skill (MIT). Long side only, as in the original.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from typing import Any

import pandas as pd

from app.services.skills11.common import BAR_MIN, NY, clock12, finding, na, now_ny, rsi_wilder, session_close, unavailable

OR_MINUTES = 15
NO_ENTRIES_BEFORE = time(9, 45)
NO_ENTRIES_AFTER = time(15, 30)
FLAT_BY = time(15, 55)
TARGET_R = 2.0           # trader-exit default
MIN_RISK_FRAC = 0.0005   # 0.05% of the price: too tight to survive the spread


# ------------------------------------------------------------------ Chart Scanner: daily setups
def find_setups(closes: list[float]) -> tuple[list[str], dict[str, Any]]:
    """closes oldest first (>= 30) -> (setup keys, numbers). Same rules as trader-scanner find_setups."""
    c = closes
    last = c[-1]
    hi20 = max(c[-21:-1])
    ma20 = sum(c[-20:]) / 20.0
    ma20_prev = sum(c[-21:-1]) / 20.0
    run = c[-6] / c[-16] - 1
    rng5 = (max(c[-5:]) - min(c[-5:])) / last
    r = rsi_wilder(c)
    r_prev = rsi_wilder(c[:-1])
    tags = []
    if last > hi20:
        tags.append("breakout_20d")
    if run > 0.10 and rng5 < 0.05:
        tags.append("bull_flag")
    if c[-2] < ma20_prev and last > ma20:
        tags.append("reclaim_ma20")
    if r is not None and r < 30:
        tags.append("oversold")
    if r_prev is not None and r_prev < 30 and last > c[-2]:
        tags.append("oversold_bounce")
    return tags, {"rsi": r, "rsi_prev": r_prev, "high20": hi20, "ma20": ma20, "run_pct": run * 100,
                  "range5_pct": rng5 * 100}


SETUP_TEXT = {
    "breakout_20d": "closed above every close of the previous 20 sessions (20-day closing-high breakout)",
    "bull_flag": "rose more than 10% and then held a tight 5% range for 5 sessions (bull flag)",
    "reclaim_ma20": "closed back above its 20-day average after being below it",
    "oversold": "RSI 14 below 30 (oversold) - can keep falling; not bullish on its own",
    "oversold_bounce": "RSI was below 30 yesterday and today closed up (oversold bounce)",
}
SETUP_WEIGHT = {"breakout_20d": 0.5, "bull_flag": 0.4, "reclaim_ma20": 0.35, "oversold_bounce": 0.25, "oversold": 0.0}


def daily_setups(df: pd.DataFrame) -> dict[str, Any] | None:
    """Daily rules on complete daily closes (stored bars contain completed sessions only)."""
    if df is None or df.empty or len(df) < 30:
        return None
    closes = [float(x) for x in df["close"].tolist()]
    tags, nums = find_setups(closes)
    return {"tags": tags, "numbers": nums, "as_of": df.index[-1].date().isoformat(), "closes_used": len(closes)}


# ------------------------------------------------------------------ opening range helpers
def today_bars(df5: pd.DataFrame, day: date | None = None) -> tuple[date | None, pd.DataFrame]:
    if df5.empty:
        return None, df5
    d = day or df5.index[-1].date()
    g = df5[df5.index.date == d]
    return d, g[g["complete"]] if "complete" in g else g


def opening_range(bars: pd.DataFrame, n: int = OR_MINUTES // BAR_MIN) -> dict[str, Any] | None:
    first = bars.iloc[:n]
    if len(first) < n:
        return None
    expected = [first.index[0].replace(hour=9, minute=30) + timedelta(minutes=BAR_MIN * i) for i in range(n)]
    if list(first.index) != expected:
        return None
    hi, lo = float(first["high"].max()), float(first["low"].min())
    return {"high": round(hi, 2), "low": round(lo, 2), "mid": (hi + lo) / 2, "bars": n,
            "volume_avg": float(first["volume"].mean())}


def usable(bars: pd.DataFrame) -> bool:
    """Every 5-minute bar from 9:30 to the last one is present (a missing bar = a halt or a thin stock)."""
    if bars.empty:
        return False
    start = bars.index[0].replace(hour=9, minute=30)
    expected = (bars.index[-1] - start) // timedelta(minutes=BAR_MIN) + 1
    return bool(bars.index[0] == start and len(bars) == expected)


def orb_trigger(bars: pd.DataFrame, rng: dict[str, Any], cutoff: time) -> dict[str, Any] | None:
    """First completed bar after the range whose CLOSE is above the range high (a close at the level is not above)."""
    n = rng["bars"]
    for k in range(n, len(bars)):
        b = bars.iloc[k]
        close_time = (bars.index[k] + timedelta(minutes=BAR_MIN))
        if close_time.time() > cutoff:
            return None
        if float(b["close"]) > rng["high"]:
            return {"bar_index": k, "bar_start": bars.index[k].strftime("%H:%M"), "time": clock12(close_time),
                    "time_iso": close_time.isoformat(), "price": round(float(b["close"]), 2),
                    "pct_over": round((float(b["close"]) / rng["high"] - 1) * 100, 2),
                    "volume_x": round(float(b["volume"]) / rng["volume_avg"], 2) if rng["volume_avg"] else None}
    return None


# ------------------------------------------------------------------ Chart Scanner (finding)
def scanner(daily_df: pd.DataFrame, df5: pd.DataFrame | None, horizon: str, intraday_ok: bool) -> dict[str, Any]:
    ds = daily_setups(daily_df)
    points, missing = [], []
    strength = 0.0
    if ds is None:
        missing.append("at least 30 daily closes")
    else:
        for t in ds["tags"]:
            points.append(f"Daily ({ds['as_of']}): {SETUP_TEXT[t]}.")
            strength = max(strength, SETUP_WEIGHT[t])
        if not ds["tags"]:
            points.append(f"Daily ({ds['as_of']}): no daily setup rule matched.")
    orb = None
    if horizon == "day":
        if not intraday_ok or df5 is None or df5.empty:
            missing.append("today's 5-minute bars")
        else:
            d, bars = today_bars(df5)
            rng = opening_range(bars)
            if d is not None and rng and usable(bars):
                cut = NO_ENTRIES_AFTER if session_close(d) == time(16, 0) else time(12, 30)
                orb = orb_trigger(bars, rng, cut)
                if orb:
                    points.append(f"Opening-range breakout {d}: the {orb['bar_start']} bar closed at {orb['price']} "
                                  f"({orb['pct_over']:+.2f}% over the range high {rng['high']}), at {orb['time']}.")
                    strength = max(strength, 0.7)
                else:
                    points.append(f"No opening-range breakout yet on {d} (range {rng['low']}-{rng['high']}).")
            elif rng:
                points.append("Chart not usable for the opening-range rule: a 5-minute bar is missing (halt or thin trading).")
            else:
                points.append("Opening range not complete yet.")
    if ds is None and orb is None:
        return unavailable("scanner", "Not enough price history for the scanner's rules.", missing)
    if strength > 0:
        stance, summ = "support", "Matched a chart rule: " + ", ".join((ds or {}).get("tags", []) + (["opening-range breakout"] if orb else []))
    else:
        stance = "neutral"
        summ = ("Only 'oversold' matched - a falling price is not a setup by itself." if ds and ds["tags"] == ["oversold"]
                else "No scanner rule matched")
    return finding("scanner", stance=stance, strength=strength, summary=summ + ". A rule match is not a buy signal.",
                   points=points, missing=missing, reliability="medium",
                   data={"daily": ds, "orb": orb}, source="QTI daily bars; Yahoo 5-minute bars (delayed)",
                   as_of=(ds or {}).get("as_of"))


# ------------------------------------------------------------------ Entry Timer
def entry_timer(df5: pd.DataFrame) -> dict[str, Any]:
    """Status of today's opening-range breakout: not_open / forming / waiting / triggered / expired / no_data."""
    if df5 is None or df5.empty:
        return {"status": "no_data", "text": "No 5-minute bars available."}
    now = now_ny()
    d, bars = today_bars(df5)
    assert d is not None
    is_today = d == now.date()
    close_t = session_close(d) or time(16, 0)
    cutoff = NO_ENTRIES_AFTER if close_t == time(16, 0) else time(12, 30)
    rng = opening_range(bars)
    base: dict[str, Any] = {"date": d.isoformat(), "live_session": is_today and now.time() < close_t,
                            "opening_range": rng, "data_note": "Yahoo 5-minute bars, delayed about 15 minutes."}
    if rng is None:
        return base | {"status": "forming", "text": "The 15-minute opening range is still forming (9:30-9:45)."}
    trig = orb_trigger(bars, rng, cutoff)
    last = bars.iloc[-1]
    last_close = float(last["close"])
    if trig:
        bars_ago = len(bars) - 1 - trig["bar_index"]
        return base | {"status": "triggered", "trigger": trig, "bars_since": bars_ago, "last_close": last_close,
                       "text": f"TRIGGERED {trig['time']} at ${trig['price']}: the {trig['bar_start']} bar closed above "
                               f"the range high ${rng['high']} ({trig['pct_over']:+.2f}%)." +
                               (f" {bars_ago} bar(s) ago - a late entry is a different trade." if bars_ago > 1 else "")}
    done = (bars.index[-1] + timedelta(minutes=BAR_MIN)).time() >= cutoff or not is_today or now.time() >= cutoff
    if done:
        return base | {"status": "expired", "last_close": last_close,
                       "text": f"Expired: no 5-minute close above ${rng['high']} before {clock12(cutoff)}."}
    gap = rng["high"] - last_close
    return base | {"status": "waiting", "last_close": last_close, "distance": round(gap, 2),
                   "distance_pct": round(gap / rng["high"] * 100, 2),
                   "text": f"WAITING: last close ${last_close:.2f} is ${gap:.2f} under the range high ${rng['high']} "
                           f"({-gap / rng['high'] * 100:.2f}%)."}


def entry_finding(state: dict[str, Any], horizon: str) -> dict[str, Any]:
    if horizon != "day":
        return na("entry", "The Entry Timer times intraday entries; not used for long-term research.")
    st = state.get("status")
    if st == "no_data":
        return unavailable("entry", state.get("text", "No intraday data."), ["today's 5-minute bars"])
    pts = [state.get("text", "")]
    hist = not state.get("live_session")
    if hist:
        pts.append(f"Not a live session: this is the state of {state.get('date')} (historical).")
    if st == "triggered":
        trig = state["trigger"]
        vx = trig.get("volume_x")
        strength = 0.9 if (vx or 0) >= 1.0 else 0.55
        if vx is not None:
            pts.append(f"Trigger bar volume {vx:.2f}x the opening-range bars' average"
                       + ("" if vx >= 1.0 else " - thin; the skill's optional volume check (1.0x) would not confirm it."))
        if state.get("bars_since", 0) > 1:
            strength = min(strength, 0.5)
        return finding("entry", stance="support", strength=strength if not hist else strength * 0.5,
                       summary=f"Opening-range breakout triggered at {trig['time']} (${trig['price']}).",
                       points=pts, reliability="medium", data=state, source="Yahoo 5-minute bars (delayed)",
                       as_of=state.get("date"))
    if st in ("waiting", "forming"):
        return finding("entry", stance="neutral", summary="Not triggered - waiting for a 5-minute close above the range.",
                       points=pts, data=state, as_of=state.get("date"))
    return finding("entry", stance="neutral", summary="No entry today: the setup expired without a trigger.", points=pts,
                   data=state, as_of=state.get("date"))


# ------------------------------------------------------------------ Exit Planner
def _floor_cent(x: float) -> float:
    return math.floor(round(x * 100, 4)) / 100.0


def _half_up_cent(x: float) -> float:
    return math.floor(x * 100 + 0.5) / 100.0


def exit_plan(state: dict[str, Any], *, target_r: float = TARGET_R) -> dict[str, Any]:
    """Stop at the opening-range midpoint (rounded down), target at 2R (rounded half up), flat by 15:55."""
    rng = state.get("opening_range")
    if not rng:
        return {"ok": False, "reason": "No opening range yet: nothing to plan."}
    if state.get("status") == "triggered":
        entry, basis, when = state["trigger"]["price"], "triggered entry", state["trigger"]["time"]
    elif state.get("status") == "waiting":
        entry, basis, when = round(rng["high"] + 0.01, 2), "planned ahead at the range high", None
    else:
        return {"ok": False, "reason": f"No plan: the setup is {state.get('status')}."}
    stop = _floor_cent(rng["mid"])
    risk = round(entry - stop, 2)
    d = date.fromisoformat(state["date"])
    close_t = session_close(d) or time(16, 0)
    flat = FLAT_BY if close_t == time(16, 0) else time(12, 55)
    plan = {"entry": entry, "entry_basis": basis, "entry_time": when, "stop": stop,
            "stop_rule": f"opening-range midpoint: ({rng['high']} + {rng['low']}) / 2 = {rng['mid']:.3f}, rounded down",
            "flat_by": flat.strftime("%H:%M"), "date": state["date"]}
    if stop >= entry:
        return plan | {"ok": False, "reason": "Refused: the stop is at or above the entry."}
    if risk < entry * MIN_RISK_FRAC:
        return plan | {"ok": False, "reason": "Refused: the risk is under 0.05% of the price - too tight to survive the spread."}
    if when and state.get("live_session") is False and datetime.now(NY).date() != d:
        plan["historical"] = True
    target = _half_up_cent(entry + target_r * risk)
    return plan | {"ok": True, "target": target, "target_r": target_r, "risk_per_share": risk,
                   "risk_pct": round(risk / entry * 100, 2), "reward_risk": target_r}


def exit_finding(plan: dict[str, Any] | None, horizon: str) -> dict[str, Any]:
    if horizon != "day":
        return na("exit", "The Exit Planner plans intraday stops and targets; not used for long-term research.")
    if plan is None:
        return na("exit", "No setup to plan an exit for.")
    if not plan.get("ok"):
        refused = "Refused" in plan.get("reason", "")
        return finding("exit", stance="contradict" if refused else "neutral", strength=0.6 if refused else 0.0,
                       summary=plan.get("reason", "No plan."), critical=plan.get("reason") if refused else None,
                       data=plan)
    pts = [f"Entry ${plan['entry']} ({plan['entry_basis']}), stop ${plan['stop']} ({plan['stop_rule']}), target "
           f"${plan['target']} ({plan['target_r']:g}R), risk ${plan['risk_per_share']} a share ({plan['risk_pct']}%).",
           f"Flat by {plan['flat_by']} New York time, win or lose: no overnight hold.",
           "A stop is a plan, not a guarantee: a gap or a fast market can fill past it."]
    return finding("exit", stance="neutral", summary="A valid long plan with a defined loss per share.", points=pts,
                   data=plan, reliability="high")
