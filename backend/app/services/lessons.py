"""Structured learning from every closed simulated trade (TradeLesson rows; the trade itself is never modified).

Each trade is placed in ONE category (checked in this order):
  * unexpected_news       - a gap against the position of >= 2 ATR on a day with company news;
  * poor_trade            - should never have been entered: >= 2 decision-engine gates failed (or liquidity failed)
                            on the data available before entry;
  * unsuitable_conditions - the strategy did not suit the conditions (weak market or no trend), otherwise valid;
  * good_entry_poor_exit  - the trade reached >= +1R and gave it back, or the target was hit soon after an early exit;
  * normal_uncertainty    - a reasonable trade that lost within its planned risk;
  * worked                - a winning trade.
Rules are not changed after one loss: a weakness becomes a proposal only after it recurs (>= 3 trades), and a
proposal is adopted only after it improves the hold-out period of the historical test."""

from __future__ import annotations

from collections import Counter
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.db import session_scope
from app.models import AgentDecision, AgentPosition, AnalysisSnapshot, NewsItem, TradeLesson
from app.reliability import as_utc, health, utcnow
from app.services import decision_engine as de
from app.services import forensics, intel_store, market

VERSION = "2.0"
CATS = {
    "unexpected_news": "Affected by unexpected news",
    "poor_trade": "Poor trade - should not have been entered",
    "unsuitable_conditions": "Strategy unsuitable for the conditions",
    "good_entry_poor_exit": "Correct entry, poor exit",
    "normal_uncertainty": "Good trade, normal uncertainty",
    "worked": "Worked as planned",
}
# weakness -> the v2 gate / rule that addresses it
REMEDY = {"market_regime": "market_regime", "volume_confirmation": "volume_confirmation", "trend_strength": "trend_strength",
          "pullback_resume": "pullback_resume", "liquidity": "liquidity", "not_extended": "not_extended",
          "trend_deterioration_exit": "v2 exits"}


def _news_between(symbol: str, start: Any, end: Any) -> list[dict[str, Any]]:
    with session_scope() as s:
        rows = s.scalars(select(NewsItem).where(NewsItem.published_at >= start, NewsItem.published_at <= end)
                         .order_by(NewsItem.published_at)).all()
        return [{"headline": n.headline, "source": n.source, "url": n.url,
                 "published_at": (as_utc(n.published_at) or n.published_at).isoformat()}
                for n in rows if symbol in (n.tickers or [])][:10]


def _snapshot_before(symbol: str, t: Any) -> dict[str, Any] | None:
    with session_scope() as s:
        a = s.scalars(select(AnalysisSnapshot).where(AnalysisSnapshot.symbol == symbol, AnalysisSnapshot.created_at <= t)
                      .order_by(AnalysisSnapshot.created_at.desc()).limit(1)).first()
        if a is None:
            return None
        return {"recorded_at": (as_utc(a.created_at) or a.created_at).isoformat(), "score": a.score,
                "recommendation": a.recommendation, "valuation_label": a.valuation_label}


def _buy_decision(pos_id: int) -> dict[str, Any] | None:
    with session_scope() as s:
        d = s.scalars(select(AgentDecision).where(AgentDecision.position_id == pos_id, AgentDecision.action == "BUY")
                      .limit(1)).first()
        return {"summary": d.summary, "factors": d.factors} if d else None


def categorize(t: dict[str, Any], gap_news: bool) -> tuple[str, str]:
    ctx = t.get("ctx") or {}
    failed = (ctx.get("gates_v2") or {}).get("failed", [])
    r = t.get("r") or 0
    if r > 0:
        return "worked", "The trade closed with a profit."
    if gap_news:
        return "unexpected_news", "A gap of 2+ ATR against the position happened on a day with company news."
    if len(failed) >= 2 or "liquidity" in failed:
        return "poor_trade", f"{len(failed)} of the v2 quality gates failed before entry: {', '.join(failed)}."
    if "market_regime" in failed or "trend_strength" in failed:
        return "unsuitable_conditions", "The setup was valid but the market regime or trend strength did not suit it."
    if (ctx.get("mfe_r") or 0) >= 1 or (ctx.get("after_exit") or {}).get("first_hit") == "target":
        return "good_entry_poor_exit", "The trade moved at least +1R in favour (or later reached its target) but closed with a loss."
    return "normal_uncertainty", "Entry met the rules and the loss stayed within the planned risk: normal uncertainty."


