"""Time Machine: 10,000 replays of the rest of the session plus the rule's real history.

Re-implemented from trader-timemachine/timemachine.py (build_pool, simulate, history_replay, verdict) of
github.com/Jakeschincariol/day-trader-skill (MIT). Same pool rule (full 78-bar sessions strictly before the plan's
date), same draw order (random.Random(seed), slot +/- window), same conservative rule (a bar touching both the stop
and the target counts as the stop), same verdict thresholds. The fan-chart bands and sample paths of the original
are left out: QTI shows the odds, the close distribution and the history.
"""

from __future__ import annotations

import math
import random
import statistics
from datetime import date
from typing import Any

import pandas as pd

from app.services.skills11.common import SESSION_BARS, finding, na, sessions, unavailable

MIN_SESSIONS = 20
COIN_FLIP = 0.05
STRONG = 0.15
MANY_NEITHER = 0.40
REPLAYS = 10_000
SEED = 19
WINDOW = 2


def full_sessions(df5: pd.DataFrame, before: date) -> list[tuple[date, list[dict[str, float]]]]:
    out = []
    for d, g in sorted(sessions(df5).items()):
        if d >= before or len(g) != SESSION_BARS:
            continue
        out.append((d, [{"o": float(r.open), "h": float(r.high), "l": float(r.low), "c": float(r.close)}
                        for r in g.itertuples()]))
    return out


def build_pool(sess: list[tuple[date, list[dict[str, float]]]]) -> list[list[tuple[float, float, float, float]]]:
    """pool[i] = every past session's bar i as (o, h, l, c) / bar i-1's close."""
    pool: list[list[tuple[float, float, float, float]]] = [[] for _ in range(SESSION_BARS)]
    for _, bars in sess:
        for i in range(1, SESSION_BARS):
            pc = bars[i - 1]["c"]
            pool[i].append((bars[i]["o"] / pc, bars[i]["h"] / pc, bars[i]["l"] / pc, bars[i]["c"] / pc))
    return pool


def _pct(a: list[float], q: float) -> float:
    return a[min(len(a) - 1, int(q * len(a)))]


def simulate(pool: list[list[tuple[float, float, float, float]]], entry: float, stop: float, target: float, k: int,
             last: int, replays: int = REPLAYS, seed: int = SEED, window: int = WINDOW) -> dict[str, Any]:
    """Replays of bars k+1..last for a long plan."""
    risk = entry - stop
    r_target = round((target - entry) / risk, 4)
    rng = random.Random(seed)
    choice = rng.choice

    def slot(i: int) -> int:
        return i if window == 0 else min(SESSION_BARS - 1, max(1, i + rng.randint(-window, window)))

    outcomes: list[str] = []
    closes: list[float] = []
    for _ in range(replays):
        p = entry
        outcome = None
        for i in range(k + 1, last + 1):
            _o, h, lo, c = choice(pool[slot(i)])
            hi, low, cl = p * h, p * lo, p * c
            if outcome is None:
                if low <= stop:
                    outcome = "stop"          # both inside one bar: count the loss (conservative)
                elif hi >= target:
                    outcome = "target"
            p = cl
        outcomes.append(outcome or "close")
        closes.append(p)
    cnt = {x: outcomes.count(x) for x in ("target", "stop", "close")}
    green = sum(1 for o, p in zip(outcomes, closes, strict=True) if o == "target" or (o == "close" and p > entry))
    rs = [r_target if o == "target" else -1.0 if o == "stop" else (p - entry) / risk
          for o, p in zip(outcomes, closes, strict=True)]
    srt = sorted(closes)
    return {"replays": replays, "seed": seed, "window": window, "bars_left": last - k,
            "p_target": round(cnt["target"] / replays, 4), "p_stop": round(cnt["stop"] / replays, 4),
            "p_neither": round(cnt["close"] / replays, 4), "p_green": round(green / replays, 4),
            "median_close": round(_pct(srt, 0.5), 2), "p5_close": round(_pct(srt, 0.05), 2),
            "p95_close": round(_pct(srt, 0.95), 2), "avg_R": round(statistics.mean(rs), 3), "r_at_target": r_target}


