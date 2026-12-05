"""Live provider contract checks. They hit real public endpoints, so they are excluded from the default run:
    pytest -m network
Run them before a release to detect upstream API changes."""

from __future__ import annotations

import pytest

from app.providers.crypto import CoinbaseProvider, KrakenProvider
from app.providers.macro import fred_series
from app.providers.stocks import stock_quote

pytestmark = pytest.mark.network


@pytest.mark.parametrize("provider", [CoinbaseProvider(), KrakenProvider()])
async def test_crypto_quote_contract(provider) -> None:  # type: ignore[no-untyped-def]
    q = await provider.quote("BTC")
    assert q.price > 0 and q.quality.value == "live" and q.as_of.tzinfo is not None
    bars = await provider.candles("BTC", "5m", limit=20)
    assert len(bars) >= 10 and all(b.high >= b.low > 0 for b in bars)


async def test_equity_quote_is_never_labeled_live() -> None:
    q = await stock_quote("AAPL")
    assert q.price > 0 and q.quality.value != "live"


async def test_fred_series() -> None:
    obs = await fred_series("DGS10")
    assert len(obs) > 100 and 0 < obs[-1][1] < 20
