"""Broker abstraction and order lifecycle.

Order states: pending -> submitted -> filled | rejected. An order is only ever marked `filled` when the broker
adapter returns a fill confirmation. Duplicate submissions are prevented by a unique `client_order_id`
(idempotency key): submitting the same key twice returns the existing order instead of trading twice.

Adapters:
* PaperBroker - SIMULATED fills against the current delayed quote, with slippage and fees. No external account.
* LiveBrokerDisabled - placeholder for a future real broker integration. It never sends anything: every order is
  rejected. Real-money execution is deliberately not implemented in this project; adding it would require account
  eligibility, authorization, explicit per-order confirmation and independent risk validation.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import TradeOrder
from app.reliability import as_utc, health, utcnow
from app.services import market, market_hours


@dataclass
class OrderRequest:
    client_order_id: str
    symbol: str
    side: str  # buy | sell
    quantity: float
    intent: str  # open | close | reduce
    account: str = "agent"
    decision_id: int | None = None
    position_id: int | None = None


@dataclass
class Execution:
    ok: bool
    fill_price: float | None = None
    fee: float | None = None
    reason: str | None = None
    reference_price: float | None = None
    price_source: str | None = None
    broker_ref: str | None = None


class Broker(Protocol):
    name: str
    mode: str

    async def execute(self, req: OrderRequest) -> Execution: ...


class PaperBroker:
    """Simulated execution. Only fills during the regular US session, on fresh live/delayed quotes."""

    name = "paper-sim"
    mode = "paper"

    def __init__(self, fee_bps: float | None = None, slippage_bps: float | None = None) -> None:
        cfg = get_settings()
        self.fee_bps = cfg.agent_fee_bps if fee_bps is None else fee_bps
        self.slippage_bps = cfg.agent_slippage_bps if slippage_bps is None else slippage_bps

    async def execute(self, req: OrderRequest) -> Execution:
        st = market_hours.status(market_hours.PRIMARY_US)
        if st["state"] != "regular":
            return Execution(False, reason=f"market not in regular session ({st['state']}; {st.get('reason') or ''})".strip())
        try:
            q = await market.equity_quote(req.symbol, max_age=15)
        except market.NoDataError as e:
            return Execution(False, reason=f"no quote: {e}"[:300])
        if q["quality"] not in ("live", "delayed"):
            return Execution(False, reason=f"quote quality is {q['quality']}; refusing to simulate a fill")
        if q["freshness"]["status"] != "fresh":
            return Execution(False, reason=f"quote is {q['freshness']['status']}; refusing to simulate a fill")
        px = float(q["price"])
        if not px > 0:
            return Execution(False, reason="invalid price")
        slip = self.slippage_bps / 1e4
        fill = px * (1 + slip) if req.side == "buy" else px * (1 - slip)
        fee = abs(req.quantity) * fill * self.fee_bps / 1e4
        return Execution(True, fill_price=fill, fee=fee, reference_price=px,
                         price_source=f"{q['source']} ({q['quality']})", broker_ref=f"SIM-{uuid.uuid4().hex[:12]}")


class LiveBrokerDisabled:
    """No live broker is connected. This adapter refuses every order by design."""

    name = "live-disabled"
    mode = "live"

    async def execute(self, req: OrderRequest) -> Execution:  # noqa: ARG002
        return Execution(False, reason="LIVE trading is disabled: no live broker integration exists in this build. "
                                       "No order was sent anywhere.")


def get_broker() -> Broker:
    cfg = get_settings()
    if cfg.trading_mode.lower() == "live":
        # Even with live_trading_enabled=true there is no live adapter; the stub rejects everything.
        return LiveBrokerDisabled()
    return PaperBroker()


def new_client_order_id(prefix: str = "qti") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:20]}"


def _iso(dt: datetime | None) -> str | None:
    u = as_utc(dt) if dt else None
    return u.isoformat() if u else None


def order_dict(o: TradeOrder) -> dict[str, Any]:
    return {
        "id": o.id, "client_order_id": o.client_order_id, "account": o.account, "mode": o.mode, "broker": o.broker,
        "symbol": o.symbol, "side": o.side, "intent": o.intent, "quantity": o.quantity, "order_type": o.order_type,
        "reference_price": o.reference_price, "status": o.status,
        "created_at": as_utc(o.created_at).isoformat(),  # type: ignore[union-attr]
        "submitted_at": _iso(o.submitted_at), "filled_at": _iso(o.filled_at),
        "fill_price": o.fill_price, "fee": o.fee, "reject_reason": o.reject_reason, "broker_ref": o.broker_ref,
        "decision_id": o.decision_id, "position_id": o.position_id, "price_source": o.price_source,
        "simulated": o.mode == "paper",
    }


async def submit(req: OrderRequest, broker: Broker | None = None) -> dict[str, Any]:
    """Record the order as pending, submit it, and record the broker's answer. Idempotent on client_order_id."""
    if req.side not in ("buy", "sell") or not req.quantity > 0:
        raise ValueError("invalid order: side must be buy/sell and quantity > 0")
    broker = broker or get_broker()
    with session_scope() as s:
        existing = s.scalar(select(TradeOrder).where(TradeOrder.client_order_id == req.client_order_id))
        if existing is not None:
            return {**order_dict(existing), "duplicate": True}
        o = TradeOrder(client_order_id=req.client_order_id, account=req.account, mode=broker.mode, broker=broker.name,
                       symbol=req.symbol, side=req.side, intent=req.intent, quantity=req.quantity, status="pending",
                       decision_id=req.decision_id, position_id=req.position_id)
        s.add(o)
        s.flush()
        oid = o.id
    with session_scope() as s:
        sub = s.get(TradeOrder, oid)
        assert sub is not None
        sub.status, sub.submitted_at = "submitted", utcnow()
    try:
        ex = await broker.execute(req)
    except Exception as e:  # noqa: BLE001 - a broker error must be recorded, never swallowed
        health.failure("broker", e, kind="broker")
        ex = Execution(False, reason=f"broker error: {type(e).__name__}: {e}"[:300])
    with session_scope() as s:
        fin = s.get(TradeOrder, oid)
        assert fin is not None
        fin.reference_price, fin.price_source = ex.reference_price, ex.price_source
        if ex.ok and ex.fill_price:
            fin.status, fin.fill_price, fin.fee, fin.filled_at = "filled", ex.fill_price, ex.fee or 0.0, utcnow()
            fin.broker_ref = ex.broker_ref
            health.success("broker", kind="broker", broker=broker.name)
        else:
            fin.status, fin.reject_reason = "rejected", ex.reason or "rejected"
        return order_dict(fin)


def link_position(order_id: int, position_id: int) -> None:
    with session_scope() as s:
        o = s.get(TradeOrder, order_id)
        if o is not None:
            o.position_id = position_id


def list_orders(limit: int = 200, symbol: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(TradeOrder)
        if symbol:
            q = q.where(TradeOrder.symbol == symbol)
        if status:
            q = q.where(TradeOrder.status == status)
        return [order_dict(o) for o in s.scalars(q.order_by(TradeOrder.id.desc()).limit(limit)).all()]


def recover_inflight() -> int:
    """After a restart, orders stuck in pending/submitted never got a broker answer. With the simulated broker no
    fill can have happened outside this process, so they are rejected explicitly (never silently left open)."""
    n = 0
    with session_scope() as s:
        for o in s.scalars(select(TradeOrder).where(TradeOrder.status.in_(["pending", "submitted"]))):
            o.status = "rejected"
            o.reject_reason = "interrupted by a restart before the broker confirmed; no fill recorded"
            n += 1
    return n