def _cents_down(x: float) -> float:
    return math.floor(round(x * 100, 4)) / 100.0


def history_replay(sess: list[tuple[date, list[dict[str, float]]]], target_r: float, last: int,
                   or_bars: int = 3) -> dict[str, Any]:
    """The plan's rule (opening-range breakout, midpoint stop, target_r) on every past full session."""
    trades: list[dict[str, Any]] = []
    for d, bars in sess:
        oh = max(b["h"] for b in bars[:or_bars])
        ol = min(b["l"] for b in bars[:or_bars])
        kk = next((i for i in range(or_bars, last + 1) if bars[i]["c"] > oh), None)
        if kk is None:
            continue
        e = round(bars[kk]["c"], 2)
        s = _cents_down((oh + ol) / 2)
        risk = e - s
        if risk <= 0:
            continue
        t = round(e + target_r * risk, 2)
        oc = None
        for b in bars[kk + 1:last + 1]:
            if b["l"] <= s:
                oc = "stop"
                break
            if b["h"] >= t:
                oc = "target"
                break
        cl = bars[last]["c"]
        r = (t - e) / risk if oc == "target" else -1.0 if oc == "stop" else (cl - e) / risk
        trades.append({"date": d.isoformat(), "entry": e, "stop": s, "target": t, "outcome": oc or "close",
                       "R": round(r, 2)})
    return {"sessions": len(sess), "triggered": len(trades),
            "target": sum(1 for x in trades if x["outcome"] == "target"),
            "stop": sum(1 for x in trades if x["outcome"] == "stop"),
            "close": sum(1 for x in trades if x["outcome"] == "close"),
            "avg_R": round(statistics.mean(float(x["R"]) for x in trades), 3) if trades else None,
            "trades": trades[-20:]}


def lean(mc: dict[str, Any]) -> tuple[float, float, float] | None:
    pt, ps = mc["p_target"], mc["p_stop"]
    if pt + ps <= 0:
        return None
    r = mc.get("r_at_target") or 1.0
    share, even = pt / (pt + ps), 1.0 / (1.0 + r)
    return share - even, share, even


def verdict(mc: dict[str, Any]) -> tuple[str, str]:
    """(key, sentence) from the numbers, as in the original skill."""
    lv = lean(mc)
    if lv is None:
        return "none", "No replay reached the target or the stop by the close: the closing price decides every one."
    d, share, even = lv
    r = mc.get("r_at_target") or 1.0
    one_r = abs(r - 1.0) < 0.005
    if abs(d) < COIN_FLIP:
        key, head = "even", "Close to a coin flip" if one_r else "Close to break-even"
    elif abs(d) < STRONG:
        key, head = ("lean_target", "Leans toward the target") if d > 0 else ("lean_stop", "Leans toward the stop")
    else:
        key, head = ("strong_target", "Strongly toward the target") if d > 0 else ("strong_stop", "Strongly toward the stop")
    odds = f"target first {100 * mc['p_target']:.1f} % vs stop first {100 * mc['p_stop']:.1f} %"
    if one_r:
        return key, f"{head}: {odds}."
    return key, (f"{head}: at {round(r, 2):g}R the target has to come first in {100 * even:.0f} % of the replays that "
                 f"hit one side; it did in {100 * share:.0f} % ({odds}).")


def notes(mc: dict[str, Any]) -> list[str]:
    out = []
    lv = lean(mc)
    if mc.get("p_neither", 0) > MANY_NEITHER and lv is not None:
        out.append(f"{100 * mc['p_neither']:.1f} % of the replays hit neither by the close; the closing price decides those.")
    avg = mc.get("avg_R")
    if lv and abs(lv[0]) >= COIN_FLIP and avg and (avg > 0) != (lv[0] > 0):
        out.append(f"Average R is {avg:+.3f} all the same: the replays that hit neither pull it the other way.")
    return out


