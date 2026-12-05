from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.providers.base import Bar
from app.services import market, paper


@pytest.fixture
def price(monkeypatch: pytest.MonkeyPatch) -> dict[str, float | str]:
    state: dict[str, float | str] = {"px": 100.0, "quality": "live"}

    async def fake_price(symbol: str, asset_class: str, for_fill: bool = False) -> tuple[float, str, str]:
        if state["quality"] not in ("live", "delayed"):
            raise paper.PaperError(f"refusing to simulate a fill on {state['quality']} data")
        return float(state["px"]), "test", str(state["quality"])

    monkeypatch.setattr(paper, "_price", fake_price)
    return state


async def test_spot_round_trip_with_fees_and_slippage(price: dict) -> None:
    paper.reset(10_000)
    paper.configure(fee_bps=10, slippage_bps=5)
    pos = await paper.open_spot("BTC", "crypto", "long", 1_000)
    assert pos["simulated"] is True
    assert pos["entry_price"] == pytest.approx(100 * 1.0005)
    assert paper.get_or_create_account()["cash"] == pytest.approx(10_000 - 1_000 - 1.0)
    price["px"] = 110.0
    closed = await paper.close_spot(pos["id"])
    exit_px = 110 * (1 - 0.0005)
    qty = 1_000 / (100 * 1.0005)
    gross = qty * exit_px - 1_000
    exit_fee = qty * exit_px * 0.001
    assert closed["realized_pnl"] == pytest.approx(gross - exit_fee - 1.0)
    pf = await paper.portfolio()
    assert pf["label"].startswith("SIMULATED")
    assert pf["equity"] == pytest.approx(10_000 + closed["realized_pnl"])
    with pytest.raises(paper.PaperError):
        await paper.close_spot(pos["id"])  # cannot close twice


async def test_short_profits_when_price_falls(price: dict) -> None:
    paper.reset(10_000)
    paper.configure(0, 0)
    pos = await paper.open_spot("ETH", "crypto", "short", 1_000)
    price["px"] = 90.0
    assert (await paper.close_spot(pos["id"]))["realized_pnl"] == pytest.approx(100.0)


async def test_refuses_fills_on_non_live_data_and_overspending(price: dict) -> None:
    paper.reset(1_000)
    price["quality"] = "cached"
    with pytest.raises(paper.PaperError, match="refusing"):
        await paper.open_spot("BTC", "crypto", "long", 100)
    price["quality"] = "live"
    with pytest.raises(paper.PaperError, match="insufficient"):
        await paper.open_spot("BTC", "crypto", "long", 5_000)


def _equity_quote(session: str, status: str) -> dict:
    return {"price": 100.0, "source": "test", "quality": "delayed", "extra": {"market_session": session},
            "freshness": {"status": status}}


async def test_equity_fills_are_refused_while_the_market_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    paper.reset(10_000)
    quote = _equity_quote("closed", "market_closed")

    async def fake_equity_quote(symbol: str) -> dict:
        return quote

    monkeypatch.setattr(market, "equity_quote", fake_equity_quote)
    with pytest.raises(paper.PaperError, match="market is closed"):
        await paper.open_spot("NVDA", "equity", "long", 1_000)
    assert paper.get_or_create_account()["cash"] == 10_000
    # Marking an open position at the last close is still allowed (it is not a fill).
    assert (await paper._price("NVDA", "equity"))[0] == 100.0
    quote.update(_equity_quote("regular", "fresh"))
    pos = await paper.open_spot("NVDA", "equity", "long", 1_000)
    quote.update(_equity_quote("regular", "stale"))
    with pytest.raises(paper.PaperError, match="stale"):
        await paper.close_spot(pos["id"])


async def test_binary_validation() -> None:
    paper.reset(1_000)
    base = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(hours=1)
    aligned = base - timedelta(minutes=base.minute % 5)
    with pytest.raises(paper.PaperError, match="5-minute"):
        await paper.open_binary("BTC", 100, aligned + timedelta(minutes=2), "yes", 0.5, 10)
    with pytest.raises(paper.PaperError, match="future"):
        await paper.open_binary("BTC", 100, aligned - timedelta(hours=3), "yes", 0.5, 10)
    with pytest.raises(paper.PaperError, match="7 days"):
        await paper.open_binary("BTC", 100, aligned + timedelta(days=8), "yes", 0.5, 10)
    # Regression: a timezone-less settlement time is treated as UTC instead of crashing.
    pos = await paper.open_binary("BTC", 100, aligned.replace(tzinfo=None), "yes", 0.4, 10)
    assert pos["settle_at"].endswith("+00:00")


async def test_binary_settles_only_against_stored_real_bar(monkeypatch: pytest.MonkeyPatch) -> None:
    paper.reset(1_000)
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    settle = now - timedelta(minutes=now.minute % 5) + timedelta(minutes=10)
    yes = await paper.open_binary("BTC", 100.0, settle, "yes", 0.40, 10)
    no = await paper.open_binary("BTC", 100.0, settle, "no", 0.55, 10)
    cash_after_open = paper.get_or_create_account()["cash"]
    later = settle + timedelta(minutes=2)
    monkeypatch.setattr(paper, "utcnow", lambda: later)
    assert paper.settle_binaries() == 0  # no bar stored yet -> stays open, nothing guessed
    market.upsert_candles("BTC", "5m", [Bar(settle - timedelta(minutes=5), 100, 102, 99, 101.0, 1)], "test")
    assert paper.settle_binaries() == 2
    pf_cash = paper.get_or_create_account()["cash"]
    assert pf_cash == pytest.approx(cash_after_open + 10.0)  # YES wins $1 x 10, NO pays nothing
    from app.db import session_scope
    from app.models import PaperPosition

    with session_scope() as s:
        y, n = s.get(PaperPosition, yes["id"]), s.get(PaperPosition, no["id"])
        assert y.status == n.status == "settled"
        assert y.realized_pnl == pytest.approx(10 - 10 * 0.40 - y.entry_fee)
        assert n.realized_pnl == pytest.approx(-(10 * 0.55) - n.entry_fee)


async def test_missing_settlement_bar_voids_at_cost_after_a_day(monkeypatch: pytest.MonkeyPatch) -> None:
    paper.reset(1_000)
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    settle = now - timedelta(minutes=now.minute % 5) + timedelta(minutes=10)
    await paper.open_binary("BTC", 100.0, settle, "yes", 0.40, 10)
    monkeypatch.setattr(paper, "utcnow", lambda: settle + timedelta(days=2))
    paper.settle_binaries()
    assert paper.get_or_create_account()["cash"] == pytest.approx(1_000)


def test_config_and_reset_validation() -> None:
    with pytest.raises(paper.PaperError):
        paper.configure(fee_bps=-1, slippage_bps=0)
    with pytest.raises(paper.PaperError):
        paper.reset(10)
    assert paper.reset(5_000)["cash"] == 5_000
