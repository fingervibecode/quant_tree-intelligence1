"""Risk Manager, Budget Manager and Order Executor (paper ticket preview only).

Checks and sizing re-implemented from trader-risk/check.py and trader-budget/size.py of
github.com/Jakeschincariol/day-trader-skill (MIT), using QTI's simulated paper account and paper-agent limits
instead of a config file. The Order Executor of the original connects to a broker; in QTI it is deliberately
disconnected and only previews a ticket. Nothing in this module places, queues or sends an order.
"""

from __future__ import annotations

import math
from datetime import time
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import TradeOrder
from app.services.skills11.common import finding, na, now_ny, session_close

MAX_TRADES_PER_DAY = 3        # trader-budget example config
MIN_REWARD_RISK = 1.0         # trader-risk default (QTI's own day-trading engine asks for 2.0 to confirm)
MIN_ORDER_USD = 5.0
NO_ENTRIES_BEFORE = time(9, 45)
NO_ENTRIES_AFTER = time(15, 30)
TIMING_CHECKS = {"window", "trades"}


def limits(account: dict[str, Any]) -> dict[str, Any]:
    cfg = get_settings()
    equity = float(account.get("equity") or cfg.agent_starting_balance)
    return {"equity": equity, "cash": float(account.get("cash") or equity),
            "max_loss_per_trade_usd": round(equity * cfg.agent_risk_per_trade_pct, 2),
            "max_daily_loss_usd": round(equity * cfg.agent_daily_loss_limit_pct, 2),
            "max_position_pct": cfg.agent_max_position_pct, "cash_buffer_pct": cfg.agent_cash_reserve_pct,
            "max_order_usd": round(equity * cfg.agent_max_position_pct, 2), "min_order_usd": MIN_ORDER_USD,
            "max_trades_per_day": MAX_TRADES_PER_DAY, "min_reward_risk": MIN_REWARD_RISK,
            "entry_window": f"{NO_ENTRIES_BEFORE:%H:%M}-{NO_ENTRIES_AFTER:%H:%M} New York",
            "basis": "QTI paper-agent settings applied to the simulated paper account (SIMULATED)."}


def entries_today() -> list[dict[str, Any]]:
    """Paper entries the QTI agent placed today (New York date): they count against the day limits."""
    today = now_ny().date()
    with session_scope() as s:
        rows = s.scalars(select(TradeOrder).where(TradeOrder.intent == "open", TradeOrder.mode == "paper")
                         .order_by(TradeOrder.created_at.desc()).limit(50)).all()
        return [{"symbol": r.symbol, "status": r.status, "qty": r.quantity, "price": r.fill_price or r.reference_price}
                for r in rows if r.created_at and r.created_at.astimezone(now_ny().tzinfo).date() == today]


# ------------------------------------------------------------------ Budget Manager
def size(plan: dict[str, Any], lim: dict[str, Any]) -> dict[str, Any]:
    """Whole shares inside four limits; says which limit decided. Zero shares is a refusal."""
    entry, stop = float(plan["entry"]), float(plan["stop"])
    risk = entry - stop
    if risk <= 0:
        return {"ok": False, "reason": "Refused: the stop is not below the entry."}
    cash_usable = max(0.0, min(lim["cash"], lim["equity"]) - lim["equity"] * lim["cash_buffer_pct"])
    caps = {"max loss": math.floor(lim["max_loss_per_trade_usd"] / risk + 1e-9),
            "position cap": math.floor(lim["equity"] * lim["max_position_pct"] / entry),
            "max order": math.floor(lim["max_order_usd"] / entry),
            "cash": math.floor(cash_usable / entry)}
    decided = min(caps, key=lambda k: caps[k])
    qty = max(0, caps[decided])
    out = {"limits": caps, "decided_by": decided, "qty": qty, "notional": round(qty * entry, 2),
           "max_loss_at_stop": round(qty * risk, 2), "risk_per_share": round(risk, 2)}
    if qty == 0:
        return out | {"ok": False, "reason": f"Refused: zero shares fit the {decided} limit."}
    if out["notional"] < lim["min_order_usd"]:
        return out | {"ok": False, "reason": "Refused: under the minimum order."}
    return out | {"ok": True}


