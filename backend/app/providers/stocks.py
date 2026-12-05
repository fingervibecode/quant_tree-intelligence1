"""Equity / ETF / index data providers.

* Finnhub (documented REST API, free key): real-time-ish US quotes, company profile, earnings calendar.
* Yahoo Finance chart endpoint (keyless, *unofficial & undocumented*): delayed quotes and OHLCV history.
  Can be disabled with QTI_ENABLE_YAHOO=false. Always labeled delayed and attributed.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.config import get_settings
from app.providers.base import Bar, Quality, Quote
from app.providers.http import fetch
from app.reliability import utcnow

YH = "https://query1.finance.yahoo.com/v8/finance/chart"
FH = "https://finnhub.io/api/v1"
YAHOO_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; QuantTreeIntelligence research)"}

INDEX_ALIASES = {
    "SPX": "^GSPC", "S&P500": "^GSPC", "NDX": "^NDX", "NASDAQ100": "^NDX", "DJI": "^DJI", "DOW": "^DJI",
    "RUT": "^RUT", "RUSSELL2000": "^RUT", "VIX": "^VIX", "GOLD": "GC=F", "TNX": "^TNX",
}

YAHOO_RANGE_FOR = {  # interval -> (yahoo interval, max range Yahoo serves for it)
    "1m": ("1m", "7d"), "5m": ("5m", "60d"), "15m": ("15m", "60d"), "1h": ("60m", "730d"),
    "4h": ("60m", "730d"), "1d": ("1d", "10y"), "1w": ("1wk", "10y"),
}


def normalize_symbol(sym: str) -> str:
    s = sym.strip().upper()
    if not s or len(s) > 12 or not all(c.isalnum() or c in "^=.-&" for c in s):
        raise ValueError(f"invalid ticker symbol: {sym!r}")
    return INDEX_ALIASES.get(s, s)


class YahooChartProvider:
    name = "yahoo"

    async def _chart(self, symbol: str, interval: str, rng: str, prepost: bool = False) -> dict[str, Any]:
        d = await fetch(
            self.name, f"{YH}/{symbol}",
            params={"interval": interval, "range": rng, "includePrePost": str(prepost).lower()},
            headers=YAHOO_HEADERS, cache_ttl=20,
        )
        res = (d.get("chart") or {}).get("result")
        if not res:
            err = (d.get("chart") or {}).get("error")
            raise ValueError(f"yahoo: no data for {symbol}: {err}")
        return dict(res[0])

    async def quote(self, symbol: str) -> Quote:
        r = await self._chart(symbol, "5m", "1d", prepost=True)
        m = r["meta"]
        price = float(m["regularMarketPrice"])
        prev = m.get("chartPreviousClose") or m.get("previousClose")
        extra: dict[str, Any] = {
            "name": m.get("longName") or m.get("shortName"),
            "exchange": m.get("fullExchangeName"),
            "currency": m.get("currency"),
            "instrument_type": m.get("instrumentType"),
            "regular_volume": m.get("regularMarketVolume"),
            "fifty_two_week_high": m.get("fiftyTwoWeekHigh"),
            "fifty_two_week_low": m.get("fiftyTwoWeekLow"),
            "provider_note": "Yahoo chart endpoint (unofficial); quotes typically delayed",
        }
        # Pre/after-hours: last bar inside the pre/post trading period, if any.
        ts = r.get("timestamp") or []
        closes = ((r.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
        ctp = m.get("currentTradingPeriod") or {}
        for sess in ("pre", "post"):
            p = ctp.get(sess) or {}
            last = None
            for t, c in zip(ts, closes, strict=False):
                if c is not None and p.get("start", 0) <= t < p.get("end", 0):
                    last = (t, c)
            extra[f"{sess}_market_price"] = float(last[1]) if last else None
            extra[f"{sess}_market_time"] = datetime.fromtimestamp(last[0], UTC).isoformat() if last else None
        reg = ctp.get("regular") or {}
        now_ts = utcnow().timestamp()
        extra["market_session"] = (
            "regular" if reg.get("start", 0) <= now_ts < reg.get("end", 0)
            else "pre" if (ctp.get("pre") or {}).get("start", 0) <= now_ts < (ctp.get("pre") or {}).get("end", 0)
            else "post" if (ctp.get("post") or {}).get("start", 0) <= now_ts < (ctp.get("post") or {}).get("end", 0)
            else "closed"
        )
        return Quote(
            symbol=m.get("symbol", symbol), price=price, source=self.name, quality=Quality.DELAYED,
            as_of=datetime.fromtimestamp(int(m["regularMarketTime"]), UTC),
            change_24h_pct=(price / float(prev) - 1) * 100 if prev else None, change_basis="vs previous close",
            volume_24h=m.get("regularMarketVolume"),
            high_24h=m.get("regularMarketDayHigh"), low_24h=m.get("regularMarketDayLow"), extra=extra,
        )

    async def candles(self, symbol: str, interval: str, rng: str | None = None) -> list[Bar]:
        if interval not in YAHOO_RANGE_FOR:
            raise ValueError(f"unsupported interval {interval}")
        yi, max_rng = YAHOO_RANGE_FOR[interval]
        r = await self._chart(symbol, yi, rng or max_rng)
        ts = r.get("timestamp") or []
        q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
        bars: list[Bar] = []
        for i, t in enumerate(ts):
            o, h, lo, c, v = (q.get(k, [None] * len(ts))[i] for k in ("open", "high", "low", "close", "volume"))
            if None in (o, h, lo, c):
                continue  # missing bar from provider: skipped, never filled
            bars.append(Bar(datetime.fromtimestamp(t, UTC), float(o), float(h), float(lo), float(c), float(v or 0)))
        if interval == "4h":
            bars = resample(bars, 4 * 3600)
        return bars


def resample(bars: list[Bar], seconds: int) -> list[Bar]:
    out: list[Bar] = []
    cur: Bar | None = None
    bucket = None
    for b in bars:
        k = int(b.ts.timestamp()) // seconds
        if k != bucket:
            if cur:
                out.append(cur)
            bucket = k
            cur = Bar(datetime.fromtimestamp(k * seconds, UTC), b.open, b.high, b.low, b.close, b.volume)
        else:
            assert cur is not None
            cur.high = max(cur.high, b.high)
            cur.low = min(cur.low, b.low)
            cur.close = b.close
            cur.volume += b.volume
    if cur:
        out.append(cur)
    return out


class FinnhubProvider:
    name = "finnhub"

    @property
    def key(self) -> str:
        return get_settings().finnhub_api_key

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    async def _get(self, path: str, **params: Any) -> Any:
        if not self.enabled:
            raise RuntimeError("finnhub API key not configured (QTI_FINNHUB_API_KEY)")
        # Key sent as header, never logged or placed in URLs we persist.
        return await fetch(self.name, f"{FH}/{path}", params=params, headers={"X-Finnhub-Token": self.key}, cache_ttl=15)

    async def quote(self, symbol: str) -> Quote:
        d = await self._get("quote", symbol=symbol)
        if not d or not d.get("c"):
            raise ValueError(f"finnhub: no quote for {symbol}")
        return Quote(
            symbol=symbol, price=float(d["c"]), source=self.name, quality=Quality.LIVE,
            as_of=datetime.fromtimestamp(int(d["t"]), UTC), change_24h_pct=d.get("dp"),
            change_basis="vs previous close", high_24h=d.get("h"), low_24h=d.get("l"),
            extra={"provider_note": "Finnhub quote (US exchanges; real-time on free tier per Finnhub docs)"},
        )

    async def profile(self, symbol: str) -> dict[str, Any]:
        return dict(await self._get("stock/profile2", symbol=symbol) or {})

    async def earnings_calendar(self, start: date, end: date, symbol: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"from": start.isoformat(), "to": end.isoformat()}
        if symbol:
            params["symbol"] = symbol
        d = await self._get("calendar/earnings", **params)
        return list((d or {}).get("earningsCalendar") or [])

    async def recommendation(self, symbol: str) -> list[dict[str, Any]]:
        return list(await self._get("stock/recommendation", symbol=symbol) or [])


yahoo = YahooChartProvider()
finnhub = FinnhubProvider()


async def stock_quote(symbol: str) -> Quote:
    """Finnhub first when configured (indices aren't on Finnhub free), else Yahoo. Raises if all fail."""
    errors: list[str] = []
    if finnhub.enabled and not symbol.startswith("^") and "=" not in symbol:
        try:
            return await finnhub.quote(symbol)
        except Exception as e:  # noqa: BLE001
            errors.append(f"finnhub: {e}")
    if get_settings().enable_yahoo:
        try:
            return await yahoo.quote(symbol)
        except Exception as e:  # noqa: BLE001
            errors.append(f"yahoo: {e}")
    else:
        errors.append("yahoo disabled")
    raise RuntimeError("; ".join(errors) or "no equity provider configured")


async def stock_candles(symbol: str, interval: str, rng: str | None = None) -> tuple[list[Bar], str]:
    if not get_settings().enable_yahoo:
        raise RuntimeError("No historical equity provider enabled (enable Yahoo or add one)")
    return await yahoo.candles(symbol, interval, rng), "yahoo"


def days_ago(n: int) -> date:
    return (utcnow() - timedelta(days=n)).date()
