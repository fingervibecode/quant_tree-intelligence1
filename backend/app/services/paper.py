"""Paper trading - 100% SIMULATED. No connection to any broker or exchange account; positions only exist in this DB.

Spot positions fill at the live/delayed quote +/- slippage, with a percentage fee.
Binary research positions ($1 payout) settle against the real stored settlement-bar close at expiry."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.db import session_scope
from app.models import EquitySnapshot, PaperAccount, PaperPosition
from app.reliability import as_utc, utcnow
from app.services import market
from app.services.quant import kalshi_fee

DEFAULT_ACCOUNT = "default"


class PaperError(ValueError):
    pass


def get_or_create_account(name: str = DEFAULT_ACCOUNT, starting: float = 100_000.0) -> dict[str, Any]:
    with session_scope() as s:
        a = s.scalar(select(PaperAccount).where(PaperAccount.name == name))
        if a is None:
            a = PaperAccount(name=name, starting_balance=starting, cash=starting)
            s.add(a)
            s.flush()
        return _acct(a)


def _acct(a: PaperAccount) -> dict[str, Any]:
    return {"id": a.id, "name": a.name, "starting_balance": a.starting_balance, "cash": a.cash, "fee_bps": a.fee_bps,
            "slippage_bps": a.slippage_bps, "simulated": True}


def configure(fee_bps: float, slippage_bps: float, name: str = DEFAULT_ACCOUNT) -> dict[str, Any]:
    if not (0 <= fee_bps <= 500 and 0 <= slippage_bps <= 500):
        raise PaperError("fee/slippage must be within 0..500 bps")
    with session_scope() as s:
        a = _account(s, name)
        a.fee_bps, a.slippage_bps = fee_bps, slippage_bps
        return _acct(a)


def reset(starting: float, name: str = DEFAULT_ACCOUNT) -> dict[str, Any]:
    if not 100 <= starting <= 1e9:
        raise PaperError("starting balance must be between 100 and 1e9")
    with session_scope() as s:
        a = _account(s, name)
        for p in s.scalars(select(PaperPosition).where(PaperPosition.account_id == a.id)):
            s.delete(p)
        for e in s.scalars(select(EquitySnapshot).where(EquitySnapshot.account_id == a.id)):
            s.delete(e)
        a.starting_balance = a.cash = starting
        return _acct(a)


def _account(s: Any, name: str) -> PaperAccount:
    a = s.scalar(select(PaperAccount).where(PaperAccount.name == name))
    if a is None:
        a = PaperAccount(name=name, starting_balance=100_000.0, cash=100_000.0)
        s.add(a)
        s.flush()
    return a


async def _price(symbol: str, asset_class: str, for_fill: bool = False) -> tuple[float, str, str]:
    """Current price for marking (default) or for a simulated fill.

    A fill additionally needs a market that is trading: an equity order placed while the market is closed would
    otherwise "fill" at the last close, which no real order could get.
    """
    q = await (market.crypto_quote(symbol) if asset_class == "crypto" else market.equity_quote(symbol))
    if q["quality"] not in ("live", "delayed"):
        raise PaperError(f"refusing to simulate a fill on {q['quality']} data for {symbol}")
    if for_fill:
        if (q.get("extra") or {}).get("market_session") == "closed" or q["freshness"]["status"] == "market_closed":
            raise PaperError(f"{symbol}: market is closed - simulated equity fills are only made while it trades "
                             "(regular or extended hours)")
        if q["freshness"]["status"] == "stale":
            raise PaperError(f"refusing to simulate a fill on stale data for {symbol}")
    return float(q["price"]), q["source"], q["quality"]


async def open_spot(symbol: str, asset_class: str, side: str, notional: float, name: str = DEFAULT_ACCOUNT) -> dict[str, Any]:
    if side not in ("long", "short"):
        raise PaperError("side must be long or short")
    if not 1 <= notional <= 1e8:
        raise PaperError("notional must be between 1 and 1e8")
    px, src, quality = await _price(symbol, asset_class, for_fill=True)
    with session_scope() as s:
        a = _account(s, name)
        slip = a.slippage_bps / 1e4
        fill = px * (1 + slip) if side == "long" else px * (1 - slip)
        fee = notional * a.fee_bps / 1e4
        if notional + fee > a.cash:
            raise PaperError(f"insufficient simulated cash ({a.cash:,.2f})")
        qty = notional / fill
        a.cash -= notional + fee  # shorts post full notional as simulated margin
        p = PaperPosition(account_id=a.id, kind="spot", symbol=symbol, side=side, quantity=qty, entry_price=fill,
                          entry_fee=fee, note=f"{asset_class} | price source {src} ({quality})")
        s.add(p)
        s.flush()
        return _pos(p)


def binary_cost(price: float, contracts: float, slippage: float) -> tuple[float, float]:
    fee = kalshi_fee(price, contracts)
    return contracts * (price + slippage) + fee, fee


async def open_binary(asset: str, strike: float, settle_at: datetime, side: str, price: float, contracts: float,
                      slippage: float = 0.0, name: str = DEFAULT_ACCOUNT) -> dict[str, Any]:
    if side not in ("yes", "no"):
        raise PaperError("side must be yes or no")
    # Timezone-less input is interpreted as UTC (comparing naive and aware datetimes would crash).
    settle_at = settle_at.replace(tzinfo=UTC) if settle_at.tzinfo is None else settle_at.astimezone(UTC)
    if not 0 < price < 1 or contracts <= 0 or contracts > 1e6:
        raise PaperError("price must be in (0,1) and contracts in (0, 1e6]")
    if settle_at <= utcnow() + timedelta(minutes=1):
        raise PaperError("settlement time must be in the future")
    if settle_at > utcnow() + timedelta(days=7):
        raise PaperError("settlement must be within 7 days")
    if settle_at.minute % 5 or settle_at.second:
        raise PaperError("settlement time must align to a 5-minute boundary (UTC)")
    cost, fee = binary_cost(price, contracts, slippage)
    with session_scope() as s:
        a = _account(s, name)
        if cost > a.cash:
            raise PaperError(f"insufficient simulated cash ({a.cash:,.2f})")
        a.cash -= cost
        p = PaperPosition(account_id=a.id, kind="binary", symbol=asset.upper(), side=side, quantity=contracts,
                          entry_price=price + slippage, entry_fee=fee, strike=strike, settle_at=settle_at,
                          note="$1-payout research contract: YES pays if price at settlement > strike")
        s.add(p)
        s.flush()
        return _pos(p)


async def close_spot(position_id: int, name: str = DEFAULT_ACCOUNT) -> dict[str, Any]:
    with session_scope() as s:
        p = s.get(PaperPosition, position_id)
        if p is None or p.status != "open" or p.kind != "spot":
            raise PaperError("no open spot position with that id")
        sym, cls = p.symbol, ("crypto" if p.note.startswith("crypto") else "equity")
    px, _, _ = await _price(sym, cls, for_fill=True)
    with session_scope() as s:
        p = s.get(PaperPosition, position_id)
        a = s.get(PaperAccount, p.account_id)  # type: ignore[union-attr]
        assert p is not None and a is not None
        if p.status != "open":
            raise PaperError("position already closed")
        slip = a.slippage_bps / 1e4
        exit_px = px * (1 - slip) if p.side == "long" else px * (1 + slip)
        notional_entry = p.quantity * p.entry_price
        exit_value = p.quantity * exit_px
        fee = exit_value * a.fee_bps / 1e4
        gross = exit_value - notional_entry if p.side == "long" else notional_entry - exit_value
        a.cash += notional_entry + gross - fee
        p.status, p.exit_price, p.exit_fee, p.closed_at = "closed", exit_px, fee, utcnow()
        p.realized_pnl = gross - fee - p.entry_fee
        return _pos(p)


def settle_binaries() -> int:
    """Settle expired binary positions against the stored real 5m settlement-bar close. If the bar is missing the
    position stays open (and is reported) - it is never settled on a guessed price."""
    n = 0
    with session_scope() as s:
        due = s.scalars(select(PaperPosition).where(PaperPosition.kind == "binary", PaperPosition.status == "open",
                                                    PaperPosition.settle_at <= utcnow() - timedelta(minutes=1))).all()
        for p in due:
            settle = as_utc(p.settle_at)
            assert settle is not None
            bar_ts = settle - timedelta(minutes=5)
            df = market.load_candles(p.symbol, "5m", since=bar_ts - timedelta(minutes=1), limit=None)
            hit = df[df.index == pd.Timestamp(bar_ts)] if not df.empty else df
            if hit.empty:
                if utcnow() - settle > timedelta(days=1):
                    p.status = "unresolved"
                    p.note += " | settlement bar unavailable; position voided at cost"
                    a = s.get(PaperAccount, p.account_id)
                    assert a is not None
                    a.cash += p.quantity * p.entry_price + p.entry_fee
                    p.realized_pnl = 0.0
                continue
            close = float(hit["close"].iloc[0])
            yes_wins = close > (p.strike or 0)
            win = yes_wins if p.side == "yes" else not yes_wins
            a = s.get(PaperAccount, p.account_id)
            assert a is not None
            payout = p.quantity * 1.0 if win else 0.0
            a.cash += payout
            p.status, p.exit_price, p.exit_fee, p.closed_at = "settled", close, 0.0, utcnow()
            p.realized_pnl = payout - p.quantity * p.entry_price - p.entry_fee
            p.note += f" | settled at {close:.2f} vs strike {p.strike:.2f}: {'WIN' if win else 'LOSS'}"
            n += 1
    return n


def _pos(p: PaperPosition) -> dict[str, Any]:
    return {
        "id": p.id, "kind": p.kind, "symbol": p.symbol, "side": p.side, "quantity": p.quantity,
        "entry_price": p.entry_price, "entry_fee": p.entry_fee, "opened_at": as_utc(p.opened_at).isoformat(),  # type: ignore[union-attr]
        "strike": p.strike, "settle_at": as_utc(p.settle_at).isoformat() if p.settle_at else None,  # type: ignore[union-attr]
        "status": p.status, "exit_price": p.exit_price, "exit_fee": p.exit_fee,
        "closed_at": as_utc(p.closed_at).isoformat() if p.closed_at else None,  # type: ignore[union-attr]
        "realized_pnl": p.realized_pnl, "note": p.note, "simulated": True,
    }


async def portfolio(name: str = DEFAULT_ACCOUNT, snapshot: bool = False) -> dict[str, Any]:
    acct = get_or_create_account(name)
    with session_scope() as s:
        pos = [_pos(p) for p in s.scalars(select(PaperPosition).where(PaperPosition.account_id == acct["id"])
                                           .order_by(PaperPosition.opened_at.desc())).all()]
    open_value = 0.0
    unreal = 0.0
    pricing_errors: list[str] = []
    for p in pos:
        if p["status"] != "open":
            continue
        if p["kind"] == "spot":
            cls = "crypto" if p["note"].startswith("crypto") else "equity"
            try:
                px, _, _ = await _price(p["symbol"], cls)
            except Exception as e:  # noqa: BLE001
                pricing_errors.append(f"{p['symbol']}: {e}"[:160])
                p["mark_price"] = None
                p["unrealized_pnl"] = None
                open_value += p["quantity"] * p["entry_price"]  # carried at cost, flagged
                continue
            entry_notional = p["quantity"] * p["entry_price"]
            u = (px - p["entry_price"]) * p["quantity"] * (1 if p["side"] == "long" else -1)
            p["mark_price"], p["unrealized_pnl"] = px, u
            open_value += entry_notional + u
            unreal += u
        else:
            # Binary contracts are carried at cost until settlement (no reliable mark without a live quote).
            p["mark_price"], p["unrealized_pnl"] = None, None
            open_value += p["quantity"] * p["entry_price"]
    equity = acct["cash"] + open_value
    closed = [p for p in pos if p["realized_pnl"] is not None and p["status"] in ("closed", "settled")]
    wins = sum(1 for p in closed if (p["realized_pnl"] or 0) > 0)
    realized = sum(p["realized_pnl"] or 0 for p in closed)
    if snapshot and not pricing_errors:
        with session_scope() as s:
            s.add(EquitySnapshot(account_id=acct["id"], equity=equity, cash=acct["cash"]))
    curve = equity_curve(acct["id"])
    eq = np.array([c["equity"] for c in curve] + [equity])
    mdd = float((1 - eq / np.maximum.accumulate(eq)).max()) if len(eq) else 0.0
    return {
        "label": "SIMULATED PAPER TRADING - no real money, no real orders",
        "account": acct, "equity": equity, "cash": acct["cash"], "open_value": open_value,
        "unrealized_pnl": unreal, "realized_pnl": realized, "total_pnl": equity - acct["starting_balance"],
        "return_pct": (equity / acct["starting_balance"] - 1) * 100,
        "win_rate": wins / len(closed) if closed else None, "closed_trades": len(closed),
        "open_positions": sum(1 for p in pos if p["status"] == "open"), "max_drawdown": mdd,
        "positions": pos, "equity_curve": curve, "pricing_errors": pricing_errors,
    }


def equity_curve(account_id: int) -> list[dict[str, Any]]:
    with session_scope() as s:
        rows = s.execute(select(EquitySnapshot.ts, EquitySnapshot.equity, EquitySnapshot.cash)
                         .where(EquitySnapshot.account_id == account_id).order_by(EquitySnapshot.ts)).all()
    return [{"ts": as_utc(r.ts).isoformat(), "equity": r.equity, "cash": r.cash} for r in rows]  # type: ignore[union-attr]