def run(df5: pd.DataFrame, plan: dict[str, Any] | None, state: dict[str, Any]) -> dict[str, Any]:
    """Time Machine document for a plan (MC only after a real trigger; history always when enough sessions)."""
    if df5 is None or df5.empty:
        return {"ok": False, "reason": "No 5-minute history."}
    day = date.fromisoformat(state["date"]) if state.get("date") else df5.index[-1].date()
    sess = full_sessions(df5, day)
    if len(sess) < MIN_SESSIONS:
        return {"ok": False, "reason": f"Only {len(sess)} full sessions before {day}; the Time Machine needs {MIN_SESSIONS}."}
    last = SESSION_BARS - 1
    target_r = (plan or {}).get("target_r") or 2.0
    hist = history_replay(sess, target_r, last)
    doc: dict[str, Any] = {"ok": True, "target_r": target_r, "sessions_in_pool": len(sess), "pool_from": sess[0][0].isoformat(),
                           "pool_to": sess[-1][0].isoformat(), "history": hist, "mc": None,
                           "basis": "Stock's own full 5-minute sessions (Yahoo, last ~60 days); seed 19; a simulation, "
                                    "not a prediction."}
    if plan and plan.get("ok") and state.get("status") == "triggered":
        k = state["trigger"]["bar_index"]
        if k < last:
            mc = simulate(build_pool(sess), plan["entry"], plan["stop"], plan["target"], k, last)
            key, sentence = verdict(mc)
            doc["mc"] = mc | {"verdict_key": key, "verdict": sentence, "notes": notes(mc)}
    return doc


def tm_finding(doc: dict[str, Any] | None, horizon: str) -> dict[str, Any]:
    if horizon != "day":
        return na("timemachine", "The Time Machine replays intraday plans; not used for long-term research.")
    if not doc:
        return na("timemachine", "No plan to replay.")
    if not doc.get("ok"):
        return unavailable("timemachine", doc.get("reason", "Time Machine could not run."), ["60 days of 5-minute bars"])
    h = doc["history"]
    pts = [f"History: the same rule (opening-range breakout, midpoint stop, {doc.get('target_r', 2.0):g}R) on {h['sessions']} real sessions "
           f"fired {h['triggered']} times: {h['target']} target, {h['stop']} stop, {h['close']} neither"
           + (f"; average R {h['avg_R']:+.3f}." if h["avg_R"] is not None else ".")]
    mc = doc.get("mc")
    stance, strength, summ = "neutral", 0.0, "No triggered entry to replay; history only."
    if mc:
        pts.insert(0, f"10,000 replays (seed {mc['seed']}): target first {mc['p_target']:.1%}, stop first "
                      f"{mc['p_stop']:.1%}, neither {mc['p_neither']:.1%}; close median {mc['median_close']} "
                      f"(90% between {mc['p5_close']} and {mc['p95_close']}); average R {mc['avg_R']:+.3f}.")
        pts += [mc["verdict"]] + mc["notes"]
        key = mc["verdict_key"]
        stance, strength = {"strong_target": ("support", 0.8), "lean_target": ("support", 0.5),
                            "lean_stop": ("contradict", 0.5), "strong_stop": ("contradict", 0.8)}.get(key, ("neutral", 0.0))
        summ = mc["verdict"]
    elif h["triggered"] >= 20 and h["avg_R"] is not None:
        if h["avg_R"] > 0.1:
            stance, strength = "support", 0.35
        elif h["avg_R"] < -0.1:
            stance, strength = "contradict", 0.35
        summ = f"History of this rule over {h['triggered']} past triggers: average R {h['avg_R']:+.3f}."
    pts.append("Built from the last ~60 days; earnings, news and halts can do things those days never did.")
    return finding("timemachine", stance=stance, strength=strength, summary=summ, points=pts,
                   reliability="medium" if h["triggered"] >= 20 else "low", data=doc,
                   source="Yahoo 5-minute bars (delayed), full sessions only", as_of=doc.get("pool_to"))
