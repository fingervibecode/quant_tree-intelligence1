"""Skill performance and learning.

  * Every consensus conclusion and every voting skill's stance is recorded once per day as a prediction (resolved
    later against real closes by the shared resolver; resolved rows are never rewritten).
  * Time Machine calibration: triggered plans are stored with their simulated odds and, after the session, the real
    5-minute bars decide what actually happened first (target / stop / neither).
  * Rule validation on unseen data: the Chart Scanner's daily rules are tested on QTI's stored daily bars with a
    design period (before 2023) and a hold-out period (2023 onward). A rule is only called consistent when both
    periods agree. Nothing is tuned to improve these numbers.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import AiPrediction, Candle
from app.services import confidence, intel_store, market
from app.services.skills11.common import SESSION_BARS, intraday_5m, now_ny, sessions
from app.services.skills11.price_skills import find_setups
from app.services.skills11.registry import BY_KEY

HOLDOUT_START = pd.Timestamp("2023-01-01", tz="UTC")


def _direction(stance: str) -> str | None:
    return {"support": "bullish", "contradict": "bearish", "neutral": "neutral"}.get(stance)


def record(assets: list[dict[str, Any]], regime: str) -> int:
    n = 0
    today = now_ny().date().isoformat()
    for a in assets:
        px = (a.get("price") or {}).get("value")
        if not px:
            continue
        hz, tf = (1, "1d") if a["horizon"] == "day" else (20, "20d")
        c = a["consensus"]
        d = {"buy": "bullish", "sell": "bearish"}.get(c["conclusion"], "neutral")
        n += confidence.record("11s:consensus", a["symbol"], d, hz, px, made_on=today, timeframe=tf,
                               strategy=a["category"][:48], regime=regime, score=c["score"])
        for f in a["findings"]:
            if f["status"] != "ok" or f["skill"] not in BY_KEY or BY_KEY[f["skill"]]["weight"][a["horizon"]] <= 0:
                continue
            dr = _direction(f["stance"])
            if dr:
                n += confidence.record(f"11s:{f['skill']}", a["symbol"], dr, hz, px, made_on=today, timeframe=tf,
                                       strategy=a["category"][:48], regime=regime, score=f["strength"])
    return n


def alerts_from(assets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for a in assets:
        c = a["consensus"]
        cls = c["classification"]
        trig = a["horizon"] == "day" and ((a.get("day") or {}).get("entry") or {}).get("status") == "triggered"
        if cls == "strong" and c["conclusion"] == "buy" and (a["horizon"] == "long" or trig):
            lvl = "confirmed" if trig else "potential"
        elif cls == "potential":
            lvl = "potential"
        elif cls == "watchlist" and c["score"] >= 55:
            lvl = "watchlist"
        else:
            continue
        out.append({"key": f"11s:{a['horizon']}:{a['symbol']}", "symbol": a["symbol"],
                    "horizon": "day_trading" if a["horizon"] == "day" else "long_term", "level": lvl,
                    "link": f"/11skill?asset={a['symbol']}",
                    "title": f"{a['symbol']} {c['classification_label']} - 11SKILL score {c['score']}/100 ({a['horizon_label']})",
                    "payload": {"what_happened": (c["why"] or [""])[0][:300],
                                "passed": [s["skill"] for s in c["supporting"]],
                                "missing": c["missing"][:5], "invalidation": a.get("invalidation"),
                                "horizon_label": a["horizon_label"]}})
    return out


# ------------------------------------------------------------------ skill statistics
def stats() -> dict[str, Any]:
    with session_scope() as s:
        rows = s.scalars(select(AiPrediction).where(AiPrediction.source.like("11s:%"))).all()
        data: list[dict[str, Any]] = [{"skill": r.source[4:], "direction": r.direction, "status": r.status, "regime": r.regime or "unknown",
                 "category": r.strategy or "n/a", "timeframe": r.timeframe, "outcome": r.outcome or {}} for r in rows]
    res = [d for d in data if d["status"] == "resolved"]

    def summ(xs: list[dict[str, Any]]) -> dict[str, Any]:
        c = [x for x in xs if x["direction"] in ("bullish", "bearish")]
        k = sum(1 for x in c if x["outcome"].get("correct"))
        lo, hi = confidence.wilson(k, len(c)) if c else (None, None)
        return {"calls": len(c), "correct": k, "accuracy": k / len(c) if c else None, "ci95": [lo, hi] if c else None,
                "false_bullish": sum(1 for x in c if x["direction"] == "bullish" and not x["outcome"].get("correct")),
                "false_bearish": sum(1 for x in c if x["direction"] == "bearish" and not x["outcome"].get("correct")),
                "avg_return_bullish": float(np.mean([x["outcome"].get("return", 0) for x in c if x["direction"] == "bullish"]))
                if any(x["direction"] == "bullish" for x in c) else None,
                "reliability": "insufficient" if len(c) < 30 else "limited" if len(c) < 100 else "adequate"}

    by: dict[str, dict[str, list[dict[str, Any]]]] = {d: defaultdict(list) for d in ("skill", "regime", "category", "timeframe")}
    for x in res:
        for dim in by:
            by[dim][x[dim]].append(x)
    per_skill: dict[str, Any] = {}
    for sk, xs in by["skill"].items():
        per_skill[sk] = summ(xs) | {
            "by_regime": {k: summ([x for x in xs if x["regime"] == k]) for k in {x["regime"] for x in xs}},
            "by_timeframe": {k: summ([x for x in xs if x["timeframe"] == k]) for k in {x["timeframe"] for x in xs}}}
    return {"recorded": len(data), "resolved": len(res), "open": sum(1 for d in data if d["status"] == "open"),
            "overall": summ(res), "by_skill": per_skill,
            "by_regime": {k: summ(v) for k, v in by["regime"].items()},
            "by_category": {k: summ(v) for k, v in by["category"].items()},
            "by_timeframe": {k: summ(v) for k, v in by["timeframe"].items()},
            "definitions": {"correct": "Bullish: return after the horizon above round-trip costs (0.14%); bearish: below "
                                       "minus costs. Day-trading calls are scored close to next close, an approximation "
                                       "of an intraday trade; the Time Machine calibration scores the intraday plan itself.",
                            "rule": "Statistics are never edited. Fewer than 30 calls is too few to judge."}}


# ------------------------------------------------------------------ Time Machine calibration
def save_tm_plans(plans: list[dict[str, Any]]) -> None:
    for p in plans:
        key = f"{p['date']}:{p['symbol']}"
        if not intel_store.latest("skill11_tm_plan", key):
            intel_store.save("skill11_tm_plan", p | {"resolved": False}, key=key)


async def resolve_tm(limit: int = 40) -> dict[str, Any]:
    """After the session: what really happened first for each stored plan (stop checked before target)."""
    done = 0
    for p in intel_store.latest_per_key("skill11_tm_plan", limit=800):
        if p.get("resolved") or done >= limit or p["date"] >= now_ny().date().isoformat():
            continue
        df5, _ = await intraday_5m(p["symbol"])
        day = sessions(df5).get(date.fromisoformat(p["date"]))
        if day is None or len(day) != SESSION_BARS:
            continue
        pl, k = p["plan"], p["bar_index"]
        oc = None
        for b in day.iloc[k + 1:].itertuples():
            if b.low <= pl["stop"]:
                oc = "stop"
                break
            if b.high >= pl["target"]:
                oc = "target"
                break
        intel_store.save("skill11_tm_plan", p | {"resolved": True, "outcome": oc or "close",
                                                 "close": float(day["close"].iloc[-1])}, key=f"{p['date']}:{p['symbol']}")
        done += 1
    return {"resolved": done}


def tm_calibration() -> dict[str, Any]:
    latest = intel_store.latest_per_key("skill11_tm_plan")
    res = [p for p in latest if p.get("resolved")]
    bins = []
    for lo in (0.0, 0.2, 0.3, 0.4, 0.5):
        hi = lo + 0.1 if lo >= 0.2 else 0.2
        hi = 1.01 if lo == 0.5 else hi
        xs = [p for p in res if lo <= p["mc"]["p_target"] < hi]
        if xs:
            bins.append({"range": [lo, min(hi, 1.0)], "n": len(xs), "predicted_target_first": float(np.mean([p["mc"]["p_target"] for p in xs])),
                         "observed_target_first": sum(1 for p in xs if p["outcome"] == "target") / len(xs)})
    return {"plans": len(latest), "resolved": len(res), "bins": bins,
            "reliability": "insufficient" if len(res) < 30 else "limited" if len(res) < 100 else "adequate",
            "note": "Compares the simulated 'target first' share with what the real bars did. Needs many plans."}


# ------------------------------------------------------------------ rule validation (design vs hold-out)
def rule_validation(force: bool = False, max_symbols: int = 1400) -> dict[str, Any]:
    if not force:
        cached = intel_store.latest("skill11_rule_validation", max_age_s=7 * 86400)
        if cached:
            return cached
    with session_scope() as s:
        syms = [r[0] for r in s.execute(select(Candle.symbol).where(Candle.interval == "1d").group_by(Candle.symbol)).all()]
    acc: dict[tuple[str, str, int], list[float]] = defaultdict(list)
    base: dict[tuple[str, int], list[float]] = defaultdict(list)
    used = 0
    for sym in syms[:max_symbols]:
        df = market.load_candles(sym, "1d")
        if len(df) < 300 or float(df["close"].iloc[-1]) < 5:
            continue
        used += 1
        c = df["close"].astype(float).to_numpy()
        idx = df.index
        for i in range(30, len(c) - 20, 3):  # every third day keeps observations less overlapping
            per = "holdout" if idx[i] >= HOLDOUT_START else "design"
            f5, f20 = c[i + 5] / c[i] - 1, c[i + 20] / c[i] - 1
            base[(per, 5)].append(f5)
            base[(per, 20)].append(f20)
            tags, _ = find_setups(list(c[i - 29:i + 1]))
            for t in tags:
                acc[(t, per, 5)].append(f5)
                acc[(t, per, 20)].append(f20)
    out: list[dict[str, Any]] = []
    for t in ("breakout_20d", "bull_flag", "reclaim_ma20", "oversold", "oversold_bounce"):
        row: dict[str, Any] = {"setup": t}
        for h in (5, 20):
            for per in ("design", "holdout"):
                xs, bs = np.array(acc[(t, per, h)]), np.array(base[(per, h)])
                if len(xs) == 0 or len(bs) == 0:
                    row[f"{per}_{h}d"] = None
                    continue
                ex = float(xs.mean() - bs.mean())
                se = float(xs.std(ddof=1) / np.sqrt(len(xs))) if len(xs) > 1 else None
                row[f"{per}_{h}d"] = {"n": int(len(xs)), "mean": float(xs.mean()), "excess_vs_all_days": ex,
                                      "t": ex / se if se else None, "hit_rate": float((xs > 0).mean()),
                                      "base_hit_rate": float((bs > 0).mean())}
            d, hd = row.get(f"design_{h}d"), row.get(f"holdout_{h}d")
            row[f"verdict_{h}d"] = ("insufficient data" if not d or not hd or hd["n"] < 100 else
                                    "consistent edge" if d["excess_vs_all_days"] > 0 and hd["excess_vs_all_days"] > 0 and (hd["t"] or 0) > 2 else
                                    "consistent underperformance" if d["excess_vs_all_days"] < 0 and hd["excess_vs_all_days"] < 0 and (hd["t"] or 0) < -2 else
                                    "no reliable edge")
        out.append(row)
    doc = {"symbols": used, "rules": out, "design": "before 2023", "holdout": "2023 onward",
           "method": "Chart Scanner daily rules evaluated every third trading day on QTI's stored daily bars (stocks "
                     "with >= 300 bars and price >= $5). Forward 5- and 20-day returns compared with all days in the "
                     "same period. Survivorship bias: only stocks listed today are included. Overlapping windows mean "
                     "the t-values overstate significance.",
           "rule": "Rules are not changed to improve these numbers. A change would be tested on the hold-out period first."}
    intel_store.save("skill11_rule_validation", doc)
    return doc
