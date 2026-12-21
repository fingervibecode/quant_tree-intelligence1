"""Performance investigation: why does the simulated trading lose money?

Sources, all real and stored locally:
  * the agent's closed simulated positions (never modified here) and their post-trade reviews;
  * daily bars around each trade (entry conditions are measured on the last COMPLETED bar before the fill);
  * the tactics research results (out-of-sample walk-forward trades with costs) for strategy / timeframe / condition
    attribution;
  * the decision-engine historical test (v1 vs v2) on stored daily bars.

Small samples are flagged: five trades cannot prove anything on their own, which is why every finding is checked
against the much larger historical test before any rule is changed."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select

from app.db import session_scope
from app.models import AgentPosition, Candle, StrategyResult, StrategyRun
from app.reliability import as_utc, health
from app.services import decision_engine as de
from app.services import intel_store, market
from app.services.learning import reviews as trade_reviews

BACKTEST_KIND = "engine_backtest"


def _num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(v) or np.isinf(v) else v


def _closed_positions() -> list[dict[str, Any]]:
    with session_scope() as s:
        rows = s.scalars(select(AgentPosition).where(AgentPosition.status == "closed").order_by(AgentPosition.closed_at)).all()
        return [{"id": p.id, "symbol": p.symbol, "sector": p.sector, "quantity": p.quantity, "entry_price": p.entry_price,
                 "exit_price": p.exit_price, "initial_stop": p.initial_stop, "take_profit": p.take_profit,
                 "atr": p.atr_at_entry, "pnl": p.realized_pnl, "fees": (p.entry_fee or 0) + (p.exit_fee or 0),
                 "opened_at": as_utc(p.opened_at), "closed_at": as_utc(p.closed_at), "exit_reason": p.exit_reason or "",
                 "entry_reason": p.entry_reason or "", "confidence": p.confidence} for p in rows]


def _exit_kind(reason: str) -> str:
    r = reason.lower()
    if r.startswith("stop-loss"):
        return "stop_loss"
    if r.startswith("take-profit"):
        return "take_profit"
    if r.startswith("trend deterioration"):
        return "trend_deterioration_exit"
    return "other"


def trade_context(p: dict[str, Any], df: pd.DataFrame, spy: pd.DataFrame) -> dict[str, Any]:
    """Entry conditions (bar before the fill), retro v2 gate check and what happened after the exit."""
    out: dict[str, Any] = {}
    opened = pd.Timestamp(p["opened_at"]).normalize()
    before = df[df.index.normalize() < opened]
    if len(before) >= 60:
        f = de.features(before).iloc[-1]
        out["entry"] = {"adx": _num(f["adx14"]), "rvol": _num(f["rvol"]), "rsi": _num(f["rsi14"]),
                        "price": _num(f["close"]), "dollar_volume_20d": _num(f["dv20"]),
                        "ext_atr": _num((f["close"] - f["sma20"]) / f["atr14"]) if _num(f["atr14"]) else None}
        sp = spy[spy.index.normalize() < opened]
        if len(sp) >= 200:
            out["gates_v2"] = de.live_gates(before, sp)
            r = de.spy_regime(sp).iloc[-1]
            out["market"] = {"spy_above_sma50": bool(r["spy_close"] > r["spy_sma50"]),
                             "spy_bull": bool(r["spy_bull"]), "spy_above_sma200": bool(r["spy_risk_on"])}
    closed = pd.Timestamp(p["closed_at"]).normalize() if p["closed_at"] else None
    if closed is not None:
        after = df[df.index.normalize() > closed].head(20)
        hit = None
        for _, b in after.iterrows():
            if b["low"] <= p["initial_stop"]:
                hit = "stop"
                break
            if b["high"] >= p["take_profit"]:
                hit = "target"
                break
        out["after_exit"] = {"bars_checked": len(after), "first_hit": hit,
                             "max_close_after": _num(after["close"].max()) if len(after) else None}
    held = df[(df.index.normalize() >= opened) & ((closed is None) | (df.index.normalize() <= (closed or opened)))]
    if len(held) and p["atr"]:
        risk = p["entry_price"] - p["initial_stop"]
        out["mfe_r"] = _num((held["high"].max() - p["entry_price"]) / risk) if risk > 0 else None
        out["mae_r"] = _num((held["low"].min() - p["entry_price"]) / risk) if risk > 0 else None
    return out


def _r_multiple(p: dict[str, Any]) -> float | None:
    risk = (p["entry_price"] - p["initial_stop"]) * p["quantity"]
    return (p["pnl"] or 0) / risk if risk > 0 else None


def _diagnoses(trades: list[dict[str, Any]]) -> list[dict[str, Any]]:
    n = len(trades)
    losers = [t for t in trades if (t["pnl"] or 0) < 0]
    out: list[dict[str, Any]] = []

    def add(key: str, title: str, hits: list[dict[str, Any]], detail: str, verdict: str) -> None:
        out.append({"key": key, "title": title, "count": len(hits), "of": n, "symbols": [t["symbol"] for t in hits],
                    "detail": detail, "verdict": verdict})

    weak_mkt = [t for t in trades if (t["ctx"].get("market") or {}).get("spy_above_sma50") is False]
    add("unfavourable_market", "Trading during unfavourable market conditions", weak_mkt,
        "Trades opened while the S&P 500 was below its 50-day average.",
        "v1 only raised the score threshold by 0.05 in weak markets; v2 blocks new longs unless the S&P 500 is above "
        "its 50-day and the 50-day is above the 200-day.")
    no_vol = [t for t in trades if ((t["ctx"].get("entry") or {}).get("rvol") or 0) < 1.0]
    add("no_confirmation", "Entries without volume confirmation", no_vol,
        "Relative volume on the last completed day before entry was below 1.0x.",
        "v2 requires relative volume >= 1.0 and a pullback-then-recovery pattern.")
    chop = [t for t in trades if ((t["ctx"].get("entry") or {}).get("adx") or 99) < 20]
    add("trendless", "Trend-following entries in trendless markets", chop,
        "ADX below 20 at entry: the 'uptrend' was weak or sideways.", "v2 requires ADX >= 20.")
    cheap = [t for t in trades if (t["entry_price"] or 0) < 5]
    add("low_price", "Very low-priced stocks", cheap, "Entry price below $5: small absolute moves are large percentages.",
        "v2 requires price >= $5 and $20M average daily dollar volume.")
    trend_exit = [t for t in trades if t["exit_kind"] == "trend_deterioration_exit"]
    early = [t for t in trend_exit if (t["ctx"].get("after_exit") or {}).get("first_hit") == "target"]
    add("exit_rule", "Exits on one close below the 50-day average", trend_exit,
        f"{len(trend_exit)} exit(s) came from the discretionary trend-deterioration rule; in {len(early)} of them the "
        "original target was reached within 20 sessions after the exit (exit too early).",
        "v2 removes this exit and uses the stop, target, a later trailing stop and a 30-day time stop instead "
        "(tested separately in the historical study).")
    stopped_fast = [t for t in losers if (t["ctx"].get("mfe_r") or 0) < 0.25]
    add("entry_timing", "Entries too early (price never moved in favour)", stopped_fast,
        "Maximum favourable excursion below +0.25R: the trade went against the entry almost immediately.",
        "v2 waits for a pullback and a close above the previous day's high before entering.")
    blocked = [t for t in trades if t["ctx"].get("gates_v2") and not t["ctx"]["gates_v2"]["passed"]]
    add("v2_retro", "Would the v2 gates have allowed these trades?", blocked,
        "Retrospective check with the v2 gates on the data available before each entry.",
        f"{len(blocked)} of {n} closed trades would have been blocked by v2.")
    cost = sum(t["fees"] for t in trades)
    gross_loss = -sum(t["pnl"] for t in losers) if losers else 0.0
    out.append({"key": "costs", "title": "Transaction costs and slippage", "count": None, "of": n, "symbols": [],
                "detail": f"Fees + modelled slippage on closed trades: ${cost:,.2f}, {cost / gross_loss:.1%} of gross "
                          f"losses." if gross_loss else f"Fees on closed trades: ${cost:,.2f}.",
                "verdict": "Costs are a small part of the losses here; the main cause is entry and exit quality."
                           if gross_loss and cost / gross_loss < 0.1 else "Costs are material relative to the results."})
    return out


def tactics_attribution() -> dict[str, Any]:
    """Which tested strategies, timeframes and conditions lose most (out-of-sample, after costs)."""
    with session_scope() as s:
        rid = s.scalar(select(func.max(StrategyRun.id)).where(StrategyRun.status == "done"))
        if rid is None:
            return {"available": False}
        rows = s.scalars(select(StrategyResult).where(StrategyResult.run_id == rid, StrategyResult.n_trades > 0)).all()
        data = [(r.strategy, r.asset, r.timeframe, r.side, r.payload) for r in rows]
    per_strat: dict[str, list[tuple[float, int]]] = defaultdict(list)
    per_tf: dict[str, list[tuple[float, int]]] = defaultdict(list)
    cond: dict[tuple[str, str], list[tuple[float, int]]] = defaultdict(list)
    cost_flips = 0
    n_with_gross = 0
    for strat, _asset, tf, _side, p in data:
        o = (p or {}).get("oos") or {}
        n = int(o.get("n") or 0)
        if n < 10 or o.get("expectancy_r") is None:
            continue
        per_strat[strat].append((float(o["expectancy_r"]), n))
        per_tf[tf].append((float(o["expectancy_r"]), n))
        if o.get("gross_expectancy") is not None and o.get("expectancy") is not None:
            n_with_gross += 1
            if o["gross_expectancy"] > 0 >= o["expectancy"]:
                cost_flips += 1
        for dim, vals in ((p or {}).get("conditions") or {}).items():
            for v in vals:
                if v.get("n", 0) >= 10 and v.get("expectancy") is not None:
                    cond[(dim, str(v["value"]))].append((float(v["expectancy"]), int(v["n"])))

    def wavg(xs: list[tuple[float, int]]) -> tuple[float, int]:
        tot = sum(n for _, n in xs)
        return (sum(e * n for e, n in xs) / tot if tot else 0.0), tot

    strat_rows: list[dict[str, Any]] = sorted(({"strategy": k, "expectancy_r": wavg(v)[0], "trades": wavg(v)[1], "markets": len(v)}
                         for k, v in per_strat.items()), key=lambda r: r["expectancy_r"])
    tf_rows: list[dict[str, Any]] = sorted(({"timeframe": k, "expectancy_r": wavg(v)[0], "trades": wavg(v)[1]} for k, v in per_tf.items()),
                     key=lambda r: r["expectancy_r"])
    cond_rows: list[dict[str, Any]] = sorted(({"dimension": d, "value": v, "expectancy": wavg(x)[0], "trades": wavg(x)[1]}
                        for (d, v), x in cond.items()), key=lambda r: r["expectancy"])
    return {"available": True, "run_id": rid, "worst_strategies": strat_rows[:6], "best_strategies": strat_rows[-6:][::-1],
            "timeframes": tf_rows, "worst_conditions": cond_rows[:8], "best_conditions": cond_rows[-6:][::-1],
            "cost_flips": {"count": cost_flips, "of": n_with_gross,
                           "text": f"{cost_flips} of {n_with_gross} tested strategy/market combinations were profitable "
                                   "before costs but not after costs and slippage."}}


def _universe_frames(min_bars: int = 300) -> dict[str, pd.DataFrame]:
    with session_scope() as s:
        syms = [r[0] for r in s.execute(select(Candle.symbol).where(Candle.interval == "1d").group_by(Candle.symbol)
                                        .having(func.count() >= min_bars)).all()]
    return {sym: market.load_candles(sym, "1d") for sym in syms if not sym.startswith("^") and "=" not in sym
            and sym not in ("SPY",)}


def _run_engine_backtest() -> dict[str, Any]:
    spy = market.load_candles("SPY", "1d")
    frames = _universe_frames()
    bt = de.run_backtest(frames, spy)
    bt["method"] = ("Every stored daily-bar history with >= 300 bars (today's listed companies: survivorship bias - "
                    "delisted losers are missing, so absolute results are flattered; the comparison between "
                    "configurations is the useful part). Signals on the close, fills at the next open, "
                    f"{de.COST_BPS_ONE_WAY:g} bps cost each way, stop checked before target, one position per symbol. "
                    "Drawdown is measured on the sequence of trades at 0.5% risk each with no position limit, so it "
                    "is only comparable between configurations, not a portfolio forecast.")
    bt["gates"] = {k: {"label": v[0], "why": v[1]} for k, v in de.GATES.items()}
    return bt


async def engine_backtest(force: bool = False) -> dict[str, Any]:
    if not force:
        hit = intel_store.latest(BACKTEST_KIND, max_age_s=24 * 3600)
        if hit:
            return hit
    bt = await asyncio.to_thread(_run_engine_backtest)
    intel_store.save(BACKTEST_KIND, bt, version=de.ENGINE_VERSION)
    return intel_store.latest(BACKTEST_KIND) or bt


async def investigate() -> dict[str, Any]:
    trades = _closed_positions()
    spy = market.load_candles("SPY", "1d")
    revs = trade_reviews()
    for t in trades:
        try:
            df = market.load_candles(t["symbol"], "1d")
            if len(df) < 60:
                await market.sync_equity_candles(t["symbol"], "1d")
                df = market.load_candles(t["symbol"], "1d")
            t["ctx"] = trade_context(t, df, spy) if len(df) else {}
        except Exception as e:  # noqa: BLE001
            health.failure("forensics", e, kind="job", symbol=t["symbol"])
            t["ctx"] = {}
        t["exit_kind"] = _exit_kind(t["exit_reason"])
        t["r"] = _r_multiple(t)
        t["review_tags"] = (revs.get(t["id"]) or {}).get("tags", [])
    n = len(trades)
    pnl = [t["pnl"] or 0 for t in trades]
    wins = [x for x in pnl if x > 0]
    losses = [x for x in pnl if x <= 0]
    by_symbol: dict[str, float] = defaultdict(float)
    by_sector: dict[str, float] = defaultdict(float)
    by_exit: dict[str, list[float]] = defaultdict(list)
    for t in trades:
        by_symbol[t["symbol"]] += t["pnl"] or 0
        by_sector[t["sector"] or "Unknown"] += t["pnl"] or 0
        by_exit[t["exit_kind"]].append(t["pnl"] or 0)
    summary = {
        "closed_trades": n, "wins": len(wins), "losses": len(losses), "net_pnl": sum(pnl),
        "avg_win": float(np.mean(wins)) if wins else None, "avg_loss": float(np.mean(losses)) if losses else None,
        "expectancy_r": float(np.mean([t["r"] for t in trades if t["r"] is not None])) if n else None,
        "fees": sum(t["fees"] for t in trades),
        "sample_warning": (f"Only {n} closed trades: far too few to prove anything statistically. Findings below are "
                           "hypotheses that were then tested on years of historical data (see the decision-engine "
                           "study)." if n < 30 else None),
        "strategy": "Agent v1: weighted trend / momentum / RSI / MACD / volume score >= 0.62 on daily bars (one "
                    "strategy, one timeframe: daily swing trades).",
    }
    out = {
        "summary": summary,
        "trades": [{k: v for k, v in t.items() if k not in ("opened_at", "closed_at")} | {
            "opened_at": t["opened_at"].isoformat() if t["opened_at"] else None,
            "closed_at": t["closed_at"].isoformat() if t["closed_at"] else None} for t in trades],
        "by_symbol": [{"symbol": k, "pnl": v} for k, v in sorted(by_symbol.items(), key=lambda kv: kv[1])],
        "by_sector": [{"sector": k, "pnl": v} for k, v in sorted(by_sector.items(), key=lambda kv: kv[1])],
        "by_exit": [{"exit": k, "count": len(v), "pnl": sum(v)} for k, v in by_exit.items()],
        "diagnoses": _diagnoses(trades) if trades else [],
        "tactics": tactics_attribution(),
        "backtest": await engine_backtest(),
    }
    intel_store.save("forensics", out, version=de.ENGINE_VERSION)
    return out
