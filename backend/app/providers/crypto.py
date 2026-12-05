"""Public crypto market data providers (no API keys required): Coinbase Exchange (primary), Kraken (fallback),
OKX public swap data (perpetual indicators)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from dateutil import parser as dtparse

from app.providers.base import (
    INTERVAL_SECONDS,
    Bar,
    BookStats,
    CryptoProvider,
    Quality,
    Quote,
    book_stats_from_levels,
)
from app.providers.http import fetch
from app.reliability import utcnow

CB = "https://api.exchange.coinbase.com"
KR = "https://api.kraken.com/0/public"
OKX = "https://www.okx.com/api/v5"


class CoinbaseProvider(CryptoProvider):
    name = "coinbase"
    GRAN = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "6h": 21600, "1d": 86400}

    async def quote(self, asset: str) -> Quote:
        pid = f"{asset}-USD"
        t = await fetch(self.name, f"{CB}/products/{pid}/ticker")
        st = await fetch(self.name, f"{CB}/products/{pid}/stats", cache_ttl=10)
        price = float(t["price"])
        # Coinbase /stats "open" is the price 24h ago (rolling window).
        op = float(st["open"]) if st.get("open") else None
        return Quote(
            symbol=asset, price=price, source=self.name, quality=Quality.LIVE,
            as_of=dtparse.isoparse(t["time"]).astimezone(UTC),
            bid=float(t["bid"]), ask=float(t["ask"]),
            change_24h_pct=(price / op - 1) * 100 if op else None,
            volume_24h=float(st["volume"]) * price if st.get("volume") else None,
            high_24h=float(st["high"]) if st.get("high") else None,
            low_24h=float(st["low"]) if st.get("low") else None,
        )

    async def candles(self, asset: str, interval: str, limit: int = 300, end: datetime | None = None) -> list[Bar]:
        if interval not in self.GRAN:
            raise ValueError(f"coinbase does not support interval {interval}")
        g = self.GRAN[interval]
        end = end or utcnow()
        out: list[Bar] = []
        remaining = limit
        while remaining > 0:
            n = min(300, remaining)
            start = end - timedelta(seconds=g * n)
            rows = await fetch(
                self.name, f"{CB}/products/{asset}-USD/candles",
                params={"granularity": g, "start": start.isoformat(), "end": end.isoformat()},
            )
            if not rows:
                break
            for r in rows:  # [time, low, high, open, close, volume]
                out.append(Bar(datetime.fromtimestamp(r[0], UTC), r[3], r[2], r[1], r[4], r[5]))
            remaining -= n
            end = start
        return out

    async def book(self, asset: str) -> BookStats:
        d = await fetch(self.name, f"{CB}/products/{asset}-USD/book", params={"level": 2})
        bids = [(float(p), float(q)) for p, q, *_ in d["bids"][:500]]
        asks = [(float(p), float(q)) for p, q, *_ in d["asks"][:500]]
        ts = dtparse.isoparse(d["time"]).astimezone(UTC) if d.get("time") else utcnow()
        return book_stats_from_levels(asset, self.name, ts, bids, asks)


class KrakenProvider(CryptoProvider):
    name = "kraken"
    MIN = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440, "1w": 10080}

    @staticmethod
    def pair(asset: str) -> str:
        return {"BTC": "XBTUSD", "DOGE": "XDGUSD"}.get(asset, f"{asset}USD")

    @staticmethod
    def _first(result: dict[str, Any]) -> Any:
        for k, v in result.items():
            if k != "last":
                return v
        raise ValueError("kraken: empty result")

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        d = await fetch(self.name, f"{KR}/{path}", params=params)
        if d.get("error"):
            raise ValueError(f"kraken error: {d['error']}")
        return dict(d["result"])

    async def quote(self, asset: str) -> Quote:
        t = self._first(await self._get("Ticker", {"pair": self.pair(asset)}))
        price = float(t["c"][0])
        # 24h change from hourly bars (Kraken ticker 'o' is today's UTC open, not 24h ago).
        bars = await self.candles(asset, "1h", limit=26)
        ref = None
        cutoff = utcnow() - timedelta(hours=24)
        for b in bars:
            if b.ts <= cutoff:
                ref = b.close
        return Quote(
            symbol=asset, price=price, source=self.name, quality=Quality.LIVE, as_of=utcnow(),
            bid=float(t["b"][0]), ask=float(t["a"][0]),
            change_24h_pct=(price / ref - 1) * 100 if ref else None,
            volume_24h=float(t["v"][1]) * float(t["p"][1]),
            high_24h=float(t["h"][1]), low_24h=float(t["l"][1]),
        )

    async def candles(self, asset: str, interval: str, limit: int = 300, end: datetime | None = None) -> list[Bar]:
        if interval not in self.MIN:
            raise ValueError(f"kraken does not support interval {interval}")
        if end is not None and end < utcnow() - timedelta(seconds=INTERVAL_SECONDS[interval] * 700):
            raise ValueError("kraken OHLC only serves the most recent 720 bars")
        rows = self._first(await self._get("OHLC", {"pair": self.pair(asset), "interval": self.MIN[interval]}))
        bars = [
            Bar(datetime.fromtimestamp(r[0], UTC), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[6]))
            for r in rows
        ]
        if end is not None:
            bars = [b for b in bars if b.ts < end]
        return bars[-limit:]

    async def book(self, asset: str) -> BookStats:
        d = self._first(await self._get("Depth", {"pair": self.pair(asset), "count": 200}))
        bids = [(float(p), float(q)) for p, q, *_ in d["bids"]]
        asks = [(float(p), float(q)) for p, q, *_ in d["asks"]]
        return book_stats_from_levels(asset, self.name, utcnow(), bids, asks)


async def okx_perp_indicators(asset: str, spot_price: float | None) -> dict[str, Any]:
    """BTC/ETH/SOL perpetual swap indicators from OKX public endpoints (read-only market data)."""
    inst = f"{asset}-USDT-SWAP"
    fr = (await fetch("okx", f"{OKX}/public/funding-rate", params={"instId": inst}))["data"][0]
    oi = (await fetch("okx", f"{OKX}/public/open-interest", params={"instType": "SWAP", "instId": inst}))["data"][0]
    tk = (await fetch("okx", f"{OKX}/market/ticker", params={"instId": inst}))["data"][0]
    last = float(tk["last"])
    return {
        "instrument": inst,
        "source": "okx",
        "quality": Quality.LIVE.value,
        "as_of": datetime.fromtimestamp(int(tk["ts"]) / 1000, UTC).isoformat(),
        "funding_rate": float(fr["fundingRate"]),
        "next_funding_time": datetime.fromtimestamp(int(fr["fundingTime"]) / 1000, UTC).isoformat(),
        "open_interest_contracts": float(oi["oi"]),
        "open_interest_ccy": float(oi.get("oiCcy") or 0) or None,
        "perp_last": last,
        "basis_vs_spot_bps": (last / spot_price - 1) * 1e4 if spot_price else None,
        "basis_note": "Perp quoted in USDT vs spot in USD; includes USDT/USD deviation.",
    }


PROVIDERS: list[CryptoProvider] = [CoinbaseProvider(), KrakenProvider()]