def budget_finding(sz: dict[str, Any] | None, horizon: str, price: float | None = None,
                   lim: dict[str, Any] | None = None) -> dict[str, Any]:
    if horizon == "long":
        if not price or not lim:
            return na("budget", "No price to size a long-term research position.")
        notional = lim["equity"] * lim["max_position_pct"]
        return finding("budget", stance="context", summary=f"A full research position would be at most "
                       f"{lim['max_position_pct']:.0%} of the simulated paper account (${notional:,.0f}), about "
                       f"{math.floor(notional / price)} shares/units at {price:,.2f}.",
                       points=["Sizing for research only; nothing is bought."], data={"notional": notional})
    if sz is None:
        return na("budget", "No valid plan to size.")
    if not sz.get("ok"):
        return finding("budget", stance="contradict", strength=0.6, summary=sz.get("reason", "Refused."),
                       critical=sz.get("reason"), data=sz)
    return finding("budget", stance="context",
                   summary=f"{sz['qty']} shares (${sz['notional']:,.2f}), decided by the {sz['decided_by']} limit; "
                           f"max loss at the stop ${sz['max_loss_at_stop']:,.2f}.",
                   points=["Limits in shares: " + ", ".join(f"{k} {v}" for k, v in sz["limits"].items()) + ".",
                           "A stop is an order, not a promise: in a fast market it can fill below the stop.",
                           "Paper sizing on the simulated account; nothing is placed."], data=sz, reliability="high")


# ------------------------------------------------------------------ Risk Manager
def check_day(plan: dict[str, Any], sz: dict[str, Any], lim: dict[str, Any]) -> dict[str, Any]:
    """PASS / BLOCK with the reason for each check, as trader-risk does for an entry."""
    checks: list[dict[str, Any]] = []

    def add(key: str, ok: bool, text: str) -> None:
        checks.append({"check": key, "pass": ok, "text": text})

    entry, stop = float(plan["entry"]), float(plan["stop"])
    target = float(plan.get("target") or 0)
    qty = int(sz.get("qty") or 0)
    add("stop", stop < entry, f"Stop {stop} {'below' if stop < entry else 'NOT below'} the entry {entry}.")
    loss = qty * (entry - stop)
    add("loss", loss <= lim["max_loss_per_trade_usd"] + 1e-9,
        f"{qty} shares x {entry - stop:.2f} risk a share = ${loss:,.2f} at the stop (limit ${lim['max_loss_per_trade_usd']:,.2f}).")
    rr = (target - entry) / (entry - stop) if entry > stop and target else 0.0
    add("reward:risk", rr >= lim["min_reward_risk"], f"Reward:risk {rr:.2f} (minimum {lim['min_reward_risk']:g}).")
    today = entries_today()
    placed = [e for e in today if e["status"] in ("filled", "submitted", "pending")]
    add("trades", len(placed) < lim["max_trades_per_day"],
        f"{len(placed)} of {lim['max_trades_per_day']} paper entries already placed today.")
    now = now_ny()
    close_t = session_close(now.date())
    cutoff = NO_ENTRIES_AFTER if close_t == time(16, 0) else time(12, 30)
    if close_t is None:
        add("window", False, "The market is closed today.")
    else:
        inside = NO_ENTRIES_BEFORE <= now.time() <= cutoff
        add("window", inside, f"It is {now:%H:%M} New York; entries allowed {NO_ENTRIES_BEFORE:%H:%M}-{cutoff:%H:%M}.")
    notional = qty * entry
    add("position", notional <= lim["equity"] * lim["max_position_pct"] + 1e-6,
        f"Position ${notional:,.0f} vs cap {lim['max_position_pct']:.0%} of the paper account.")
    blocked = [c for c in checks if not c["pass"]]
    return {"verdict": "BLOCK" if blocked else "PASS", "checks": checks, "blocked_by": [c["check"] for c in blocked],
            "max_loss": round(loss, 2), "reward_risk": round(rr, 2), "today_entries": len(placed)}


