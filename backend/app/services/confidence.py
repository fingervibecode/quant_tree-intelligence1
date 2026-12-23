"""Statistical signal confidence: kept strictly separate from setup quality.

  * Setup quality (0-100) - how complete a setup is. Computed by the setup engines. NOT a probability.
  * Statistical probability - shown ONLY when enough comparable historical setups exist, with the success criterion
    defined in advance ("closed with a net profit after costs"), from out-of-sample trades, with the number of
    observations and a 95% Wilson confidence interval. Otherwise: INSUFFICIENT HISTORICAL DATA TO ESTIMATE
    PROBABILITY.
  * Prediction tracking - every call the system makes (AiPrediction) is resolved against real prices later, giving
    accuracy, false bullish/bearish signals, missed opportunities, calibration (Brier score) and breakdowns by regime,
    timeframe and strategy."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import func, select

from app.db import session_scope
from app.models import AiPrediction, StrategyResult, StrategyRun
from app.reliability import health, utcnow
from app.services import market

INSUFFICIENT = "INSUFFICIENT HISTORICAL DATA TO ESTIMATE PROBABILITY."
MIN_OBS = 100
SUCCESS = "Success = the simulated trade closed with a net profit after costs and slippage (defined before calculating)."


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def _prob(k: int, n: int, source: str, weaknesses: list[str]) -> dict[str, Any]:
    if n < MIN_OBS:
        return {"available": False, "text": INSUFFICIENT, "observations": n,
                "reason": f"Only {n} comparable out-of-sample observations (minimum {MIN_OBS})."}
    lo, hi = wilson(k, n)
    return {"available": True, "probability": k / n, "ci95": [lo, hi], "observations": n, "source": source,
            "success_definition": SUCCESS, "weaknesses": weaknesses,
            "text": f"{k / n:.0%} of {n} comparable historical setups succeeded (95% interval {lo:.0%}-{hi:.0%})."}


def from_tactics(strategy: str, asset: str, timeframe: str, side: str = "long") -> dict[str, Any]:
    with session_scope() as s:
        rid = s.scalar(select(func.max(StrategyRun.id)).where(StrategyRun.status == "done"))
        row = s.scalars(select(StrategyResult).where(StrategyResult.run_id == rid, StrategyResult.strategy == strategy,
                                                     StrategyResult.asset == asset, StrategyResult.timeframe == timeframe,
                                                     StrategyResult.side == side)).first() if rid else None
        o = ((row.payload or {}).get("oos") or {}) if row else {}
    n = int(o.get("n") or 0)
    wr = o.get("win_rate")
    k = round((wr or 0) * n)
    return _prob(k, n, f"Tactics walk-forward, out-of-sample: {strategy} on {asset} {timeframe} ({side})",
                 ["Past market regimes may differ from today's.", "Costs are modelled, not measured fills.",
                  "One asset's history: few independent market cycles."])


def from_engine_backtest(bt: dict[str, Any] | None) -> dict[str, Any]:
    if not bt:
        return {"available": False, "text": INSUFFICIENT, "reason": "Decision-engine study not yet run."}
    h = ((bt.get("configs") or {}).get("v2") or {}).get("holdout") or {}
    n = int(h.get("n") or 0)
    k = round((h.get("win_rate") or 0) * n)
    return _prob(k, n, "Decision engine v2, hold-out period (2023+), all stored stocks",
                 ["Survivorship bias: today's listed stocks only.", "Many overlapping trades in the same market moves "
                  "(observations are not fully independent, so the true interval is wider)."])


# ------------------------------------------------------------------ prediction tracking
def record(source: str, symbol: str, direction: str, horizon_days: int, reference_price: float, *, made_on: str | None = None,
           timeframe: str = "1d", strategy: str = "", regime: str = "", score: float | None = None,
           probability: float | None = None) -> bool:
    made_on = made_on or date.today().isoformat()
    with session_scope() as s:
        exists = s.scalars(select(AiPrediction).where(AiPrediction.source == source, AiPrediction.symbol == symbol,
                                                      AiPrediction.made_on == made_on,
                                                      AiPrediction.horizon_days == horizon_days)).first()
        if exists:
            return False
        s.add(AiPrediction(source=source, symbol=symbol, made_on=made_on, direction=direction, horizon_days=horizon_days,
                           timeframe=timeframe, strategy=strategy, regime=regime, score=score, probability=probability,
                           reference_price=reference_price))
    return True


def resolve_due() -> dict[str, Any]:
    """Resolve open predictions whose horizon has passed, using stored daily closes (never rewrites resolved rows)."""
    done = 0
    with session_scope() as s:
        rows = s.scalars(select(AiPrediction).where(AiPrediction.status == "open")).all()
        todo = [(r.id, r.symbol, r.made_on, r.horizon_days, r.reference_price, r.direction) for r in rows]
    spy = market.load_candles("SPY", "1d")
    for pid, sym, made_on, hz, ref, direction in todo:
        try:
            df = market.load_candles(sym, "1d")
            if df.empty:
                continue
            dates = pd.DatetimeIndex(df.index.tz_convert("America/New_York").date)
            after = [i for i, d in enumerate(dates) if d.date() > date.fromisoformat(made_on)]
            if len(after) < hz:
                continue
            i = after[hz - 1]
            px = float(df["close"].iloc[i])
            ret = px / ref - 1
            spy_ret = None
            if len(spy):
                sd = pd.DatetimeIndex(spy.index.tz_convert("America/New_York").date)
                si = [j for j, d in enumerate(sd) if d.date() <= date.fromisoformat(made_on)]
                sj = [j for j, d in enumerate(sd) if d.date() <= dates[i].date()]
                if si and sj:
                    spy_ret = float(spy["close"].iloc[sj[-1]] / spy["close"].iloc[si[-1]] - 1)
            cost = 0.0014
            correct = (ret > cost) if direction == "bullish" else (ret < -cost) if direction == "bearish" else None
            missed = direction == "neutral" and ret >= 0.05
            with session_scope() as s:
                r = s.get(AiPrediction, pid)
                if r is None or r.status != "open":
                    continue
                r.status, r.resolved_at = "resolved", utcnow()
                r.outcome = {"exit_date": str(dates[i].date()), "exit_price": px, "return": ret, "spy_return": spy_ret,
                             "excess_vs_spy": ret - spy_ret if spy_ret is not None else None, "correct": correct,
                             "missed_opportunity": missed}
            done += 1
        except Exception as e:  # noqa: BLE001
            health.failure("predictions", e, kind="job", symbol=sym)
    return {"resolved": done, "checked": len(todo)}


def accuracy() -> dict[str, Any]:
    with session_scope() as s:
        rows = [r for r in s.scalars(select(AiPrediction)).all()
                if not (r.source.startswith("11s:") and r.source != "11s:consensus")]
        data: list[dict[str, Any]] = [{"source": r.source, "direction": r.direction, "status": r.status, "regime": r.regime or "unknown",
                 "timeframe": r.timeframe, "strategy": r.strategy or r.source, "probability": r.probability,
                 "outcome": r.outcome or {}, "symbol": r.symbol, "made_on": r.made_on, "horizon": r.horizon_days}
                for r in rows]
    res = [d for d in data if d["status"] == "resolved"]
    calls = [d for d in res if d["direction"] in ("bullish", "bearish")]

    def summ(xs: list[dict[str, Any]]) -> dict[str, Any]:
        c = [x for x in xs if x["direction"] in ("bullish", "bearish")]
        k = sum(1 for x in c if x["outcome"].get("correct"))
        lo, hi = wilson(k, len(c)) if c else (None, None)
        return {"calls": len(c), "correct": k, "accuracy": k / len(c) if c else None, "ci95": [lo, hi] if c else None,
                "avg_return": sum(x["outcome"].get("return", 0) for x in c) / len(c) if c else None,
                "avg_excess_vs_spy": (sum(x["outcome"].get("excess_vs_spy") or 0 for x in c) / len(c)) if c else None,
                "reliability": "insufficient" if len(c) < 30 else "limited" if len(c) < 100 else "adequate"}

    by: dict[str, dict[str, list[dict[str, Any]]]] = {"regime": defaultdict(list), "timeframe": defaultdict(list),
                                                      "strategy": defaultdict(list)}
    for x in res:
        for dim in by:
            by[dim][x[dim]].append(x)
    cal = [x for x in calls if x["probability"] is not None]
    brier = (sum((x["probability"] - (1.0 if x["outcome"].get("correct") else 0.0)) ** 2 for x in cal) / len(cal)) if cal else None
    bins = []
    for lo_b in (0.0, 0.3, 0.4, 0.5, 0.6, 0.7):
        hi_b = lo_b + 0.1 if lo_b >= 0.3 else 0.3
        xs = [x for x in cal if lo_b <= x["probability"] < hi_b]
        if xs:
            bins.append({"range": [lo_b, hi_b], "n": len(xs), "predicted": sum(x["probability"] for x in xs) / len(xs),
                         "observed": sum(1 for x in xs if x["outcome"].get("correct")) / len(xs)})
    return {
        "overall": summ(res), "open": sum(1 for d in data if d["status"] == "open"), "total": len(data),
        "false_bullish": sum(1 for x in calls if x["direction"] == "bullish" and not x["outcome"].get("correct")),
        "false_bearish": sum(1 for x in calls if x["direction"] == "bearish" and not x["outcome"].get("correct")),
        "missed_opportunities": [x for x in res if x["outcome"].get("missed_opportunity")][:20],
        "by_regime": {k: summ(v) for k, v in by["regime"].items()},
        "by_timeframe": {k: summ(v) for k, v in by["timeframe"].items()},
        "by_strategy": {k: summ(v) for k, v in by["strategy"].items()},
        "calibration": {"brier": brier, "bins": bins, "n": len(cal),
                        "note": "Brier score: 0 is perfect, 0.25 equals always saying 50%. Needs many resolved calls."},
        "recent": sorted(data, key=lambda d: d["made_on"], reverse=True)[:40],
        "definitions": {"correct": "Bullish: return after the horizon above round-trip costs (0.14%). Bearish: below "
                                   "minus costs.", "missed": "A WAIT/neutral call followed by a gain of 5% or more.",
                        "rule": "Results are used to propose improvements, which must pass a hold-out test before "
                                "any rule changes. Parameters are never tuned just to improve these statistics."},
    }


def since(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()
