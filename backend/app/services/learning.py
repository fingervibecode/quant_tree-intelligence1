"""Learning from simulated trading: post-trade reviews, a persistent performance memory and validated proposals.

* Every closed agent position gets a review (TradeReview) built from the daily bars around the trade: entry signals,
  market conditions at entry and exit, the best/worst excursion (MFE/MAE in R), whether volume confirmed, whether
  the pattern/regime changed and whether risk management held. Reviews never modify the position or its orders.
* Strategy changes are never applied silently: a proposal is a new StrategyVersion ('candidate'), discovered on the
  first half of the out-of-sample trades and validated on the second, unseen half against the original rules. It is
  recorded whether accepted or rejected; adopting a candidate is a human decision."""

from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import AgentDecision, AgentPosition, StrategyResult, StrategyRun, StrategyVersion, TacticSignal, TradeReview
from app.reliability import as_utc, health
from app.services import indicators as ind
from app.services import market, tactics, vix
from app.services import patterns as pat_mod
from app.services import strategies as st
from app.services.strategy_features import Feats, mirror

ENGINE = "1.0"
MISTAKE_TEXT = {
    "premature_entry": "Entry was premature: price moved against the trade within the first bars.",
    "extended_entry": "Entered an extended move (RSI > 65 or more than 2 ATR above the 20-day average).",
    "no_volume_confirmation": "Volume did not confirm the entry (relative volume below 1.0).",
    "regime_change": "Market conditions changed during the trade (trend turned or VIX regime rose).",
    "pattern_failed": "The chart reading turned bearish after entry (pattern/structure failed).",
    "against_market": "The trade was opened against a weak market (S&P 500 below its 50-day average or VIX elevated).",
    "sideways_market": "A trend-following entry was taken in a sideways market (ADX below 20).",
    "risk_exceeded": "The loss exceeded the planned risk (gap through the stop).",
    "exit_left_profit": "The exit gave back most of the best open profit.",
}


async def _bars(symbol: str) -> pd.DataFrame:
    df = market.load_candles(symbol, "1d")
    if len(df) < 120:
        df = await vix._series(symbol, "1d", "2y", 3600)
    df = df.copy()
    df.index = pd.DatetimeIndex(df.index.tz_convert("America/New_York").date).tz_localize("UTC")
    return df[~df.index.duplicated(keep="last")]


def _state(df: pd.DataFrame, i: int) -> dict[str, Any]:
    sub = df.iloc[: i + 1]
    c = sub["close"]
    a = ind.atr(sub).iloc[-1]
    s20, s50, s200 = (ind.sma(c, n).iloc[-1] for n in (20, 50, 200))
    rsi = ind.rsi(c).iloc[-1]
    rv = sub["volume"].iloc[-1] / sub["volume"].iloc[-21:-1].mean() if len(sub) > 21 else np.nan
    from app.services.strategy_features import adx as adx_fn
    ad = adx_fn(sub)["adx"].iloc[-1]
    try:
        pa = pat_mod.detect_all(sub.tail(250), "1d")["interpretation"]
    except Exception:  # noqa: BLE001
        pa = None
    return {"date": sub.index[-1].date().isoformat(), "close": float(c.iloc[-1]), "rsi14": float(rsi), "rvol": float(rv) if np.isfinite(rv) else None,
            "sma20": float(s20), "sma50": float(s50), "sma200": float(s200) if np.isfinite(s200) else None, "atr": float(a), "adx": float(ad),
            "trend": "uptrend" if c.iloc[-1] > s50 and (not np.isfinite(s200) or s50 > s200) else "downtrend" if c.iloc[-1] < s50 else "mixed",
            "ext_atr": float((c.iloc[-1] - s20) / a) if a > 0 else None,
            "chart": pa and {"label": pa["label"], "summary": pa["summary"], "bullish": pa["bullish"][:4], "bearish": pa["bearish"][:4]}}


def _market(spy: pd.DataFrame, vx: pd.Series | None, day: pd.Timestamp) -> dict[str, Any]:
    sub = spy[spy.index <= day]
    out: dict[str, Any] = {}
    if len(sub) > 60:
        c = sub["close"]
        out["spy_above_sma50"] = bool(c.iloc[-1] > ind.sma(c, 50).iloc[-1])
        out["spy_ret_20d"] = float(c.iloc[-1] / c.iloc[-21] - 1)
    if vx is not None:
        v = vx.asof(day.tz_localize(None)) if day.tzinfo else vx.asof(day)
        if v is not None and np.isfinite(v):
            out["vix"] = float(v)
            out["vix_regime"] = "low" if v < 16 else "normal" if v < 20 else "elevated" if v < 25 else "high"
    return out


