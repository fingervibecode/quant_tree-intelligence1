"""Autonomous trading agent - PAPER (simulated) mode.

Each cycle the agent:
1. reads the US market session (exchange calendar) and the market context (VIX regime, S&P 500 trend, daily loss);
2. marks every open position and decides HOLD / SELL (stop-loss, take-profit, trend deterioration) - exits are only
   sent while the regular session is open; outside it the agent keeps monitoring and records what it would do;
3. scores candidates from the watchlist and scanner with a transparent rules model, applies every risk limit, sizes
   positions by risk-to-stop, volatility regime and score quality, and BUYs only when everything passes;
4. records every decision with its reasons, and only books a position after the broker confirms the fill.

It may legitimately do nothing. Nothing here touches real money: the broker layer is simulated (see broker.py).
"""

from __future__ import annotations

import asyncio
import math
import time
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AgentDecision,
    AgentPosition,
    AgentRun,
    EquitySnapshot,
    NewsItem,
    Notification,
    PaperAccount,
    ScanSnapshot,
    UserSetting,
    Watchlist,
)
from app.reliability import as_utc, health, utcnow
from app.services import broker, market, market_hours, signals, vix
from app.services import decision_engine as de

ACCOUNT = "agent"
MAX_NEW_PER_CYCLE = 2
MAX_SYNCS_PER_CYCLE = 8
STOP_ATR = 2.0
TARGET_R = 2.0
TRAIL_ATR = 2.5
_lock = asyncio.Lock()


# ------------------------------------------------------------------ account / settings
def _account(s: Any) -> PaperAccount:
    a = s.scalar(select(PaperAccount).where(PaperAccount.name == ACCOUNT))
    if a is None:
        cfg = get_settings()
        a = PaperAccount(name=ACCOUNT, starting_balance=cfg.agent_starting_balance, cash=cfg.agent_starting_balance,
                         fee_bps=cfg.agent_fee_bps, slippage_bps=cfg.agent_slippage_bps)
        s.add(a)
        s.flush()
    return a


def get_flag(key: str, default: Any) -> Any:
    with session_scope() as s:
        row = s.get(UserSetting, key)
        return default if row is None else row.value


def set_flag(key: str, value: Any) -> None:
    with session_scope() as s:
        row = s.get(UserSetting, key)
        if row is None:
            s.add(UserSetting(key=key, value=value))
        else:
            row.value = value


def is_paused() -> bool:
    return bool(get_flag("agent.paused", False))


def notify(kind: str, title: str, body: str = "", link: str | None = None) -> None:
    with session_scope() as s:
        s.add(Notification(kind=kind, title=title[:256], body=body, link=link))


def reset_account(starting: float) -> dict[str, Any]:
    if not 1_000 <= starting <= 1e9:
        raise ValueError("starting balance must be between 1,000 and 1e9")
    with session_scope() as s:
        if s.scalar(select(func.count()).select_from(AgentPosition).where(AgentPosition.status == "open")):
            raise ValueError("close all open agent positions before resetting the simulated account")
        a = _account(s)
        a.starting_balance = a.cash = starting
        for e in s.scalars(select(EquitySnapshot).where(EquitySnapshot.account_id == a.id)):
            s.delete(e)
    notify("agent", f"Simulated agent account reset to ${starting:,.0f}")
    return {"starting_balance": starting, "simulated": True}


# ------------------------------------------------------------------ portfolio
def _pos_dict(p: AgentPosition) -> dict[str, Any]:
    cur = p.last_price if p.status == "open" else p.exit_price
    mv = (cur or p.entry_price) * p.quantity
    cost = p.entry_price * p.quantity
    unreal = (cur - p.entry_price) * p.quantity - p.entry_fee if (cur and p.status == "open") else None
    risk_ps = p.entry_price - p.initial_stop
    return {
        "id": p.id, "symbol": p.symbol, "name": p.name, "sector": p.sector, "side": p.side, "quantity": p.quantity,
        "entry_price": p.entry_price, "entry_fee": p.entry_fee, "current_price": cur, "market_value": mv,
        "cost_basis": cost, "unrealized_pnl": unreal,
        "unrealized_pct": (cur / p.entry_price - 1) if (cur and p.status == "open") else None,
        "stop_loss": p.stop_loss, "initial_stop": p.initial_stop, "take_profit": p.take_profit,
        "risk_reward": (p.take_profit - p.entry_price) / risk_ps if risk_ps > 0 else None,
        "r_multiple": ((cur - p.entry_price) / risk_ps) if (cur and risk_ps > 0) else None,
        "atr_at_entry": p.atr_at_entry, "confidence": p.confidence, "entry_reason": p.entry_reason,
        "sizing": p.sizing, "status": p.status,
        "opened_at": as_utc(p.opened_at).isoformat(),  # type: ignore[union-attr]
        "closed_at": broker._iso(p.closed_at),
        "exit_price": p.exit_price, "exit_fee": p.exit_fee, "exit_reason": p.exit_reason,
        "realized_pnl": p.realized_pnl,
        "realized_pct": (p.realized_pnl / (cost + p.entry_fee)) if p.realized_pnl is not None and cost else None,
        "last_marked_at": broker._iso(p.last_marked_at),
        "mode": p.mode, "simulated": p.mode == "paper",
    }


