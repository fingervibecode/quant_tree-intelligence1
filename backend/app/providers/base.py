"""Provider abstraction & shared data types. Every value carries its source and a data-quality label."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from app.reliability import utcnow


class Quality(StrEnum):
    LIVE = "live"  # real-time feed from the provider
    DELAYED = "delayed"  # provider-delayed quotes (e.g. equities)
    HISTORICAL = "historical"  # stored historical bars
    CACHED = "cached"  # last good value, older than its freshness budget
    SIMULATED = "simulated"  # produced by our simulators, never market data
    UNAVAILABLE = "unavailable"


@dataclass
class Bar:
    ts: datetime  # bar open time, UTC
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class Quote:
    symbol: str
    price: float
    source: str
    quality: Quality
    as_of: datetime  # provider timestamp of the price
    retrieved_at: datetime = field(default_factory=utcnow)
    bid: float | None = None
    ask: float | None = None
    change_24h_pct: float | None = None
    change_basis: str = "24h rolling"
    volume_24h: float | None = None
    high_24h: float | None = None
    low_24h: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["quality"] = self.quality.value
        d["as_of"] = self.as_of.isoformat()
        d["retrieved_at"] = self.retrieved_at.isoformat()
        d["spread_bps"] = (
            (self.ask - self.bid) / ((self.ask + self.bid) / 2) * 1e4
            if self.bid and self.ask and self.ask >= self.bid
            else None
        )
        return d


@dataclass
class BookStats:
    symbol: str
    source: str
    as_of: datetime
    mid: float
    best_bid: float
    best_ask: float
    spread_bps: float
    imbalance: float  # (bid_depth - ask_depth) / (bid_depth + ask_depth) within band, in [-1, 1]
    bid_depth_usd: float
    ask_depth_usd: float
    band_bps: float
    bids: list[tuple[float, float]]  # (price, size) top levels for visualization
    asks: list[tuple[float, float]]

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["as_of"] = self.as_of.isoformat()
        return d


class CryptoProvider(ABC):
    name: str

    @abstractmethod
    async def quote(self, asset: str) -> Quote: ...

    @abstractmethod
    async def candles(self, asset: str, interval: str, limit: int = 300, end: datetime | None = None) -> list[Bar]:
        ...

    @abstractmethod
    async def book(self, asset: str) -> BookStats: ...


INTERVAL_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}


def validate_bars(bars: list[Bar], interval: str) -> tuple[list[Bar], dict[str, int]]:
    """Drop malformed/duplicate bars, sort ascending, and count gaps. Never fills gaps with invented values."""
    seen: set[datetime] = set()
    good: list[Bar] = []
    bad = dup = 0
    for b in bars:
        vals = (b.open, b.high, b.low, b.close)
        if (
            any(v is None or v != v or v <= 0 for v in vals)
            or b.volume is None
            or b.volume < 0
            or b.high < max(b.open, b.close) * (1 - 1e-9)
            or b.low > min(b.open, b.close) * (1 + 1e-9)
        ):
            bad += 1
            continue
        if b.ts in seen:
            dup += 1
            continue
        seen.add(b.ts)
        good.append(b)
    good.sort(key=lambda x: x.ts)
    step = INTERVAL_SECONDS.get(interval)
    gaps = 0
    if step and interval not in ("1d", "1w"):
        for a, b2 in zip(good, good[1:], strict=False):
            missing = int((b2.ts - a.ts).total_seconds() // step) - 1
            if missing > 0:
                gaps += missing
    return good, {"invalid": bad, "duplicates": dup, "missing_bars": gaps, "kept": len(good)}


def book_stats_from_levels(
    symbol: str, source: str, as_of: datetime, bids: list[tuple[float, float]], asks: list[tuple[float, float]],
    band_bps: float = 50.0,
) -> BookStats:
    if not bids or not asks:
        raise ValueError("empty order book")
    bids = sorted(bids, key=lambda x: -x[0])
    asks = sorted(asks, key=lambda x: x[0])
    bb, ba = bids[0][0], asks[0][0]
    if ba < bb:
        raise ValueError("crossed order book")
    mid = (bb + ba) / 2
    lo, hi = mid * (1 - band_bps / 1e4), mid * (1 + band_bps / 1e4)
    bd = sum(p * q for p, q in bids if p >= lo)
    ad = sum(p * q for p, q in asks if p <= hi)
    imb = (bd - ad) / (bd + ad) if bd + ad > 0 else 0.0
    return BookStats(
        symbol=symbol, source=source, as_of=as_of, mid=mid, best_bid=bb, best_ask=ba,
        spread_bps=(ba - bb) / mid * 1e4, imbalance=imb, bid_depth_usd=bd, ask_depth_usd=ad,
        band_bps=band_bps, bids=bids[:40], asks=asks[:40],
    )