async def review_position(pos_id: int) -> dict[str, Any] | None:
    with session_scope() as s:
        p = s.get(AgentPosition, pos_id)
        if p is None or p.status != "closed" or p.exit_price is None:
            return None
        pos = {c.name: getattr(p, c.name) for c in AgentPosition.__table__.columns}
        dec = s.scalars(select(AgentDecision).where(AgentDecision.position_id == pos_id)).first() or \
            s.scalars(select(AgentDecision).where(AgentDecision.symbol == p.symbol, AgentDecision.action == "BUY")
                      .order_by(AgentDecision.ts.desc())).first()
        factors = (dec.factors or {}).get("score", {}).get("factors", []) if dec else []
    df = await _bars(pos["symbol"])
    spy = await _bars("SPY")
    vx = await tactics._vix_daily()
    opened, closed = pd.Timestamp(as_utc(pos["opened_at"])), pd.Timestamp(as_utc(pos["closed_at"]))
    d_open = pd.Timestamp(opened.tz_convert("America/New_York").date(), tz="UTC")
    d_close = pd.Timestamp(closed.tz_convert("America/New_York").date(), tz="UTC")
    i_known = int(df.index.searchsorted(d_open, side="left")) - 1  # last completed day before entry
    i_exit = int(min(len(df) - 1, df.index.searchsorted(d_close, side="right") - 1))
    if i_known < 60:
        return None
    entry, exit_ = float(pos["entry_price"]), float(pos["exit_price"])
    risk = max(1e-9, entry - float(pos["initial_stop"]))
    path = df.iloc[i_known + 1: i_exit + 1]
    mfe = float((path["high"].max() - entry) / risk) if len(path) else 0.0
    mae = float((path["low"].min() - entry) / risk) if len(path) else 0.0
    first2 = df.iloc[i_known + 1: i_known + 3]
    early_adverse = float((first2["low"].min() - entry) / risk) if len(first2) else 0.0
    at_entry, at_exit = _state(df, i_known), _state(df, i_exit)
    m_entry, m_exit = _market(spy, vx, df.index[i_known]), _market(spy, vx, df.index[i_exit])
    pnl = float(pos["realized_pnl"] or 0.0)
    costs = float((pos["entry_fee"] or 0) + (pos["exit_fee"] or 0))
    gross = pnl + costs
    r_mult = (exit_ - entry) / risk
    outcome = "win" if pnl > 0 else "loss" if pnl < 0 else "flat"
    tags: list[str] = []
    if at_entry["rsi14"] > 65 or (at_entry["ext_atr"] or 0) > 2:
        tags.append("extended_entry")
    if early_adverse < -0.5 and outcome == "loss":
        tags.append("premature_entry")
    if (at_entry["rvol"] or 0) < 1.0:
        tags.append("no_volume_confirmation")
    if at_entry["trend"] == "uptrend" and at_exit["trend"] != "uptrend" or \
            (m_entry.get("vix") and m_exit.get("vix") and m_exit["vix"] > m_entry["vix"] * 1.15):
        tags.append("regime_change")
    if at_entry["chart"] and at_exit["chart"] and "bullish" in at_entry["chart"]["label"] and "bearish" in at_exit["chart"]["label"]:
        tags.append("pattern_failed")
    if m_entry.get("spy_above_sma50") is False or m_entry.get("vix_regime") in ("elevated", "high"):
        tags.append("against_market")
    if at_entry["adx"] < 20:
        tags.append("sideways_market")
    if outcome == "loss" and r_mult < -1.15:
        tags.append("risk_exceeded")
    if mfe > 1.0 and r_mult < 0.3 * mfe:
        tags.append("exit_left_profit")
    worked = [f["explanation"] for f in factors if f.get("sub_score", 0) >= 0.6]
    weak = [f["explanation"] for f in factors if f.get("sub_score", 1) < 0.4]
    if outcome == "win":
        headline = f"Win of {r_mult:+.2f}R: " + ("the trend and momentum signals at entry carried the trade." if worked else "the move went the planned way.")
        lessons = [f"Signals that worked: {'; '.join(worked) or 'n/a'}."]
        lessons.append(f"Best open profit reached {mfe:+.2f}R; the exit captured {r_mult / mfe:.0%} of it." if mfe > 0 else "No open profit beyond entry.")
        if "exit_left_profit" in tags:
            lessons.append("The exit rule gave back most of the open profit - a trailing exit could be tested (as a new version, on unseen data).")
        behaved = "yes" if r_mult > 0 and "regime_change" not in tags else "partly"
    else:
        main = [MISTAKE_TEXT[t] for t in tags if t in MISTAKE_TEXT]
        headline = f"Loss of {r_mult:+.2f}R. " + (main[0] if main else "No single rule failure stands out; the setup simply did not follow through.")
        lessons = main[1:] + ([f"Weak signals at entry: {'; '.join(weak)}."] if weak else [])
        behaved = "no"
    risk_ok = r_mult >= -1.15
    analysis = {
        "headline": headline, "outcome": outcome, "r_multiple": r_mult, "gross_pnl": gross, "costs": costs, "net_pnl": pnl,
        "mfe_r": mfe, "mae_r": mae, "early_adverse_r": early_adverse, "holding_days": int(max(0, i_exit - i_known)),
        "entry_reason": pos["entry_reason"], "exit_reason": pos["exit_reason"], "signals_worked": worked, "signals_weak": weak,
        "at_entry": at_entry, "at_exit": at_exit, "market_entry": m_entry, "market_exit": m_exit,
        "strategy_behaved_as_expected": behaved,
        "risk_management": ("Risk management worked: the loss stayed within the planned risk." if risk_ok
                            else "The loss exceeded the planned risk (price gapped through the stop)."),
        "volume_confirmation": (at_entry["rvol"] or 0) >= 1.0,
        "regime_changed": "regime_change" in tags, "entry_premature": "premature_entry" in tags,
        "pattern_failed": "pattern_failed" in tags, "lessons": lessons, "mistakes": [MISTAKE_TEXT[t] for t in tags if t in MISTAKE_TEXT and outcome != "win"],
        "method": "Daily bars around the trade (delayed data). Conditions 'at entry' use the last completed day before the fill.",
    }
    analysis = st.jsonable(analysis)
    with session_scope() as s:
        if not s.scalars(select(TradeReview).where(TradeReview.position_id == pos_id)).first():
            s.add(TradeReview(position_id=pos_id, symbol=pos["symbol"], outcome=outcome, tags=tags, analysis=analysis, engine_version=ENGINE))
    return analysis