async def mark_positions() -> list[str]:
    """Update last price of open positions from fresh quotes. Returns symbols that could not be marked."""
    with session_scope() as s:
        syms = sorted({p.symbol for p in s.scalars(select(AgentPosition).where(AgentPosition.status == "open"))})
    failed = []
    for sym in syms:
        try:
            q = await market.equity_quote(sym)
        except market.NoDataError:
            failed.append(sym)
            continue
        px = float(q["price"])
        with session_scope() as s:
            for p in s.scalars(select(AgentPosition).where(AgentPosition.status == "open", AgentPosition.symbol == sym)):
                p.last_price, p.last_marked_at = px, utcnow()
                p.highest_price = max(p.highest_price, px)
    return failed


def _perf(account_id: int, equity: float, s: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    now = utcnow()
    for label, days in (("daily", 1), ("weekly", 7), ("monthly", 30)):
        snap = s.scalar(select(EquitySnapshot).where(EquitySnapshot.account_id == account_id,
                                                     EquitySnapshot.ts <= now - timedelta(days=days))
                        .order_by(EquitySnapshot.ts.desc()).limit(1))
        out[label] = {"change": equity - snap.equity, "pct": equity / snap.equity - 1,
                      "since": as_utc(snap.ts).isoformat()} if snap else None  # type: ignore[union-attr]
    return out


async def portfolio_state(mark: bool = True) -> dict[str, Any]:
    if mark:
        await mark_positions()
    cfg = get_settings()
    with session_scope() as s:
        a = _account(s)
        opens = [_pos_dict(p) for p in s.scalars(select(AgentPosition).where(AgentPosition.status == "open")
                                                 .order_by(AgentPosition.opened_at))]
        closed = s.scalars(select(AgentPosition).where(AgentPosition.status == "closed")).all()
        realized = sum(p.realized_pnl or 0.0 for p in closed)
        wins = sum(1 for p in closed if (p.realized_pnl or 0) > 0)
        invested = sum(p["market_value"] for p in opens)
        unreal = sum(p["unrealized_pnl"] or 0.0 for p in opens)
        equity = a.cash + invested
        perf = _perf(a.id, equity, s)
        acct = {"cash": a.cash, "starting_balance": a.starting_balance, "id": a.id}
    reserve = cfg.agent_cash_reserve_pct * equity
    by_sector: dict[str, float] = {}
    for p in opens:
        by_sector[p["sector"] or "Unknown"] = by_sector.get(p["sector"] or "Unknown", 0.0) + p["market_value"]
    return {
        "account": ACCOUNT, "mode": "paper", "simulated": True,
        "starting_balance": acct["starting_balance"], "equity": equity, "cash": acct["cash"], "invested": invested,
        "reserved_cash": min(reserve, acct["cash"]), "available_cash": max(0.0, acct["cash"] - reserve),
        "exposure_pct": invested / equity if equity else 0.0,
        "realized_pnl": realized, "unrealized_pnl": unreal,
        "total_return": equity - acct["starting_balance"],
        "total_return_pct": equity / acct["starting_balance"] - 1 if acct["starting_balance"] else None,
        "positions": opens, "open_count": len(opens), "closed_count": len(closed),
        "win_rate": wins / len(closed) if closed else None,
        "allocation": [{"symbol": p["symbol"], "value": p["market_value"], "pct": p["market_value"] / equity if equity else 0}
                       for p in opens] + [{"symbol": "CASH", "value": acct["cash"], "pct": acct["cash"] / equity if equity else 0}],
        "sector_allocation": [{"sector": k, "value": v, "pct": v / equity if equity else 0} for k, v in by_sector.items()],
        "performance": perf,
        "limits": limits(),
    }


def limits() -> dict[str, Any]:
    cfg = get_settings()
    return {"cash_reserve_pct": cfg.agent_cash_reserve_pct, "max_position_pct": cfg.agent_max_position_pct,
            "max_exposure_pct": cfg.agent_max_exposure_pct, "max_positions": cfg.agent_max_positions,
            "risk_per_trade_pct": cfg.agent_risk_per_trade_pct, "min_score": cfg.agent_min_score,
            "fee_bps": cfg.agent_fee_bps, "slippage_bps": cfg.agent_slippage_bps,
            "max_positions_per_sector": cfg.agent_max_sector_positions,
            "daily_loss_limit_pct": cfg.agent_daily_loss_limit_pct, "stop_atr_multiple": STOP_ATR,
            "target_r_multiple": TARGET_R, "trailing_atr_multiple": TRAIL_ATR,
            "max_new_positions_per_cycle": MAX_NEW_PER_CYCLE, "engine_version": cfg.agent_engine_version,
            "exit_rules": exit_rules().__dict__, "earnings_blackout_days": cfg.agent_earnings_blackout_days,
            "quality_gates": [{"key": k, "label": v[0], "why": v[1]} for k, v in de.GATES.items()]
            if cfg.agent_engine_version == "v2" else []}


def exit_rules() -> de.ExitRules:
    return de.EXITS_V2 if get_settings().agent_engine_version == "v2" else de.EXITS_V1


def equity_history(limit: int = 2000) -> list[dict[str, Any]]:
    with session_scope() as s:
        a = _account(s)
        rows = s.scalars(select(EquitySnapshot).where(EquitySnapshot.account_id == a.id)
                         .order_by(EquitySnapshot.ts.desc()).limit(limit)).all()
        return [{"ts": as_utc(r.ts).isoformat(), "equity": r.equity, "cash": r.cash} for r in reversed(rows)]  # type: ignore[union-attr]


def snapshot(equity: float, cash: float) -> None:
    with session_scope() as s:
        a = _account(s)
        s.add(EquitySnapshot(account_id=a.id, equity=equity, cash=cash))


# ------------------------------------------------------------------ data helpers
def news_tone(symbol: str, hours: int = 72) -> tuple[float | None, list[dict[str, Any]]]:
    since = utcnow() - timedelta(hours=hours)
    with session_scope() as s:
        rows = s.scalars(select(NewsItem).where(NewsItem.published_at >= since).order_by(NewsItem.published_at.desc())
                         .limit(800)).all()
        hits = [r for r in rows if symbol in (r.tickers or [])]
        items: list[dict[str, Any]] = [{"id": r.id, "headline": r.headline, "source": r.source, "url": r.url,
                  "published_at": as_utc(r.published_at).isoformat(), "story_type": r.story_type,  # type: ignore[union-attr]
                  "tone": (r.sentiment or {}).get("compound")} for r in hits[:8]]
    tones = [float(i["tone"]) for i in items if i["tone"] is not None]  # type: ignore[arg-type]
    return (sum(tones) / len(tones) if tones else None), items


async def daily_frame(symbol: str, sync_budget: list[int]) -> Any:
    df = market.load_candles(symbol, "1d")
    stale = df.empty or (utcnow() - df.index[-1].to_pydatetime()) > timedelta(days=5)
    if (stale or len(df) < signals.MIN_BARS) and sync_budget[0] > 0:
        sync_budget[0] -= 1
        await market.sync_equity_candles(symbol, "1d")
        df = market.load_candles(symbol, "1d")
    return df


def candidate_symbols() -> list[str]:
    """User's own watchlist + current top scanner scores. Symbols that AI discovery put on the watchlist are NOT
    candidates because of that membership (watchlist additions must never lead to automatic buying)."""
    from app.models import WatchlistInfo

    with session_scope() as s:
        discovered = {w.symbol for w in s.scalars(select(WatchlistInfo).where(WatchlistInfo.source == "ai_discovery"))}
        wl = [w.symbol for w in s.scalars(select(Watchlist)).all()
              if w.kind in ("equity", "etf") and not w.symbol.startswith("^") and "=" not in w.symbol
              and w.symbol not in discovered]
        top = [r.symbol for r in s.scalars(select(ScanSnapshot).where(ScanSnapshot.score.is_not(None))
                                           .order_by(ScanSnapshot.score.desc()).limit(10)).all()]
    out: list[str] = []
    for sym in wl + top:
        if sym not in out:
            out.append(sym)
    return out


def _sector(symbol: str) -> str | None:
    from app.models import UniverseSymbol

    with session_scope() as s:
        u = s.get(UniverseSymbol, symbol)
        return u.sector if u else None


# ------------------------------------------------------------------ decisions
def _record(run_id: int | None, symbol: str, action: str, summary: str, *, name: str = "", price: float | None = None,
            score: float | None = None, confidence: float | None = None, stop: float | None = None,
            target: float | None = None, qty: float | None = None, factors: dict[str, Any] | None = None,
            sizing: dict[str, Any] | None = None, blockers: list[str] | None = None, force: bool = False) -> int | None:
    """Persist a decision. Repeated identical HOLD/SKIP decisions within an hour are not duplicated."""
    blockers = blockers or []
    with session_scope() as s:
        if not force and action in ("HOLD", "SKIP"):
            last = s.scalar(select(AgentDecision).where(AgentDecision.symbol == symbol)
                            .order_by(AgentDecision.id.desc()).limit(1))
            if (last is not None and last.action == action and last.blockers == blockers
                    and utcnow() - as_utc(last.ts) < timedelta(minutes=60)):  # type: ignore[operator]
                return None
        rr = ((target - price) / (price - stop)) if (price and stop and target and price > stop) else None
        d = AgentDecision(run_id=run_id, symbol=symbol, name=name, action=action, price=price, score=score,
                          confidence=confidence, stop_loss=stop, take_profit=target, risk_reward=rr, quantity=qty,
                          summary=summary, factors=factors or {}, sizing=sizing or {}, blockers=blockers)
        s.add(d)
        s.flush()
        return d.id


def _set_outcome(decision_id: int | None, outcome: str, order_id: int | None, position_id: int | None = None) -> None:
    if decision_id is None:
        return
    with session_scope() as s:
        d = s.get(AgentDecision, decision_id)
        if d is not None:
            d.outcome, d.order_id, d.position_id = outcome, order_id, position_id


def decision_dict(d: AgentDecision) -> dict[str, Any]:
    return {"id": d.id, "ts": as_utc(d.ts).isoformat(), "run_id": d.run_id, "symbol": d.symbol, "name": d.name,  # type: ignore[union-attr]
            "action": d.action, "price": d.price, "score": d.score, "confidence": d.confidence,
            "stop_loss": d.stop_loss, "take_profit": d.take_profit, "risk_reward": d.risk_reward,
            "quantity": d.quantity, "summary": d.summary, "factors": d.factors, "sizing": d.sizing,
            "blockers": d.blockers, "outcome": d.outcome, "order_id": d.order_id, "position_id": d.position_id}


def list_decisions(limit: int = 200, symbol: str | None = None, action: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(AgentDecision)
        if symbol:
            q = q.where(AgentDecision.symbol == symbol)
        if action:
            q = q.where(AgentDecision.action == action)
        return [decision_dict(d) for d in s.scalars(q.order_by(AgentDecision.id.desc()).limit(limit)).all()]


def list_positions(status: str = "open", limit: int = 500) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(AgentPosition)
        if status != "all":
            q = q.where(AgentPosition.status == status)
        order = AgentPosition.closed_at.desc() if status == "closed" else AgentPosition.opened_at.desc()
        return [_pos_dict(p) for p in s.scalars(q.order_by(order).limit(limit)).all()]


def list_runs(limit: int = 50) -> list[dict[str, Any]]:
    with session_scope() as s:
        return [{"id": r.id, "ts": as_utc(r.ts).isoformat(), "mode": r.mode, "market_state": r.market_state,  # type: ignore[union-attr]
                 "analysis_only": r.analysis_only, "evaluated": r.evaluated, "actions": r.actions,
                 "duration_s": r.duration_s, "summary": r.summary, "context": r.context, "errors": r.errors}
                for r in s.scalars(select(AgentRun).order_by(AgentRun.id.desc()).limit(limit)).all()]


# ------------------------------------------------------------------ sizing
def size_position(*, equity: float, cash: float, invested: float, price: float, atr: float, score: float,
                  vix_mult: float) -> dict[str, Any]:
    """Risk-based position size with every cap applied. Returns quantity (whole shares) and the reasoning."""
    cfg = get_settings()
    stop_dist = STOP_ATR * atr
    quality = 0.5 + 0.5 * max(0.0, min(1.0, (score - cfg.agent_min_score) / max(1e-9, 1 - cfg.agent_min_score)))
    risk_budget = equity * cfg.agent_risk_per_trade_pct * vix_mult * quality
    fee_mult = 1 + (cfg.agent_fee_bps + cfg.agent_slippage_bps) / 1e4
    caps = {
        "risk": (risk_budget / stop_dist) * price if stop_dist > 0 else 0.0,
        "max_position": cfg.agent_max_position_pct * equity,
        "cash_after_reserve": max(0.0, cash - cfg.agent_cash_reserve_pct * equity) / fee_mult,
        "total_exposure": max(0.0, cfg.agent_max_exposure_pct * equity - invested),
    }
    binding = min(caps, key=lambda k: caps[k])
    notional = caps[binding]
    qty = math.floor(notional / price) if price > 0 else 0
    return {
        "quantity": qty, "notional": qty * price, "binding_limit": binding, "caps": caps,
        "risk_budget": risk_budget, "stop_distance": stop_dist, "quality_factor": quality, "vix_multiplier": vix_mult,
        "risk_at_stop": qty * stop_dist, "pct_of_equity": (qty * price / equity) if equity else 0.0,
        "explanation": (f"Risk budget {cfg.agent_risk_per_trade_pct:.2%} of equity x VIX multiplier {vix_mult:.2f} x "
                        f"quality {quality:.2f} = ${risk_budget:,.0f}; stop {STOP_ATR:g} ATR = ${stop_dist:.2f}/share. "
                        f"Binding limit: {binding.replace('_', ' ')} -> {qty} shares (${qty * price:,.0f}, "
                        f"{(qty * price / equity if equity else 0):.1%} of equity)."),
    }


# ------------------------------------------------------------------ cycle
async def market_context(errors: list[str]) -> dict[str, Any]:
    ctx: dict[str, Any] = {}
    try:
        v = await market.equity_quote("^VIX")
        r = vix.regime_of(float(v["price"]))
        ctx["vix"] = {"value": float(v["price"]), "regime": r["name"], "sizing_multiplier": r["sizing_multiplier"]}
    except market.NoDataError as e:
        errors.append(f"VIX unavailable: {e}"[:200])
        ctx["vix"] = {"value": None, "regime": "unknown", "sizing_multiplier": 0.5}
    try:
        spy = market.load_candles("SPY", "1d")
        if len(spy) < 200:
            await market.sync_equity_candles("SPY", "1d")
            spy = market.load_candles("SPY", "1d")
        if len(spy) >= 200:
            c = spy["close"]
            s200 = float(c.rolling(200).mean().iloc[-1])
            ctx["spy"] = {"close": float(c.iloc[-1]), "sma200": s200, "risk_on": float(c.iloc[-1]) > s200}
    except Exception as e:  # noqa: BLE001
        errors.append(f"SPY trend unavailable: {e}"[:200])
    return ctx


async def run_cycle(force: bool = False) -> dict[str, Any]:
    if _lock.locked():
        return {"skipped": "a cycle is already running"}
    async with _lock:
        return await _run_cycle(force)


async def _run_cycle(force: bool) -> dict[str, Any]:  # noqa: C901, PLR0912, PLR0915
    cfg = get_settings()
    t0 = time.monotonic()
    errors: list[str] = []
    st = market_hours.status(market_hours.PRIMARY_US)
    paused = is_paused()
    if not cfg.agent_enabled and not force:
        return {"skipped": "agent disabled by configuration (QTI_AGENT_ENABLED=false)"}
    trading_allowed = st["state"] == "regular" and not paused
    with session_scope() as s:
        run = AgentRun(mode="paper", market_state=st["state"], analysis_only=not trading_allowed)
        s.add(run)
        s.flush()
        run_id = run.id
    failed_marks = await mark_positions()
    if failed_marks:
        errors.append(f"could not mark: {', '.join(failed_marks)}")
    ctx = await market_context(errors)
    pf = await portfolio_state(mark=False)
    equity, cash, invested = pf["equity"], pf["cash"], pf["invested"]
    actions = 0
    evaluated = 0
    budget = [MAX_SYNCS_PER_CYCLE]
    closed_why = "agent paused by user" if paused else f"market {st['state']}" + (f" ({st['reason']})" if st.get("reason") else "")

    # ---- daily loss guard
    day_change = (pf["performance"].get("daily") or {}).get("pct")
    loss_halt = day_change is not None and day_change <= -cfg.agent_daily_loss_limit_pct

    # ---- 1. manage open positions
    for p in pf["positions"]:
        evaluated += 1
        sym, px = p["symbol"], p["current_price"]
        if px is None:
            _record(run_id, sym, "HOLD", "No current price; cannot evaluate. Position unchanged.", name=p["name"],
                    blockers=["no_price"])
            continue
        try:
            df = await daily_frame(sym, budget)
            pm: dict[str, Any] | None = signals.metrics(df) if len(df) >= 30 else None
        except Exception as e:  # noqa: BLE001
            errors.append(f"{sym} history: {e}"[:200])
            pm = None
        exit_reason = None
        rules = exit_rules()
        if px <= p["stop_loss"]:
            exit_reason = f"Stop-loss hit: price {px:.2f} <= stop {p['stop_loss']:.2f}."
        elif px >= p["take_profit"]:
            exit_reason = f"Take-profit reached: price {px:.2f} >= target {p['take_profit']:.2f}."
        elif (rules.trend_exit and pm and pm.get("sma50") and pm["price"] < pm["sma50"] and (pm.get("macd_hist") or 0) < 0
              and px < p["entry_price"]):
            exit_reason = (f"Trend deterioration: daily close {pm['price']:.2f} below 50-day average {pm['sma50']:.2f} "
                           "with negative MACD momentum while the trade is under water.")
        elif rules.time_stop and pm is not None:
            with session_scope() as s:
                ap0 = s.get(AgentPosition, p["id"])
                opened = as_utc(ap0.opened_at) if ap0 else None
                r0 = (ap0.entry_price - ap0.initial_stop) if ap0 else 0.0
            if opened is not None and r0 > 0:
                held_days = int(((df.index.normalize() > pd_ts(opened).normalize())).sum())
                if held_days >= rules.time_stop and px < p["entry_price"] + 0.5 * r0:
                    exit_reason = (f"Time stop (engine v2): {held_days} sessions held without reaching +0.5R "
                                   f"(price {px:.2f}, entry {p['entry_price']:.2f}); capital is freed for better setups.")
        # Trailing stop: once the trade is far enough in profit, trail at highest - TRAIL_ATR*ATR (never lowered).
        new_stop = None
        with session_scope() as s:
            ap = s.get(AgentPosition, p["id"])
            assert ap is not None
            if ap.highest_price >= ap.entry_price + rules.trail_trigger_atr * ap.atr_at_entry:
                cand = max(ap.entry_price, ap.highest_price - rules.trail_atr * ap.atr_at_entry)
                if cand > ap.stop_loss:
                    ap.stop_loss = new_stop = cand
        if exit_reason is None:
            msg = (f"HOLD {sym}: price {px:.2f}, stop {new_stop or p['stop_loss']:.2f}, target {p['take_profit']:.2f}, "
                   f"unrealized {p['unrealized_pnl'] or 0:+,.2f}.")
            if new_stop:
                msg += f" Trailing stop raised to {new_stop:.2f} (highest price - {rules.trail_atr:g} ATR)."
            _record(run_id, sym, "HOLD", msg, name=p["name"], price=px, stop=new_stop or p["stop_loss"],
                    target=p["take_profit"], qty=p["quantity"], confidence=p["confidence"],
                    blockers=["stop_raised"] if new_stop else [], force=bool(new_stop))
            continue
        if not trading_allowed:
            _record(run_id, sym, "HOLD", f"Exit signal ({exit_reason}) but no order sent: {closed_why}. Will act when "
                    "the regular session opens if the signal persists.", name=p["name"], price=px,
                    stop=p["stop_loss"], target=p["take_profit"], blockers=["market_closed_exit_pending"])
            continue
        did = _record(run_id, sym, "SELL", exit_reason, name=p["name"], price=px, stop=p["stop_loss"],
                      target=p["take_profit"], qty=p["quantity"], confidence=p["confidence"], force=True)
        o = await broker.submit(broker.OrderRequest(
            client_order_id=f"agent-r{run_id}-p{p['id']}-close", symbol=sym, side="sell", quantity=p["quantity"],
            intent="close", decision_id=did, position_id=p["id"]))
        if o["status"] == "filled":
            with session_scope() as s:
                ap = s.get(AgentPosition, p["id"])
                a = _account(s)
                assert ap is not None
                proceeds = o["fill_price"] * ap.quantity - o["fee"]
                a.cash += proceeds
                ap.status, ap.exit_price, ap.exit_fee, ap.closed_at = "closed", o["fill_price"], o["fee"], utcnow()
                ap.exit_reason = exit_reason
                ap.realized_pnl = (o["fill_price"] - ap.entry_price) * ap.quantity - ap.entry_fee - o["fee"]
                pnl = ap.realized_pnl
            cash += o["fill_price"] * p["quantity"] - o["fee"]
            invested -= p["market_value"]
            _set_outcome(did, "order_filled", o["id"], p["id"])
            actions += 1
            notify("trade", f"SELL {sym} filled @ {o['fill_price']:.2f} (simulated)",
                   f"{exit_reason} Realized P&L {pnl:+,.2f}.", "/trades")
        else:
            _set_outcome(did, "order_rejected", o["id"], p["id"])
            notify("trade", f"SELL {sym} rejected", o.get("reject_reason") or "", "/trades")

    # ---- 2. look for new entries
    with session_scope() as s:
        held = {p.symbol for p in s.scalars(select(AgentPosition).where(AgentPosition.status == "open"))}
        sector_counts: dict[str, int] = {}
        for p in s.scalars(select(AgentPosition).where(AgentPosition.status == "open")):
            sector_counts[p.sector or "Unknown"] = sector_counts.get(p.sector or "Unknown", 0) + 1
    vix_mult = float(ctx["vix"]["sizing_multiplier"])
    min_score = cfg.agent_min_score + (0.0 if (ctx.get("spy") or {}).get("risk_on", True) else 0.05)
    global_blockers: list[str] = []
    if not trading_allowed:
        global_blockers.append("market_closed" if not paused else "paused")
    if vix_mult <= 0:
        global_blockers.append("vix_extreme")
    if loss_halt:
        global_blockers.append("daily_loss_limit")
    if len(held) >= cfg.agent_max_positions:
        global_blockers.append("max_positions")

    scored: list[dict[str, Any]] = []
    for sym in candidate_symbols():
        if sym in held:
            continue
        evaluated += 1
        try:
            df = await daily_frame(sym, budget)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{sym} history: {e}"[:200])
            continue
        if len(df) < signals.MIN_BARS:
            continue  # recorded in run context only (not enough history to judge)
        try:
            m = signals.metrics(df)
        except ValueError as e:
            errors.append(f"{sym}: {e}"[:200])
            continue
        tone, _ = news_tone(sym)
        sc = signals.score(m, tone)
        scored.append({"symbol": sym, "metrics": m, "score": sc, "df": df})
    scored.sort(key=lambda x: x["score"]["score"], reverse=True)
    engine = cfg.agent_engine_version
    spy_df = market.load_candles("SPY", "1d") if engine == "v2" else None
    if spy_df is not None and len(spy_df) < 200:
        spy_df = None
        errors.append("engine v2: SPY history unavailable, new entries blocked")

    new_count = 0
    for c in scored:
        sym, m, sc = c["symbol"], c["metrics"], c["score"]
        conf = round(sc["score"] * sc["completeness"], 4)
        blockers = list(global_blockers)
        if sc["score"] < min_score:
            blockers.append("score_below_threshold")
        if not m.get("atr14"):
            blockers.append("no_atr")
        if (m.get("rsi14") or 0) > 78:
            blockers.append("overbought")
        sector = _sector(sym)
        if sector and sector_counts.get(sector, 0) >= cfg.agent_max_sector_positions:
            blockers.append("sector_limit")
        if new_count >= MAX_NEW_PER_CYCLE:
            blockers.append("max_new_per_cycle")
        gates: dict[str, Any] | None = None
        if engine == "v2" and sc["score"] >= min_score - 0.1:
            if spy_df is None:
                blockers.append("gate:market_data")
            else:
                gates = de.live_gates(c["df"], spy_df)
                blockers.extend(f"gate:{k}" for k in gates["failed"])
                ev = await _earnings_blackout(sym)
                if ev:
                    blockers.append("earnings_soon")
                    gates["earnings"] = ev
        top = sorted([f for f in sc["factors"] if f.get("sub_score") is not None],
                     key=lambda f: f.get("contribution", 0), reverse=True)
        why = "; ".join(f["explanation"] for f in top[:3])
        stop = m["price"] - STOP_ATR * (m.get("atr14") or 0)
        target = m["price"] + TARGET_R * STOP_ATR * (m.get("atr14") or 0)
        factors = {"score": sc, "metrics": {k: m.get(k) for k in ("price", "trend", "rsi14", "atr_pct", "ret_20d",
                                                                    "ret_60d", "rvol", "sma50", "sma200", "as_of")},
                   "context": ctx, "min_score": min_score, "engine_version": engine, "gates": gates}
        if blockers:
            if sc["score"] >= min_score - 0.1 or "score_below_threshold" not in blockers:
                _record(run_id, sym, "SKIP", f"Score {sc['score']:.2f} (min {min_score:.2f}). Not bought: "
                        f"{', '.join(blockers)}. {why}", price=m["price"], score=sc["score"], confidence=conf,
                        stop=stop, target=target, factors=factors, blockers=blockers)
            continue
        quote_px = m["price"]
        try:
            q = await market.equity_quote(sym)
            quote_px = float(q["price"])
            name = str((q.get("extra") or {}).get("name") or "")
        except market.NoDataError as e:
            _record(run_id, sym, "SKIP", f"No live quote: {e}", score=sc["score"], blockers=["no_quote"])
            continue
        sz = size_position(equity=equity, cash=cash, invested=invested, price=quote_px, atr=float(m["atr14"]),
                           score=sc["score"], vix_mult=vix_mult)
        if sz["quantity"] < 1 or sz["notional"] < 250:
            _record(run_id, sym, "SKIP", f"Qualified (score {sc['score']:.2f}) but the position would be too small: "
                    f"{sz['explanation']}", name=name, price=quote_px, score=sc["score"], confidence=conf,
                    sizing=sz, factors=factors, blockers=["size_too_small"])
            continue
        did = _record(run_id, sym, "BUY", f"BUY {sym}: score {sc['score']:.2f} >= {min_score:.2f}. {why} "
                      f"Sizing: {sz['explanation']}", name=name, price=quote_px, score=sc["score"], confidence=conf,
                      stop=quote_px - sz["stop_distance"], target=quote_px + TARGET_R * sz["stop_distance"],
                      qty=sz["quantity"], factors=factors, sizing=sz, force=True)
        o = await broker.submit(broker.OrderRequest(client_order_id=f"agent-r{run_id}-{sym}-open", symbol=sym,
                                                    side="buy", quantity=sz["quantity"], intent="open", decision_id=did))
        if o["status"] != "filled":
            _set_outcome(did, "order_rejected", o["id"])
            notify("trade", f"BUY {sym} rejected", o.get("reject_reason") or "", "/trades")
            continue
        fill, fee = float(o["fill_price"]), float(o["fee"])
        with session_scope() as s:
            a = _account(s)
            cost = fill * sz["quantity"] + fee
            if cost > a.cash:  # should be impossible after sizing; never let cash go negative
                errors.append(f"{sym}: fill cost exceeds cash; position not booked")
                _set_outcome(did, "order_rejected", o["id"])
                continue
            a.cash -= cost
            ap = AgentPosition(symbol=sym, name=name, sector=sector, quantity=sz["quantity"], entry_price=fill,
                               entry_fee=fee, stop_loss=fill - sz["stop_distance"],
                               take_profit=fill + TARGET_R * sz["stop_distance"],
                               initial_stop=fill - sz["stop_distance"], atr_at_entry=float(m["atr14"]),
                               highest_price=fill, confidence=conf, entry_reason=why, sizing=sz, last_price=fill,
                               last_marked_at=utcnow())
            s.add(ap)
            s.flush()
            pid = ap.id
        broker.link_position(o["id"], pid)
        _set_outcome(did, "order_filled", o["id"], pid)
        cash -= fill * sz["quantity"] + fee
        invested += fill * sz["quantity"]
        held.add(sym)
        if sector:
            sector_counts[sector] = sector_counts.get(sector, 0) + 1
        new_count += 1
        actions += 1
        notify("trade", f"BUY {sym} filled @ {fill:.2f} (simulated)", f"{sz['quantity']} shares. {why}", "/trades")
        if len(held) >= cfg.agent_max_positions:
            global_blockers.append("max_positions")

    pf2 = await portfolio_state(mark=False)
    snapshot(pf2["equity"], pf2["cash"])
    dur = time.monotonic() - t0
    summary = (f"{st['state']} session; evaluated {evaluated}; {actions} order(s) filled. "
               + ("Trading active." if trading_allowed else f"Analysis only - {closed_why}.")
               + (f" New entries blocked: {', '.join(global_blockers)}." if global_blockers else ""))
    with session_scope() as s:
        r = s.get(AgentRun, run_id)
        assert r is not None
        r.evaluated, r.actions, r.duration_s, r.summary, r.errors = evaluated, actions, round(dur, 2), summary, errors
        r.context = {**ctx, "global_blockers": global_blockers, "min_score": min_score,
                     "candidates_scored": len(scored), "top": [{"symbol": c["symbol"], "score": c["score"]["score"]}
                                                                for c in scored[:10]]}
    if errors:
        health.failure("agent", "; ".join(errors)[:300], kind="agent")
    else:
        health.success("agent", kind="agent", actions=actions)
    return {"run_id": run_id, "summary": summary, "actions": actions, "evaluated": evaluated, "errors": errors}


def pd_ts(dt: Any) -> Any:
    import pandas as pd

    return pd.Timestamp(dt)


async def _earnings_blackout(symbol: str) -> dict[str, Any] | None:
    """Upcoming earnings within the blackout window (confirmed or estimated), else None."""
    from app.services import events

    try:
        e = await events.next_earnings(symbol)
    except Exception as ex:  # noqa: BLE001
        health.failure("agent:earnings", ex, kind="agent", symbol=symbol)
        return None
    days = (e or {}).get("days_until")
    if days is not None and 0 <= days <= get_settings().agent_earnings_blackout_days:
        return e
    return None


def status() -> dict[str, Any]:
    cfg = get_settings()
    st = market_hours.status(market_hours.PRIMARY_US)
    runs = list_runs(1)
    return {
        "mode": "paper", "simulated": True, "enabled": cfg.agent_enabled, "paused": is_paused(),
        "live_trading_enabled": False, "live_trading_note": "Live trading is not available in this build: the live broker "
        "adapter is a disabled stub. All orders are simulated.",
        "trading_active": cfg.agent_enabled and not is_paused() and st["state"] == "regular",
        "market": st, "interval_seconds": cfg.agent_interval_seconds, "last_run": runs[0] if runs else None,
        "limits": limits(),
    }