def check_long(asset: dict[str, Any], lim: dict[str, Any]) -> dict[str, Any]:
    """Long-term research limits: liquidity, volatility, drawdown, financial distress, fund concentration."""
    checks: list[dict[str, Any]] = []

    def add(key: str, ok: bool | None, text: str, critical: bool = False) -> None:
        checks.append({"check": key, "pass": ok, "text": text, "critical": critical})

    adv = asset.get("adv_usd")
    if asset.get("asset_class") != "fund":
        add("liquidity", None if adv is None else adv >= 5e6,
            "Average daily dollar volume unknown." if adv is None else f"Average daily dollar volume ${adv / 1e6:,.1f}M "
            "(research minimum $5M).", critical=adv is not None and adv < 1e6)
    vol = asset.get("vol_ann")
    if vol is not None:
        add("volatility", vol <= 0.6, f"Annualised volatility {vol:.0%} (research limit 60%).")
    dd = asset.get("max_dd_1y")
    if dd is not None:
        add("drawdown", dd >= -0.5, f"Worst peak-to-trough fall over 1 year {dd:.0%}.")
    fh = asset.get("financial_health")
    if fh in ("financially_distressed", "structurally_weak"):
        add("financial distress", False, f"QTI company research classifies it as {fh.replace('_', ' ')}.", critical=True)
    t10 = asset.get("top10_pct")
    if t10 is not None:
        add("concentration", t10 <= 0.6, f"Top-10 holdings are {t10:.0%} of the fund.")
    failed = [c for c in checks if c["pass"] is False]
    crit = [c for c in failed if c["critical"]]
    return {"verdict": "BLOCK" if crit else "CAUTION" if failed else "PASS", "checks": checks,
            "blocked_by": [c["check"] for c in crit], "cautions": [c["check"] for c in failed if not c["critical"]]}


def risk_finding(res: dict[str, Any] | None, horizon: str) -> dict[str, Any]:
    if res is None:
        return na("risk", "No plan to check.")
    pts = [("PASS  " if c["pass"] else "-  " if c["pass"] is None else "FAIL  ") + c["text"] for c in res["checks"]]
    if res["verdict"] == "BLOCK" and horizon == "day" and set(res["blocked_by"]) <= TIMING_CHECKS:
        why = "; ".join(c["text"] for c in res["checks"] if c["pass"] is False)
        return finding("risk", stance="context", summary=f"BLOCK (timing): {why} No new entry now; this is about "
                       "timing, not about the asset.", points=pts, data=res | {"timing_block": True}, reliability="high")
    if res["verdict"] == "BLOCK":
        why = "; ".join(c["text"] for c in res["checks"] if c["pass"] is False and (horizon == "day" or c.get("critical")))
        return finding("risk", stance="contradict", strength=0.8, summary=f"BLOCK: {why}", points=pts, critical=why,
                       data=res, reliability="high")
    if res["verdict"] == "CAUTION":
        return finding("risk", stance="contradict", strength=0.3,
                       summary="Caution: " + ", ".join(res["cautions"]) + " outside the research limits.", points=pts,
                       data=res, reliability="high")
    return finding("risk", stance="context", summary="PASS: every limit holds. A PASS is a rules check, not a recommendation.",
                   points=pts, data=res, reliability="high")


# ------------------------------------------------------------------ Order Executor (preview only)
def ticket(symbol: str, plan: dict[str, Any] | None, sz: dict[str, Any] | None, risk: dict[str, Any] | None) -> dict[str, Any]:
    if not plan or not plan.get("ok") or not sz or not sz.get("ok"):
        return na("broker", "No ticket: there is no sized plan.")
    ready = bool(risk and risk.get("verdict") == "PASS")
    t = {"symbol": symbol, "side": "buy", "qty": sz["qty"], "type": "market", "time_in_force": "day",
         "order_class": "bracket", "stop_loss": plan["stop"], "take_profit": plan["target"],
         "max_loss_at_stop": sz["max_loss_at_stop"], "status": "READY (paper preview)" if ready else "NOT READY"}
    return finding("broker", stance="context",
                   summary=f"Paper ticket preview: buy {sz['qty']} {symbol}, stop-loss {plan['stop']}, take-profit "
                           f"{plan['target']} - {t['status']}. Never sent anywhere.",
                   points=["QTI has no broker connection and never places real orders (LIVE trading disabled).",
                           "The original skill's Alpaca / IBKR route is intentionally not integrated.",
                           "The QTI paper agent decides independently with its own v2 quality gates."],
                   data=t, reliability="high")