async def review_closed() -> dict[str, Any]:
    with session_scope() as s:
        done = set(s.scalars(select(TradeReview.position_id)).all())
        todo = [p.id for p in s.scalars(select(AgentPosition).where(AgentPosition.status == "closed")).all() if p.id not in done]
    made = 0
    for pid in todo:
        try:
            if await review_position(pid):
                made += 1
        except Exception as e:  # noqa: BLE001
            health.failure("learning:review", e, kind="job", position=pid)
    return {"reviewed": made, "pending": len(todo) - made}


def reviews() -> dict[int, dict[str, Any]]:
    with session_scope() as s:
        return {r.position_id: {"outcome": r.outcome, "tags": r.tags, "analysis": r.analysis, "created_at": as_utc(r.created_at).isoformat()}  # type: ignore[union-attr]
                for r in s.scalars(select(TradeReview)).all()}


# ====================================================================== proposals validated on unseen data
def _propose_one(df: pd.DataFrame, tf: str, cls: str, key: str, side: str, vx: pd.Series | None) -> dict[str, Any] | None:
    s = st.BY_KEY[key]
    f = Feats(df if side == "long" else mirror(df), tf, cls)
    n = len(df)
    oos_start = int(n * 0.2)
    trades = [t for t in st.simulate(f, s.build(f, s.variants[0]), s, side, st.COSTS.get(cls, 0.0005)) if t.entry_i >= oos_start]
    if len(trades) < 40:
        return None
    half = len(trades) // 2
    disc, val = trades[:half], trades[half:]
    tags_d = [st.tags_at(f, t.entry_i, vx) for t in disc]
    worst, worst_e = None, 0.0
    for cat in ("trend", "volatility", "volume", "session", "vix", "direction"):
        vals = Counter(tg.get(cat) for tg in tags_d if tg.get(cat))
        for v, cnt in vals.items():
            if cnt < 10:
                continue
            e = float(np.mean([t.net for t, tg in zip(disc, tags_d, strict=True) if tg.get(cat) == v]))
            if e < worst_e:
                worst, worst_e = (cat, v), e
    if worst is None:
        return None
    tags_v = [st.tags_at(f, t.entry_i, vx) for t in val]
    kept = [t for t, tg in zip(val, tags_v, strict=True) if tg.get(worst[0]) != worst[1]]
    base = st.metrics(val, 1.0)
    mod = st.metrics(kept, 1.0) if kept else {"n": 0}
    improved = bool(kept) and len(kept) >= 0.6 * len(val) and mod["expectancy"] > base["expectancy"] and mod.get("max_drawdown", -1) >= base["max_drawdown"]
    return {"filter": {"category": worst[0], "avoid": worst[1], "discovery_expectancy": worst_e, "discovery_trades": len(disc)},
            "validation": {"original": {k: base.get(k) for k in ("n", "win_rate", "profit_factor", "expectancy", "max_drawdown")},
                           "modified": {k: mod.get(k) for k in ("n", "win_rate", "profit_factor", "expectancy", "max_drawdown")}},
            "accepted": improved}


