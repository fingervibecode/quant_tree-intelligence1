"""Strategy benchmarking and research of publicly documented trading approaches.

Compares the trading engine with: its own previous version (v1 vs v2 historical test), simple buy-and-hold of the
same instruments over the same out-of-sample periods, the S&P 500 over the agent's live paper period, and
publicly documented strategy concepts.

Public research: we cite the source and summarise the METHOD. We do NOT reproduce the authors' reported returns
(those depend on their data, period and costs) and we do not claim to replicate any private system. Where QTI's
library contains a related rule, the column "QTI independent test" shows our own out-of-sample result with costs -
labelled as a related concept, not a replication."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import pandas as pd
from sqlalchemy import func, select

from app.db import session_scope
from app.models import EquitySnapshot, PaperAccount, StrategyResult, StrategyRun
from app.reliability import as_utc
from app.services import forensics, intel_store, market

PUBLIC: list[dict[str, Any]] = [
    {"key": "tsmom", "name": "Time-series momentum", "source": "Moskowitz, Ooi & Pedersen (2012), 'Time Series Momentum', "
     "Journal of Financial Economics 104(2)", "url": "https://doi.org/10.1016/j.jfineco.2011.11.003",
     "method": "Go long assets whose own past 12-month return is positive, short those with negative returns; "
               "volatility-scaled positions across futures markets.",
     "worked_when": "Persistent trends across many asset classes; strongest in crisis periods with sustained moves.",
     "weaknesses": "Sharp trend reversals; choppy range-bound markets; needs many diversified markets.",
     "related": ["ema_trend", "ma_cross"]},
    {"key": "xsmom", "name": "Cross-sectional momentum", "source": "Jegadeesh & Titman (1993), 'Returns to Buying Winners "
     "and Selling Losers', Journal of Finance 48(1)", "url": "https://doi.org/10.1111/j.1540-6261.1993.tb04702.x",
     "method": "Rank stocks by past 3-12 month return; buy the top group, sell the bottom group, hold 3-12 months.",
     "worked_when": "Normal markets with gradual information diffusion.",
     "weaknesses": "Momentum crashes after sharp market rebounds; high turnover costs.", "related": ["relative_strength"]},
    {"key": "faber", "name": "10-month moving-average timing", "source": "Faber (2007), 'A Quantitative Approach to "
     "Tactical Asset Allocation', Journal of Wealth Management", "url": "https://doi.org/10.3905/jwm.2007.674809",
     "method": "Hold an asset class only while its price is above its 10-month simple moving average; otherwise cash.",
     "worked_when": "Long bear markets (reduces drawdowns).", "weaknesses": "Whipsaws in sideways markets; lags at turns.",
     "related": ["ma_cross"]},
    {"key": "blb", "name": "Moving-average and trading-range-break rules", "source": "Brock, Lakonishok & LeBaron (1992), "
     "'Simple Technical Trading Rules and the Stochastic Properties of Stock Returns', Journal of Finance 47(5)",
     "url": "https://doi.org/10.1111/j.1540-6261.1992.tb04681.x",
     "method": "Buy/sell signals from price crossing moving averages and breaking recent highs/lows (Dow index 1897-1986).",
     "worked_when": "The historical sample studied, before transaction costs.",
     "weaknesses": "Later studies found the effect weakened after publication and after costs.",
     "related": ["ma_cross", "sr_breakout"]},
    {"key": "snooping", "name": "Data-snooping check of technical rules", "source": "Sullivan, Timmermann & White (1999), "
     "'Data-Snooping, Technical Trading Rule Performance, and the Bootstrap', Journal of Finance 54(5)",
     "url": "https://doi.org/10.1111/0022-1082.00163",
     "method": "Tests thousands of technical rules jointly to correct for the best rule being lucky.",
     "worked_when": "Methodology paper.", "weaknesses": "Shows that apparent out-performance often disappears out of "
                                                     "sample - the reason QTI insists on hold-out tests.", "related": []},
    {"key": "reversal", "name": "Short-term reversal", "source": "Jegadeesh (1990), 'Evidence of Predictable Behavior of "
     "Security Returns', Journal of Finance 45(3)", "url": "https://doi.org/10.1111/j.1540-6261.1990.tb05110.x",
     "method": "Stocks with the worst returns over the past month tend to bounce the next month (and vice versa).",
     "worked_when": "Liquid stocks; effect concentrated in short horizons.", "weaknesses": "High turnover; costs consume "
                                                                                          "much of it.",
     "related": ["rsi_reversion", "bollinger_reversion"]},
    {"key": "lmw", "name": "Chart patterns (computational)", "source": "Lo, Mamaysky & Wang (2000), 'Foundations of "
     "Technical Analysis', Journal of Finance 55(4)", "url": "https://doi.org/10.1111/0022-1082.00265",
     "method": "Detects head-and-shoulders, double tops/bottoms etc. algorithmically and tests whether returns after "
               "them differ from normal.", "worked_when": "Some patterns carried incremental information in their sample.",
     "weaknesses": "Information content is modest; does not by itself prove profitability after costs.",
     "related": ["flag", "break_of_structure", "change_of_character"]},
    {"key": "orb", "name": "Opening range breakout", "source": "Crabel (1990), 'Day Trading with Short Term Price "
     "Patterns and Opening Range Breakout' (book)", "url": None,
     "method": "Enter when price breaks a fixed distance above/below the opening range of the session.",
     "worked_when": "Trending days with strong opening imbalance.", "weaknesses": "False breakouts on range days; "
                                                                                "intraday costs.",
     "related": ["opening_range_breakout"]},
    {"key": "turtle", "name": "Donchian channel breakout ('Turtle' rules)", "source": "Faith (2007), 'Way of the Turtle' "
     "(book describing the Turtle trading rules)", "url": None,
     "method": "Buy 20/55-day highs, exit on 10/20-day lows, position size by volatility (ATR).",
     "worked_when": "Strong trending futures markets.", "weaknesses": "Long losing streaks; large drawdowns.",
     "related": ["momentum_breakout"]},
    {"key": "bollinger", "name": "Bollinger Bands", "source": "Bollinger (2001), 'Bollinger on Bollinger Bands' (book)",
     "url": None, "method": "Bands at 2 standard deviations around a 20-period average; used for mean reversion or "
                            "volatility breakouts.", "worked_when": "Range-bound markets (reversion).",
     "weaknesses": "Strong trends ride the band - reversion entries lose.", "related": ["bollinger_reversion",
                                                                                         "volatility_expansion"]},
]


def _latest_results() -> list[tuple[str, str, str, str, dict[str, Any]]]:
    with session_scope() as s:
        rid = s.scalar(select(func.max(StrategyRun.id)).where(StrategyRun.status == "done"))
        if rid is None:
            return []
        rows = s.scalars(select(StrategyResult).where(StrategyResult.run_id == rid)).all()
        return [(r.strategy, r.asset, r.timeframe, r.side, r.payload or {}) for r in rows]


def vs_buy_and_hold(results: list[tuple[str, str, str, str, dict[str, Any]]]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    cache: dict[str, pd.Series] = {}
    for strat, asset, tf, side, p in results:
        if tf != "1d" or side != "long":
            continue
        o = p.get("oos") or {}
        start = p.get("oos_start")
        if not start or o.get("total_return") is None or (o.get("n") or 0) < 10:
            continue
        if asset not in cache:
            df = market.load_candles(asset, "1d")
            cache[asset] = df["close"] if len(df) else pd.Series(dtype=float)
        c = cache[asset]
        if c.empty or not isinstance(c.index, pd.DatetimeIndex):
            continue
        ts = pd.Timestamp(start)
        ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts
        c2 = c[c.index >= ts]
        if len(c2) < 50:
            continue
        bh = float(c2.iloc[-1] / c2.iloc[0] - 1)
        bh_dd = float((c2 / c2.cummax() - 1).min())
        rows.append({"strategy": strat, "asset": asset, "strategy_return": float(o["total_return"]), "buy_and_hold": bh,
                     "buy_and_hold_max_drawdown": bh_dd,
                     "smaller_drawdown": o.get("max_drawdown") is not None and float(o["max_drawdown"]) > bh_dd,
                     "beat": float(o["total_return"]) > bh, "trades": int(o.get("n") or 0),
                     "max_drawdown": o.get("max_drawdown")})
    by_asset: dict[str, dict[str, Any]] = defaultdict(lambda: {"n": 0, "beat": 0})
    for r in rows:
        by_asset[r["asset"]]["n"] += 1
        by_asset[r["asset"]]["beat"] += int(r["beat"])
        by_asset[r["asset"]]["buy_and_hold"] = r["buy_and_hold"]
    beat = sum(r["beat"] for r in rows)
    smaller = sum(r["smaller_drawdown"] for r in rows)
    return {"smaller_drawdown": smaller, "rows": sorted(rows, key=lambda r: r["strategy_return"] - r["buy_and_hold"], reverse=True),
            "by_asset": dict(by_asset), "beat": beat, "total": len(rows),
            "summary": f"{beat} of {len(rows)} long daily strategy/asset combinations beat simply buying and holding the "
                       f"same instrument over the same out-of-sample period (after costs); {smaller} of {len(rows)} had a "
                       "smaller maximum drawdown. Strategies are out of the market most of the time, so in a strong bull "
                       "market they trail buy-and-hold on return; their possible value is lower risk, not higher return.",
            "note": "Total returns compound trade by trade with full position size; buy-and-hold is close-to-close."}


def agent_vs_spy() -> dict[str, Any]:
    with session_scope() as s:
        acct = s.scalars(select(PaperAccount).where(PaperAccount.name == "agent")).first()
        if acct is None:
            return {"available": False}
        snaps = s.scalars(select(EquitySnapshot).where(EquitySnapshot.account_id == acct.id).order_by(EquitySnapshot.ts)).all()
        pts = [(as_utc(x.ts) or x.ts, x.equity) for x in snaps]
    if len(pts) < 2:
        return {"available": False, "reason": "Not enough equity history yet."}
    spy = market.load_candles("SPY", "1d")["close"]
    t0, t1 = pts[0][0], pts[-1][0]
    s0 = spy[spy.index <= t0]
    s1 = spy[spy.index <= t1]
    spy_ret = float(s1.iloc[-1] / s0.iloc[-1] - 1) if len(s0) and len(s1) else None
    ag = pts[-1][1] / pts[0][1] - 1
    return {"available": True, "start": t0.isoformat(), "end": t1.isoformat(), "agent_return": ag, "spy_return": spy_ret,
            "difference": ag - spy_ret if spy_ret is not None else None, "days": (t1 - t0).days,
            "note": "Simulated paper account. A few weeks of results say almost nothing statistically."}


def public_catalog(results: list[tuple[str, str, str, str, dict[str, Any]]]) -> list[dict[str, Any]]:
    agg: dict[str, list[tuple[float, int]]] = defaultdict(list)
    for strat, _a, tf, side, p in results:
        o = p.get("oos") or {}
        if tf == "1d" and side == "long" and o.get("expectancy_r") is not None and o.get("n"):
            agg[strat].append((float(o["expectancy_r"]), int(o["n"])))
    out = []
    for item in PUBLIC:
        tests = []
        for k in item["related"]:
            xs = agg.get(k, [])
            n = sum(x[1] for x in xs)
            if n:
                tests.append({"strategy": k, "expectancy_r": sum(e * m for e, m in xs) / n, "trades": n,
                              "reliability": "insufficient" if n < 30 else "limited" if n < 100 else "adequate"})
        out.append({**item, "qti_tests": tests, "reported_results": "Not reproduced here - see the source. Reported "
                                                                     "results depend on the authors' data, period and cost "
                                                                     "assumptions and are not assumed to hold today."})
    return out


async def report(force: bool = False) -> dict[str, Any]:
    if not force:
        hit = intel_store.latest("benchmark", max_age_s=6 * 3600)
        if hit:
            return hit
    results = _latest_results()
    bt = await forensics.engine_backtest()
    out = {"engine_versions": {"configs": bt.get("configs"), "verdict": bt.get("verdict"), "method": bt.get("method")},
           "vs_buy_and_hold": vs_buy_and_hold(results), "agent_vs_spy": agent_vs_spy(),
           "public_research": public_catalog(results),
           "where_underperforming": [
               "The original agent (v1) had negative expectancy after costs on the hold-out period of the historical test.",
               "Intraday (15m/1h) long strategies lose after costs in the tactics research; daily strategies do better.",
               "Most active strategies trail buy-and-hold in total return during a rising market; their value is in "
               "smaller drawdowns, not higher returns.",
           ],
           "testable_improvements": [
               "Regime filter on every strategy family (tested for the agent: part of v2).",
               "Volatility-scaled position sizing (as in time-series momentum research).",
               "Longer holding periods / fewer trades to reduce cost drag.",
               "Requiring agreement between daily and weekly trends before daily entries.",
           ],
           "caveat": "No other trading bot's performance is shown: without access to their real records, any figure "
                     "would be unverifiable."}
    intel_store.save("benchmark", out)
    return intel_store.latest("benchmark") or out
