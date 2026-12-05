from __future__ import annotations

from datetime import UTC, timedelta

import pytest

from app.providers.base import Quality, Quote
from app.reliability import utcnow
from app.services import market


def _closed_quote() -> Quote:
    # Friday's close, read on Saturday: old, but not stale - the market is closed.
    return Quote(symbol="NVDA", price=100.0, source="test", quality=Quality.DELAYED,
                 as_of=utcnow() - timedelta(hours=17), extra={"market_session": "closed"})


async def test_closed_market_quote_is_not_stale_on_fetch_or_cache_hit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def fake_quote(symbol: str) -> Quote:
        nonlocal calls
        calls += 1
        return _closed_quote()

    monkeypatch.setattr(market, "stock_quote", fake_quote)
    market._quote_cache.pop("EQ:NVDA", None)
    first = await market.equity_quote("NVDA")
    second = await market.equity_quote("NVDA")  # served from the in-memory cache
    assert calls == 1
    assert first["freshness"]["status"] == "market_closed"
    assert second["freshness"]["status"] == "market_closed"


def test_daily_equity_bar_is_final_after_the_session_not_24h_later(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import datetime

    from app.providers.base import Bar

    session_open = datetime(2026, 12, 4, 14, 30, tzinfo=UTC)  # Friday 09:30 New York
    bar = Bar(session_open, 1, 2, 0.5, 1.5, 100)
    monkeypatch.setattr(market, "utcnow", lambda: session_open + timedelta(hours=3))  # mid-session
    assert market.completed([bar], "1d", market.EQUITY_DAY_SESSION_SECONDS) == []
    monkeypatch.setattr(market, "utcnow", lambda: session_open + timedelta(hours=8))  # Friday evening
    assert market.completed([bar], "1d", market.EQUITY_DAY_SESSION_SECONDS) == [bar]
    assert market.completed([bar], "1d") == []  # the generic 24h rule would have waited until Saturday


async def test_open_market_old_quote_is_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_quote(symbol: str) -> Quote:
        q = _closed_quote()
        q.extra = {"market_session": "regular"}
        return q

    monkeypatch.setattr(market, "stock_quote", fake_quote)
    market._quote_cache.pop("EQ:NVDA", None)
    assert (await market.equity_quote("NVDA"))["freshness"]["status"] == "stale"