async def propose(max_items: int = 8) -> dict[str, Any]:
    """Look for one 'avoid this condition' filter per top strategy test and validate it on unseen trades."""
    res = [r for r in tactics.results() if r["asset_class"] != "pooled" and r["rank_score"] is not None and r["n"] >= 40]
    res.sort(key=lambda r: -(r["rank_score"] or 0))
    vx = await tactics._vix_daily()
    made = 0
    seen = set()
    for r in res:
        if made >= max_items or (r["strategy"], r["side"]) in seen:
            continue
        seen.add((r["strategy"], r["side"]))
        try:
            df, _ = await tactics.load(r["asset"], r["timeframe"])
        except Exception as e:  # noqa: BLE001
            health.failure("learning:propose", e, kind="job", asset=r["asset"])
            continue
        out = await asyncio.to_thread(_propose_one, df, r["timeframe"], r["asset_class"], r["strategy"], r["side"], vx)
        if not out:
            continue
        ver = f"{st.BY_KEY[r['strategy']].version}-avoid-{out['filter']['category']}"
        with session_scope() as s:
            exists = s.scalars(select(StrategyVersion).where(StrategyVersion.strategy == r["strategy"], StrategyVersion.version == ver)).first()
            if exists:
                continue
            s.add(StrategyVersion(
                strategy=r["strategy"], version=ver, parent=st.BY_KEY[r["strategy"]].version,
                status="candidate" if out["accepted"] else "rejected", params={"skip_when": out["filter"], "side": r["side"]},
                reason=(f"Proposed filter: skip {r['side']} entries when {out['filter']['category']} = {out['filter']['avoid']} "
                        f"(found on {r['asset']} {r['timeframe']}, first half of out-of-sample trades). "
                        + ("Improved expectancy on the unseen second half without cutting more than 40% of trades - kept as a candidate; not applied automatically."
                           if out["accepted"] else "Did not improve the unseen second half - rejected and kept for the record.")),
                evaluation=st.jsonable({**out, "asset": r["asset"], "timeframe": r["timeframe"]})))
            made += 1
    return {"proposals": made}