async def build() -> dict[str, Any]:
    trades = forensics._closed_positions()
    spy = market.load_candles("SPY", "1d")
    made = 0
    for t in trades:
        with session_scope() as s:
            exists = s.scalars(select(TradeLesson).where(TradeLesson.position_id == t["id"],
                                                         TradeLesson.engine_version == VERSION)).first()
        if exists:
            continue
        try:
            df = market.load_candles(t["symbol"], "1d")
            t["ctx"] = forensics.trade_context(t, df, spy) if len(df) else {}
            t["r"] = forensics._r_multiple(t)
            gap_news = False
            news = _news_between(t["symbol"], t["opened_at"], t["closed_at"] or utcnow())
            if len(df) and t["atr"]:
                held = df[(df.index >= t["opened_at"] - timedelta(days=1)) & (df.index <= (t["closed_at"] or utcnow()))]
                gaps = (held["open"] - held["close"].shift()).dropna()
                gap_news = bool(news) and bool((gaps <= -2 * t["atr"]).any())
            cat, why = categorize(t, gap_news)
            dec = _buy_decision(t["id"])
            record = {
                "category_label": CATS[cat], "why": why, "entry_reasoning": t["entry_reason"], "exit_reasoning": t["exit_reason"],
                "market_conditions": (t["ctx"] or {}).get("market"), "technical_signals": (t["ctx"] or {}).get("entry"),
                "gates_at_entry": (t["ctx"] or {}).get("gates_v2"), "mfe_r": (t["ctx"] or {}).get("mfe_r"),
                "mae_r": (t["ctx"] or {}).get("mae_r"), "after_exit": (t["ctx"] or {}).get("after_exit"),
                "fundamentals_at_entry": _snapshot_before(t["symbol"], t["opened_at"]) or
                {"recorded": False, "text": "No fundamental snapshot was recorded before this entry; it is not "
                                            "reconstructed afterwards to avoid hindsight."},
                "news_at_entry": _news_between(t["symbol"], t["opened_at"] - timedelta(days=3), t["opened_at"]),
                "news_during_trade": news, "decision": dec, "result": {"pnl": t["pnl"], "r": t["r"], "fees": t["fees"]},
                "opened_at": t["opened_at"].isoformat() if t["opened_at"] else None,
                "closed_at": t["closed_at"].isoformat() if t["closed_at"] else None,
            }
            strat = ((dec or {}).get("factors") or {}).get("engine_version") or "v1"
            with session_scope() as s:
                s.add(TradeLesson(position_id=t["id"], symbol=t["symbol"], engine_version=VERSION,
                                  strategy_version=f"agent-{strat}", category=cat, result_r=t["r"],
                                  record=de_json(record)))
            made += 1
        except Exception as e:  # noqa: BLE001
            health.failure("lessons", e, kind="job", symbol=t["symbol"])
    return {"created": made, "closed_trades": len(trades)}


def de_json(x: Any) -> Any:
    from app.services.strategies import jsonable

    return jsonable(x)


def summary() -> dict[str, Any]:
    with session_scope() as s:
        rows = s.scalars(select(TradeLesson).where(TradeLesson.engine_version == VERSION)
                         .order_by(TradeLesson.position_id)).all()
        items: list[dict[str, Any]] = [{"position_id": r.position_id, "symbol": r.symbol, "category": r.category, "category_label": CATS.get(r.category),
                  "strategy_version": r.strategy_version, "result_r": r.result_r, "record": r.record} for r in rows]
        open_n = len(s.scalars(select(AgentPosition.id).where(AgentPosition.status == "open")).all())
    cats = Counter(i["category"] for i in items)
    gate_fail = Counter(g for i in items for g in ((i["record"].get("gates_at_entry") or {}).get("failed") or []))
    exits = Counter("trend_deterioration_exit" for i in items if (i["record"].get("exit_reasoning") or "").startswith("Trend deterioration"))
    bt = intel_store.latest(forensics.BACKTEST_KIND) or {}
    accepted = set(((bt.get("verdict") or {}).get("accepted")) or [])
    weaknesses = []
    for k, n in list(gate_fail.items()) + list(exits.items()):
        remedy = REMEDY.get(k, k)
        validated = ("v2" in accepted) if remedy != "v2 exits" else ("v1_exits" in accepted)
        package_only = remedy == "v2 exits" and "v2" in accepted and not validated
        status = ("adopted in engine v2 (validated on the hold-out period)" if n >= 3 and validated else
                  "part of the v2 package, which passed the hold-out test; the exit change ALONE did not pass"
                  if n >= 3 and package_only else
                  "recurring, but the fix did not pass the hold-out test" if n >= 3 else
                  "observed fewer than 3 times - no rule change (one loss is not evidence)")
        weaknesses.append({"weakness": de.GATES.get(k, (k.replace("_", " "),))[0] if k in de.GATES else
                           "Exit on one close below the 50-day average", "key": k, "occurrences": n, "remedy": remedy,
                           "status": status})
    weaknesses.sort(key=lambda w: -w["occurrences"])
    return {"lessons": items, "categories": {k: {"label": CATS[k], "count": cats.get(k, 0)} for k in CATS},
            "recurring_weaknesses": weaknesses, "open_positions": open_n,
            "rules": ["Strategy rules are never changed after a single loss.",
                      "A weakness must recur in at least 3 trades before a change is proposed.",
                      "A proposed change must improve the hold-out (unseen) period of the historical test.",
                      "All previous strategy versions and their results are kept."],
            "version": VERSION, "generated_at": utcnow().isoformat()}
