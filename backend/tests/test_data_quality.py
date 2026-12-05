from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.providers.base import Bar, Quality, Quote, book_stats_from_levels, validate_bars
from app.providers.macro import parse_fred_csv
from app.services import market
from tests.conftest import make_bars

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def test_validate_bars_drops_invalid_and_duplicates_and_counts_gaps() -> None:
    bars = [
        Bar(T0, 10, 11, 9, 10.5, 1),
        Bar(T0, 10, 11, 9, 10.5, 1),  # duplicate timestamp
        Bar(T0 + timedelta(minutes=5), 10, 9, 9.5, 10, 1),  # high < open: invalid
        Bar(T0 + timedelta(minutes=10), -1, 11, 9, 10, 1),  # negative price: invalid
        Bar(T0 + timedelta(minutes=15), 10, 10.2, 9.9, 10.1, -5),  # negative volume: invalid
        Bar(T0 + timedelta(minutes=20), 10, 10.2, 9.9, 10.1, 2),
    ]
    good, stats = validate_bars(list(reversed(bars)), "5m")
    assert [b.ts for b in good] == [T0, T0 + timedelta(minutes=20)]  # sorted ascending
    assert stats == {"invalid": 3, "duplicates": 1, "missing_bars": 3, "kept": 2}


def test_validate_bars_never_fills_gaps() -> None:
    bars = make_bars(10)
    del bars[4:6]
    good, stats = validate_bars(bars, "5m")
    assert len(good) == 8 and stats["missing_bars"] == 2


def test_book_stats_spread_depth_and_imbalance() -> None:
    b = book_stats_from_levels("BTC", "test", T0, bids=[(99.0, 1.0), (98.0, 100.0)], asks=[(101.0, 3.0), (200.0, 5.0)])
    assert b.mid == 100.0
    assert b.spread_bps == pytest.approx(200.0)
    # Only levels within +/-50 bps of mid count (99 and 101 are 100 bps away -> excluded with default band)
    assert b.bid_depth_usd == 0 and b.ask_depth_usd == 0 and b.imbalance == 0
    wide = book_stats_from_levels("BTC", "test", T0, bids=[(99.0, 1.0)], asks=[(101.0, 3.0)], band_bps=150)
    assert wide.imbalance == pytest.approx((99 - 303) / (99 + 303))


def test_book_stats_rejects_crossed_and_empty_books() -> None:
    with pytest.raises(ValueError, match="crossed"):
        book_stats_from_levels("BTC", "t", T0, bids=[(101.0, 1.0)], asks=[(100.0, 1.0)])
    with pytest.raises(ValueError, match="empty"):
        book_stats_from_levels("BTC", "t", T0, bids=[], asks=[(100.0, 1.0)])


def test_quote_spread_bps() -> None:
    q = Quote("BTC", 100.0, "t", Quality.LIVE, T0, bid=99.95, ask=100.05)
    assert q.as_dict()["spread_bps"] == pytest.approx(10.0)
    assert Quote("BTC", 100.0, "t", Quality.LIVE, T0).as_dict()["spread_bps"] is None


def test_parse_fred_csv_skips_missing_observations() -> None:
    text = "observation_date,DGS10\n2026-01-02,4.10\n2026-01-03,.\n2026-01-04,\nbad,1\n2026-01-05,4.20\n"
    obs = parse_fred_csv(text)
    assert [v for _, v in obs] == [4.10, 4.20]
    assert obs[0][0].tzinfo is not None


def test_completed_excludes_in_progress_bar(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: the still-forming bar must never be persisted as if final."""
    now = datetime(2026, 1, 1, 12, 7, tzinfo=UTC)
    monkeypatch.setattr(market, "utcnow", lambda: now)
    bars = make_bars(3, start=datetime(2026, 1, 1, 11, 55, tzinfo=UTC))  # 11:55, 12:00, 12:05
    assert [b.ts.minute for b in market.completed(bars, "5m")] == [55, 0]


def test_upsert_is_idempotent_and_load_roundtrips() -> None:
    bars = make_bars(50)
    assert market.upsert_candles("BTC", "5m", bars, "test") == 50
    assert market.upsert_candles("BTC", "5m", bars, "test") == 0  # duplicates ignored, not double-counted
    df = market.load_candles("BTC", "5m")
    assert len(df) == 50 and df.index.is_monotonic_increasing
    assert str(df.index.tz) == "UTC"
    assert df["close"].iloc[-1] == pytest.approx(bars[-1].close)


class _FakeProvider:
    def __init__(self, name: str, price: float | None) -> None:
        self.name, self.price, self.calls = name, price, 0

    async def quote(self, asset: str) -> Quote:
        self.calls += 1
        if self.price is None:
            raise RuntimeError(f"{self.name} down")
        return Quote(asset, self.price, self.name, Quality.LIVE, datetime.now(UTC))


async def test_crypto_quote_falls_back_then_labels_cache_and_never_invents(monkeypatch: pytest.MonkeyPatch) -> None:
    market._quote_cache.clear()
    primary, backup = _FakeProvider("primary", None), _FakeProvider("backup", 123.0)
    monkeypatch.setattr(market, "PROVIDERS", [primary, backup])
    q = await market.crypto_quote("TST", max_age=0)
    assert q["source"] == "backup" and q["quality"] == "live" and q["provider_errors"]

    backup.price = None  # both providers now fail -> last good value, explicitly labeled
    q2 = await market.crypto_quote("TST", max_age=0)
    assert q2["quality"] == "cached" and q2["freshness"]["status"] == "stale" and q2["price"] == 123.0

    market._quote_cache.clear()  # nothing cached -> error, never a fabricated price
    with pytest.raises(market.NoDataError):
        await market.crypto_quote("TST", max_age=0)