# ====================================================================== what the AI has learned
def summary() -> dict[str, Any]:
    with session_scope() as s:
        revs = s.scalars(select(TradeReview)).all()
        tag_counts = Counter(t for r in revs if r.outcome != "win" for t in (r.tags or []))
        closed = s.scalars(select(AgentPosition).where(AgentPosition.status == "closed").order_by(AgentPosition.closed_at)).all()
        sigs = s.scalars(select(TacticSignal).where(TacticSignal.status.in_(["win", "loss", "flat"]))).all()
        runs = s.scalars(select(StrategyRun).where(StrategyRun.status == "done").order_by(StrategyRun.id)).all()
        run_rows = {r.id: s.scalars(select(StrategyResult).where(StrategyResult.run_id == r.id, StrategyResult.asset_class != "pooled",
                                                                 StrategyResult.n_trades >= 30)).all() for r in runs[-12:]}
        vers = s.scalars(select(StrategyVersion).where(StrategyVersion.status.in_(["candidate", "rejected"])).order_by(StrategyVersion.created_at.desc())).all()
        evolution_runs = []
        for r in runs[-12:]:
            rows = run_rows.get(r.id, [])
            exps = [x.payload["oos"]["expectancy"] for x in rows if x.payload and x.payload.get("oos", {}).get("n")]
            evolution_runs.append({"run_id": r.id, "date": as_utc(r.finished_at or r.started_at).isoformat(),  # type: ignore[union-attr]
                                   "tests": len(exps), "share_positive": float(np.mean([e > 0 for e in exps])) if exps else None,
                                   "mean_expectancy": float(np.mean(exps)) if exps else None})
        latest = run_rows.get(runs[-1].id, []) if runs else []
        prev = run_rows.get(runs[-2].id, []) if len(runs) > 1 else []
        cum, agent_curve = 0.0, []
        for p in closed:
            cum += p.realized_pnl or 0.0
            agent_curve.append({"t": as_utc(p.closed_at).isoformat(), "pnl": p.realized_pnl, "cumulative": cum, "symbol": p.symbol})  # type: ignore[union-attr]
        sig_curve, c2 = [], 0.0
        for x in sorted(sigs, key=lambda z: z.resolved_at or z.created_at):
            c2 += (x.outcome or {}).get("net", 0.0)
            sig_curve.append({"t": as_utc(x.resolved_at or x.created_at).isoformat(), "cumulative_return": c2, "strategy": x.strategy})  # type: ignore[union-attr]
        sig_by_strat: dict[str, list[float]] = {}
        sig_by_cond: dict[str, list[float]] = {}
        for x in sigs:
            net = (x.outcome or {}).get("net", 0.0)
            sig_by_strat.setdefault(x.strategy, []).append(net)
            for k, v in ((x.context or {}).get("market_condition") or {}).items():
                sig_by_cond.setdefault(f"{k}: {v}", []).append(net)
        proposals = [{"strategy": v.strategy, "version": v.version, "status": v.status, "reason": v.reason, "evaluation": v.evaluation,
                      "created_at": as_utc(v.created_at).isoformat()} for v in vers[:20]]  # type: ignore[union-attr]
    # best / weakest strategy from the latest research (expectancy-weighted, adequate samples)
    per: dict[str, list[tuple[float, int]]] = {}
    for res_row in latest:
        m = res_row.payload["oos"]
        per.setdefault(res_row.strategy, []).append((m["expectancy"], m["n"]))
    agg = {k: (sum(e * n for e, n in v) / sum(n for _, n in v), sum(n for _, n in v), len(v)) for k, v in per.items()}
    ranked = sorted(agg.items(), key=lambda kv: -kv[1][0])

    def strat_row(kv: tuple[str, tuple[float, int, int]]) -> dict[str, Any]:
        return {"strategy": kv[0], "name": st.BY_KEY[kv[0]].name if kv[0] in st.BY_KEY else kv[0], "mean_expectancy": kv[1][0], "trades": kv[1][1], "tests": kv[1][2]}

    # market conditions across all research tests (trade-weighted)
    cond: dict[str, list[tuple[float, int]]] = {}
    for res_row in latest:
        for cat, crow in (res_row.payload.get("conditions") or {}).items():
            for row in crow:
                cond.setdefault(f"{cat}: {row['value']}", []).append((row["expectancy"], row["n"]))
    cagg = sorted(((k, sum(e * n for e, n in v) / sum(n for _, n in v), sum(n for _, n in v)) for k, v in cond.items() if sum(n for _, n in v) >= 100),
                  key=lambda r: -r[1])
    # deterioration: strategies whose trade-weighted expectancy fell versus the previous run
    det = []
    if prev:
        pp: dict[str, list[tuple[float, int]]] = {}
        for res_row in prev:
            m = res_row.payload["oos"]
            pp.setdefault(res_row.strategy, []).append((m["expectancy"], m["n"]))
        for k, (e_now, _n_now, _) in agg.items():
            if k in pp:
                e_prev = sum(e * n for e, n in pp[k]) / sum(n for _, n in pp[k])
                if e_now < e_prev - 0.001:
                    det.append({"strategy": k, "previous": e_prev, "now": e_now})
    # last-fold deterioration inside the latest run
    fold_det = []
    for res_row in latest:
        folds = res_row.payload.get("folds") or []
        if len(folds) >= 3 and all(f_.get("expectancy") is not None for f_ in folds):
            early = np.mean([f_["expectancy"] for f_ in folds[:-1]])
            if early > 0 and folds[-1]["expectancy"] < 0 and folds[-1]["n"] >= 8:
                fold_det.append({"strategy": res_row.strategy, "asset": res_row.asset, "timeframe": res_row.timeframe, "side": res_row.side,
                                 "earlier_expectancy": float(early), "latest_block_expectancy": folds[-1]["expectancy"], "latest_block_trades": folds[-1]["n"]})
    suggestions: list[str] = []
    if tag_counts:
        top = tag_counts.most_common(1)[0][0]
        fix = {"no_volume_confirmation": "Require relative volume >= 1.0 at entry (test as a new version first).",
               "against_market": "Skip new long entries while the S&P 500 is below its 50-day average or VIX is elevated.",
               "extended_entry": "Wait for a pullback instead of buying stretched moves (RSI > 65).",
               "regime_change": "Tighten exits when the market regime turns (trend or VIX).",
               "premature_entry": "Require a closing confirmation before entering.",
               "sideways_market": "Avoid trend entries when ADX < 20.", "pattern_failed": "Exit faster when the chart reading flips bearish.",
               "risk_exceeded": "Reduce size before earnings/events that can gap through stops.",
               "exit_left_profit": "Test a trailing exit as a separate version."}
        suggestions.append(fix.get(top, ""))
    suggestions += [str(p["reason"]) for p in proposals if p["status"] == "candidate"][:3]
    for k, e, n in cagg[-2:]:
        if e < 0:
            suggestions.append(f"Across all tests, entries during '{k}' lost on average ({e:+.2%} per trade, n={n}); strategies should demand stronger confirmation then.")
    return st.jsonable({
        "agent": {"closed_trades": len(closed), "reviews": len(revs), "wins": sum(1 for r in revs if r.outcome == "win"),
                  "losses": sum(1 for r in revs if r.outcome == "loss"), "curve": agent_curve,
                  "note": "Agent trades are simulated (paper)." + (" Fewer than 20 closed trades: lessons are anecdotal, not statistical." if len(closed) < 20 else "")},
        "most_common_mistake": ({"tag": tag_counts.most_common(1)[0][0], "text": MISTAKE_TEXT.get(tag_counts.most_common(1)[0][0]),
                                 "count": tag_counts.most_common(1)[0][1], "all": [{"tag": k, "text": MISTAKE_TEXT.get(k), "count": v} for k, v in tag_counts.most_common()]}
                                if tag_counts else None),
        "best_strategy": strat_row(ranked[0]) if ranked else None,
        "weakest_strategy": strat_row(ranked[-1]) if ranked else None,
        "strategy_ranking": [strat_row(kv) for kv in ranked],
        "best_condition": ({"condition": cagg[0][0], "expectancy": cagg[0][1], "trades": cagg[0][2]} if cagg else None),
        "worst_condition": ({"condition": cagg[-1][0], "expectancy": cagg[-1][1], "trades": cagg[-1][2]} if cagg else None),
        "conditions": [{"condition": k, "expectancy": e, "trades": n} for k, e, n in cagg],
        "deteriorating": det, "fold_deterioration": sorted(fold_det, key=lambda d: d["latest_block_expectancy"])[:10],
        "forward": {"resolved": len(sigs), "by_strategy": [{"strategy": k, "n": len(v), "win_rate": float(np.mean([x > 0 for x in v])), "expectancy": float(np.mean(v))}
                                                            for k, v in sorted(sig_by_strat.items(), key=lambda kv: -float(np.mean(kv[1])))],
                    "by_condition": [{"condition": k, "n": len(v), "expectancy": float(np.mean(v))} for k, v in sig_by_cond.items() if len(v) >= 5],
                    "curve": sig_curve,
                    "note": "Confirmed live setups followed forward with the tested exits (simulated, no orders)."},
        "suggestions": [x for x in suggestions if x],
        "proposals": proposals, "evolution": evolution_runs,
        "principles": ["Tested rules are never changed in place: every change is a new version with its evaluation.",
                       "Proposals are discovered on one part of the data and validated on later, unseen trades against the original.",
                       "Nothing is optimized for win rate alone: expectancy, profit factor, drawdown and consistency are compared.",
                       "Historical trades and reviews are never rewritten."],
    })
