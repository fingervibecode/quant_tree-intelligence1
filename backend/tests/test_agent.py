"""Trading agent, risk/sizing and broker order lifecycle - with a fully faked market (no network)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import AgentDecision, AgentPosition, AgentRun, EquitySnapshot, Notification, TradeOrder
from app.reliability import utcnow
from app.services import agent, broker, market, market_hours


def trend_df(n: int = 300, drift: float = 0.0015, start: float = 100.0, seed: int = 3, noise: float = 0.01) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(end=pd.Timestamp(utcnow()).normalize() - pd.Timedelta(days=1), periods=n, freq="D", tz="UTC")
    close = start * np.exp(np.cumsum(drift + rng.normal(0, noise, n)))
    opn = np.r_[close[0], close[:-1]]
    vol = np.full(n, 1e6)
    vol[-1] = 1.6e6
    return pd.DataFrame({"open": opn, "high": np.maximum(opn, close) * 1.006, "low": np.minimum(opn, close) * 0.994,
                         "close": close, "volume": vol}, index=idx)


class FakeMarket:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, state: str = "regular") -> None:
        self.state = state
        self.frames: dict[str, pd.DataFrame] = {}
        self.prices: dict[str, float] = {}
        self.freshness = "fresh"
        self.quote_calls = 0
        mp = monkeypatch
        mp.setattr(market_hours, "status", self.status)
        mp.setattr(market, "equity_quote", self.quote)
        mp.setattr(market, "load_candles", self.load)
        mp.setattr(market, "sync_equity_candles", self.sync)

    def status(self, code: str = "XNYS", at: Any = None) -> dict[str, Any]:  # noqa: ARG002
        return {"state": self.state, "is_open": self.state == "regular", "reason": None if self.state == "regular" else "test"}

    def add(self, sym: str, df: pd.DataFrame) -> None:
        self.frames[sym] = df
        self.prices[sym] = float(df["close"].iloc[-1])

    async def quote(self, sym: str, max_age: float = 20.0) -> dict[str, Any]:  # noqa: ARG002
        self.quote_calls += 1
        if sym == "^VIX":
            return {"symbol": sym, "price": 16.0, "quality": "delayed", "source": "test", "freshness": {"status": "fresh"}}
        if sym not in self.prices:
            raise market.NoDataError(f"no quote {sym}")
        return {"symbol": sym, "price": self.prices[sym], "quality": "delayed", "source": "test",
                "freshness": {"status": self.freshness}, "extra": {"name": f"{sym} Inc"}}

    def load(self, sym: str, interval: str, since: Any = None, limit: int | None = None) -> pd.DataFrame:  # noqa: ARG002
        df = self.frames.get(sym, pd.DataFrame())
        return df.tail(limit) if (limit and not df.empty) else df

    async def sync(self, sym: str, interval: str = "1d") -> dict[str, Any]:  # noqa: ARG002
        return {"added": 0}


@pytest.fixture
def fm(monkeypatch: pytest.MonkeyPatch) -> FakeMarket:
    f = FakeMarket(monkeypatch)
    f.add("SPY", trend_df(seed=1))
    for i, sym in enumerate(["AAA", "BBB", "CCC"]):
        f.add(sym, trend_df(seed=10 + i))
    f.add("DDD", trend_df(drift=-0.002, seed=20))  # downtrend
    monkeypatch.setattr(agent, "candidate_symbols", lambda: ["AAA", "BBB", "CCC", "DDD"])
    # Order-mechanics tests use the v1 entry rules (still supported): the synthetic random-walk data is not meant to
    # satisfy the v2 quality gates. v2 gating is tested separately below.
    monkeypatch.setattr(get_settings(), "agent_engine_version", "v1")
    return f


def _orders() -> list[TradeOrder]:
    with session_scope() as s:
        return list(s.scalars(select(TradeOrder)).all())


# ------------------------------------------------------------------ sizing
def test_size_position_caps() -> None:
    sz = agent.size_position(equity=100_000, cash=100_000, invested=0, price=100, atr=2, score=0.9, vix_mult=1.0)
    assert sz["binding_limit"] == "max_position" and sz["notional"] <= 10_000 and sz["quantity"] == 100
    small_cash = agent.size_position(equity=100_000, cash=25_000, invested=75_000, price=100, atr=2, score=0.9, vix_mult=1.0)
    assert small_cash["notional"] <= 5_000  # only cash above the 20% reserve is usable
    assert small_cash["binding_limit"] in ("cash_after_reserve", "total_exposure")
    none = agent.size_position(equity=100_000, cash=100_000, invested=0, price=100, atr=2, score=0.9, vix_mult=0.0)
    assert none["quantity"] == 0
    risk = agent.size_position(equity=100_000, cash=100_000, invested=0, price=100, atr=20, score=0.62, vix_mult=1.0)
    assert risk["binding_limit"] == "risk" and risk["risk_at_stop"] <= 100_000 * get_settings().agent_risk_per_trade_pct + 1e-6


# ------------------------------------------------------------------ cycles
async def test_closed_market_is_analysis_only(fm: FakeMarket) -> None:
    fm.state = "closed"
    res = await agent.run_cycle()
    assert res["actions"] == 0 and not _orders()
    with session_scope() as s:
        run = s.get(AgentRun, res["run_id"])
        assert run is not None and run.analysis_only
        decisions = s.scalars(select(AgentDecision)).all()
        assert decisions and all(d.action in ("SKIP", "HOLD") for d in decisions)
        assert any("market_closed" in d.blockers for d in decisions)


async def test_regular_session_buys_only_on_fill_and_respects_limits(fm: FakeMarket) -> None:
    res = await agent.run_cycle()
    cfg = get_settings()
    orders = _orders()
    filled = [o for o in orders if o.status == "filled"]
    assert res["actions"] == len(filled) >= 1
    assert len(filled) <= agent.MAX_NEW_PER_CYCLE
    assert all(o.symbol != "DDD" for o in filled)  # downtrend is never bought
    pf = await agent.portfolio_state(mark=False)
    assert pf["open_count"] == len(filled)
    assert pf["cash"] >= cfg.agent_cash_reserve_pct * pf["equity"] - 1e-6
    assert pf["exposure_pct"] <= cfg.agent_max_exposure_pct + 1e-9
    for p in pf["positions"]:
        assert p["market_value"] <= cfg.agent_max_position_pct * pf["equity"] * 1.01
        assert p["stop_loss"] < p["entry_price"] < p["take_profit"]
        assert p["risk_reward"] == pytest.approx(agent.TARGET_R)
    with session_scope() as s:
        buys = s.scalars(select(AgentDecision).where(AgentDecision.action == "BUY")).all()
        assert buys and all(b.outcome == "order_filled" and b.order_id and b.summary for b in buys)
        assert s.scalars(select(Notification).where(Notification.kind == "trade")).first() is not None


async def test_stop_loss_exit_realizes_pnl(fm: FakeMarket) -> None:
    await agent.run_cycle()
    pf = await agent.portfolio_state(mark=False)
    p = pf["positions"][0]
    fm.prices[p["symbol"]] = p["stop_loss"] * 0.99
    await agent.run_cycle()
    with session_scope() as s:
        ap = s.get(AgentPosition, p["id"])
        assert ap is not None and ap.status == "closed" and "Stop-loss" in (ap.exit_reason or "")
        assert ap.realized_pnl is not None and ap.realized_pnl < 0
        expected = (ap.exit_price - ap.entry_price) * ap.quantity - ap.entry_fee - (ap.exit_fee or 0)  # type: ignore[operator]
        assert ap.realized_pnl == pytest.approx(expected)
    pf2 = await agent.portfolio_state(mark=False)
    # Ledger invariant: start + realized + unrealized (net of entry fees) == cash + market value of open positions.
    assert pf2["starting_balance"] + pf2["realized_pnl"] + pf2["unrealized_pnl"] == pytest.approx(pf2["equity"])
    assert pf2["cash"] >= 0


async def test_exit_signal_outside_hours_only_monitors(fm: FakeMarket) -> None:
    await agent.run_cycle()
    pf = await agent.portfolio_state(mark=False)
    p = pf["positions"][0]
    n_orders = len(_orders())
    fm.state = "post"
    fm.prices[p["symbol"]] = p["stop_loss"] * 0.95
    await agent.run_cycle()
    assert len(_orders()) == n_orders  # no new order while the market is not in its regular session
    with session_scope() as s:
        d = s.scalars(select(AgentDecision).where(AgentDecision.symbol == p["symbol"]).order_by(AgentDecision.id.desc())).first()
        assert d is not None and d.action == "HOLD" and "market_closed_exit_pending" in d.blockers


async def test_rejected_order_creates_no_position(fm: FakeMarket) -> None:
    fm.freshness = "stale"
    await agent.run_cycle()
    orders = _orders()
    assert orders and all(o.status == "rejected" and o.reject_reason for o in orders)
    with session_scope() as s:
        assert not s.scalars(select(AgentPosition)).all()
        assert all(d.outcome == "order_rejected" for d in s.scalars(select(AgentDecision).where(AgentDecision.action == "BUY")))


async def test_paused_agent_does_not_trade(fm: FakeMarket) -> None:
    agent.set_flag("agent.paused", True)
    await agent.run_cycle()
    assert not _orders()
    agent.set_flag("agent.paused", False)


async def test_daily_loss_limit_blocks_new_entries(fm: FakeMarket) -> None:
    with session_scope() as s:
        a = agent._account(s)
        s.add(EquitySnapshot(account_id=a.id, equity=a.cash * 1.5, cash=a.cash * 1.5, ts=utcnow() - timedelta(hours=25)))
    await agent.run_cycle()
    assert not _orders()
    with session_scope() as s:
        assert any("daily_loss_limit" in d.blockers for d in s.scalars(select(AgentDecision)))


async def test_repeated_hold_decisions_are_not_duplicated(fm: FakeMarket) -> None:
    fm.state = "closed"
    await agent.run_cycle()
    with session_scope() as s:
        n1 = len(s.scalars(select(AgentDecision)).all())
    await agent.run_cycle()
    with session_scope() as s:
        assert len(s.scalars(select(AgentDecision)).all()) == n1


def test_reset_refuses_with_open_positions(fm: FakeMarket) -> None:  # noqa: ARG001
    with session_scope() as s:
        s.add(AgentPosition(symbol="X", quantity=1, entry_price=1, stop_loss=0.5, take_profit=2, initial_stop=0.5,
                            atr_at_entry=0.1, highest_price=1, confidence=0.5))
    with pytest.raises(ValueError):
        agent.reset_account(50_000)


# ------------------------------------------------------------------ broker
async def test_submit_is_idempotent(fm: FakeMarket) -> None:
    req = broker.OrderRequest(client_order_id="dup-1", symbol="AAA", side="buy", quantity=3, intent="open")
    a = await broker.submit(req)
    b = await broker.submit(req)
    assert a["status"] == "filled" and b["duplicate"] and b["id"] == a["id"]
    assert len(_orders()) == 1


async def test_paper_fill_applies_slippage_and_fees(fm: FakeMarket) -> None:
    o = await broker.submit(broker.OrderRequest(client_order_id="f1", symbol="AAA", side="buy", quantity=10, intent="open"))
    px = fm.prices["AAA"]
    cfg = get_settings()
    assert o["fill_price"] == pytest.approx(px * (1 + cfg.agent_slippage_bps / 1e4))
    assert o["fee"] == pytest.approx(10 * o["fill_price"] * cfg.agent_fee_bps / 1e4)
    assert o["simulated"] and o["broker_ref"].startswith("SIM-")


async def test_paper_broker_refuses_outside_regular_session(fm: FakeMarket) -> None:
    fm.state = "pre"
    o = await broker.submit(broker.OrderRequest(client_order_id="c1", symbol="AAA", side="buy", quantity=1, intent="open"))
    assert o["status"] == "rejected" and "regular session" in o["reject_reason"]


async def test_live_broker_is_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "trading_mode", "live")
    b = broker.get_broker()
    assert isinstance(b, broker.LiveBrokerDisabled)
    o = await broker.submit(broker.OrderRequest(client_order_id="l1", symbol="AAA", side="buy", quantity=1, intent="open"))
    assert o["status"] == "rejected" and "disabled" in o["reject_reason"] and o["mode"] == "live"


async def test_broker_exception_is_recorded_as_rejection(fm: FakeMarket, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ARG001
    class Boom:
        name, mode = "boom", "paper"

        async def execute(self, req: broker.OrderRequest) -> broker.Execution:
            raise RuntimeError("connection reset")

    o = await broker.submit(broker.OrderRequest(client_order_id="b1", symbol="AAA", side="buy", quantity=1,
                                                intent="open"), Boom())
    assert o["status"] == "rejected" and "connection reset" in o["reject_reason"]


def test_recover_inflight_rejects_unconfirmed_orders() -> None:
    with session_scope() as s:
        s.add(TradeOrder(client_order_id="x", symbol="AAA", side="buy", intent="open", quantity=1, status="submitted"))
    assert broker.recover_inflight() == 1
    o = _orders()[0]
    assert o.status == "rejected" and "restart" in (o.reject_reason or "")


def test_invalid_order_rejected_before_recording() -> None:
    with pytest.raises(ValueError):
        import asyncio

        asyncio.run(broker.submit(broker.OrderRequest(client_order_id="z", symbol="A", side="hold", quantity=1, intent="open")))


# ------------------------------------------------------------------ decision engine v2 gating
async def test_v2_gates_block_entries_and_record_why(fm: FakeMarket, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "agent_engine_version", "v2")
    monkeypatch.setattr(agent, "_earnings_blackout", lambda sym: _no_blackout())
    res = await agent.run_cycle()
    with session_scope() as s:
        decisions = s.scalars(select(AgentDecision)).all()
        buys = [d for d in decisions if d.action == "BUY"]
        for d in buys:  # anything bought must have passed every gate
            assert (d.factors or {}).get("gates", {}).get("passed") is True
        gated = [d for d in decisions if any(b.startswith("gate:") for b in (d.blockers or []))]
    assert res["actions"] == len(buys)
    assert buys or gated  # either all gates passed, or the reasons for waiting are recorded


async def test_v2_without_market_data_waits(fm: FakeMarket, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "agent_engine_version", "v2")
    monkeypatch.setattr(agent, "_earnings_blackout", lambda sym: _no_blackout())
    del fm.frames["SPY"]
    res = await agent.run_cycle()
    assert res["actions"] == 0 and not [o for o in _orders() if o.status == "filled"]
    with session_scope() as s:
        decisions = s.scalars(select(AgentDecision)).all()
        assert any("gate:market_data" in (d.blockers or []) for d in decisions)


async def _no_blackout() -> None:
    return None
