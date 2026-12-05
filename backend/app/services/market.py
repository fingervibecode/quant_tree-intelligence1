"""Market data service: provider fallback, quote cache with honest staleness labels, candle persistence."""

from __future__ import annotations

import math
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.config import get_settings
from app.db import get_engine, session_scope
from app.models import BookSnapshot, Candle
from app.providers.base import INTERVAL_SECONDS, Bar, BookStats, Quality, Quote, validate_bars
from app.providers.crypto import PROVIDERS, okx_perp_indicators
from app.providers.stocks import stock_candles, stock_quote
from app.reliability import as_utc, health, utcnow

FRESH_BUDGET = {"crypto": 90.0, "equity": 30 * 60.0}  # seconds before a quote is labeled stale


class NoDataError(RuntimeError):
    pass


_quote_cache: dict[str, tuple[Quote, float]] = {}
_book_cache: dict[str, tuple[BookStats, float]] = {}


def freshness(as_of: datetime, retrieved_mono: float, budget: float) -> dict[str, Any]:
    age = (utcnow() - as_of).total_seconds()
    since_fetch = time.monotonic() - retrieved_mono
    return {
        "age_seconds": round(age, 1),
        "seconds_since_fetch": round(since_fetch, 1),
        "status": "fresh" if since_fetch <= budget and age <= budget * 4 else "stale",
    }


def _quote_payload(q: Quote, mono: float, budget: float, attempts: list[str]) -> dict[str, Any]:
    d = q.as_dict()
    f = freshness(q.as_of, mono, budget)
    d["freshness"] = f
    if f["status"] == "stale" and q.quality == Quality.LIVE:
        d["quality"] = Quality.CACHED.value
    d["provider_errors"] = attempts
    return d


async def crypto_quote(asset: str, max_age: float = 5.0) -> dict[str, Any]:
    asset = asset.upper()
    hit = _quote_cache.get(asset)
    if hit and time.monotonic() - hit[1] < max_age:
        return _quote_payload(hit[0], hit[1], FRESH_BUDGET["crypto"], [])
    errors: list[str] = []
    for p in PROVIDERS:
        try:
            q = await p.quote(asset)
            _quote_cache[asset] = (q, time.monotonic())
            health.success("feed:crypto", kind="feed", provider=p.name)
            return _quote_payload(q, time.monotonic(), FRESH_BUDGET["crypto"], errors)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{p.name}: {type(e).__name__}: {e}"[:200])
    health.failure("feed:crypto", f"all providers failed for {asset}: {errors}", kind="feed")
    if hit:  # last good value, explicitly labeled as cached/stale - never presented as live
        d = _quote_payload(hit[0], hit[1], FRESH_BUDGET["crypto"], errors)
        d["quality"] = Quality.CACHED.value
        d["freshness"]["status"] = "stale"
        return d
    raise NoDataError(f"no data for {asset}: {'; '.join(errors)}")


def _equity_payload(q: Quote, mono: float) -> dict[str, Any]:
    d = _quote_payload(q, mono, FRESH_BUDGET["equity"], [])
    # Equity quotes are evaluated against the market session: a closed market isn't "stale" data.
    if (q.extra or {}).get("market_session") == "closed" and d["freshness"]["status"] == "stale":
        d["freshness"]["status"] = "market_closed"
    return d


async def equity_quote(symbol: str, max_age: float = 20.0) -> dict[str, Any]:
    key = f"EQ:{symbol}"
    hit = _quote_cache.get(key)
    if hit and time.monotonic() - hit[1] < max_age:
        return _equity_payload(*hit)
    try:
        q = await stock_quote(symbol)
    except Exception as e:  # noqa: BLE001
        health.failure("feed:equity", e, kind="feed", symbol=symbol)
        if hit:
            d = _quote_payload(hit[0], hit[1], FRESH_BUDGET["equity"], [str(e)[:200]])
            d["quality"] = Quality.CACHED.value
            d["freshness"]["status"] = "stale"
            return d
        raise NoDataError(str(e)) from e
    _quote_cache[key] = (q, time.monotonic())
    health.success("feed:equity", kind="feed", provider=q.source)
    return _equity_payload(q, time.monotonic())


async def crypto_book(asset: str, max_age: float = 5.0) -> dict[str, Any]:
    asset = asset.upper()
    hit = _book_cache.get(asset)
    if hit and time.monotonic() - hit[1] < max_age:
        b = hit[0]
    else:
        errors: list[str] = []
        b = None
        for p in PROVIDERS:
            try:
                b = await p.book(asset)
                break
            except Exception as e:  # noqa: BLE001
                errors.append(f"{p.name}: {e}"[:200])
        if b is None:
            health.failure("feed:orderbook", f"{asset}: {errors}", kind="feed")
            raise NoDataError(f"order book unavailable for {asset}: {errors}")
        _book_cache[asset] = (b, time.monotonic())
        health.success("feed:orderbook", kind="feed", provider=b.source)
    assert b is not None
    d = b.as_dict()
    d["quality"] = Quality.LIVE.value
    d["freshness"] = freshness(b.as_of, _book_cache[asset][1], FRESH_BUDGET["crypto"])
    return d


async def perp(asset: str) -> dict[str, Any]:
    spot = None
    try:
        spot = (await crypto_quote(asset))["price"]
    except NoDataError:
        pass
    try:
        d = await okx_perp_indicators(asset, spot)
        health.success("feed:perp", kind="feed")
        return d
    except Exception as e:
        health.failure("feed:perp", e, kind="feed")
        raise NoDataError(f"perp data unavailable: {e}") from e


def record_book_snapshot(b: dict[str, Any]) -> None:
    with session_scope() as s:
        s.add(
            BookSnapshot(
                symbol=b["symbol"], ts=datetime.fromisoformat(b["as_of"]), mid=b["mid"], spread_bps=b["spread_bps"],
                imbalance=b["imbalance"], bid_depth=b["bid_depth_usd"], ask_depth=b["ask_depth_usd"], source=b["source"],
            )
        )


# ---------------------------------------------------------------- candle persistence
def upsert_candles(symbol: str, interval: str, bars: list[Bar], source: str) -> int:
    if not bars:
        return 0
    rows = [
        {"symbol": symbol, "interval": interval, "ts": b.ts, "open": b.open, "high": b.high, "low": b.low,
         "close": b.close, "volume": b.volume, "source": source}
        for b in bars
    ]
    eng = get_engine()
    ins = pg_insert if eng.dialect.name == "postgresql" else sqlite_insert
    n = 0
    with eng.begin() as conn:
        for i in range(0, len(rows), 500):
            stmt = ins(Candle).values(rows[i : i + 500]).on_conflict_do_nothing(
                index_elements=["symbol", "interval", "ts"]
            )
            n += conn.execute(stmt).rowcount or 0
    return n


def last_candle_ts(symbol: str, interval: str) -> datetime | None:
    with session_scope() as s:
        ts = s.scalar(select(func.max(Candle.ts)).where(Candle.symbol == symbol, Candle.interval == interval))
    return as_utc(ts)


def completed(bars: list[Bar], interval: str, period_seconds: float | None = None) -> list[Bar]:
    """Bars whose period has fully elapsed. `period_seconds` overrides the interval length, e.g. for a daily
    equity bar, which is final when the regular session ends rather than 24 hours after it opened."""
    step = period_seconds if period_seconds is not None else INTERVAL_SECONDS[interval]
    now = utcnow()
    return [b for b in bars if b.ts + timedelta(seconds=step) <= now]


# A daily equity bar is stamped at the regular-session open (09:30 New York) and is final once the 6.5-hour session
# has closed; 30 minutes of margin covers late prints. Shorter (half-day) sessions are covered by the same bound.
EQUITY_DAY_SESSION_SECONDS = 7 * 3600


async def sync_crypto_candles(asset: str, interval: str = "5m", target_bars: int = 8640) -> dict[str, Any]:
    """Incrementally store completed bars. Primary provider first; Kraken fallback for recent data only."""
    step = INTERVAL_SECONDS[interval]
    last = last_candle_ts(asset, interval)
    need = target_bars if last is None else min(target_bars, math.ceil((utcnow() - last).total_seconds() / step) + 2)
    errors: list[str] = []
    for p in PROVIDERS:
        try:
            raw = await p.candles(asset, interval, limit=max(need, 2))
            bars, stats = validate_bars(completed(raw, interval), interval)
            added = upsert_candles(asset, interval, bars, p.name)
            health.success("feed:candles", kind="feed", provider=p.name)
            return {"asset": asset, "interval": interval, "source": p.name, "added": added, **stats}
        except Exception as e:  # noqa: BLE001
            errors.append(f"{p.name}: {e}"[:200])
    health.failure("feed:candles", f"{asset} {interval}: {errors}", kind="feed")
    raise NoDataError(f"candle sync failed: {errors}")


async def sync_equity_candles(symbol: str, interval: str = "1d") -> dict[str, Any]:
    raw, src = await stock_candles(symbol, interval)
    # Only bars whose full period has elapsed are stored (the in-progress session bar is excluded).
    period = EQUITY_DAY_SESSION_SECONDS if interval == "1d" else None
    bars, stats = validate_bars(completed(raw, interval, period), interval)
    added = upsert_candles(symbol, interval, bars, src)
    return {"symbol": symbol, "interval": interval, "source": src, "added": added, **stats}


def load_candles(symbol: str, interval: str, since: datetime | None = None, limit: int | None = None) -> pd.DataFrame:
    q = select(Candle.ts, Candle.open, Candle.high, Candle.low, Candle.close, Candle.volume, Candle.source).where(
        Candle.symbol == symbol, Candle.interval == interval
    )
    if since is not None:
        q = q.where(Candle.ts >= since)
    q = q.order_by(Candle.ts.desc())
    if limit:
        q = q.limit(limit)
    with get_engine().connect() as c:
        df = pd.read_sql(q, c)
    if df.empty:
        return df
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    return df.sort_values("ts").set_index("ts")


async def live_candles(symbol: str, interval: str, asset_class: str, limit: int = 300) -> dict[str, Any]:
    """Chart data straight from providers (for intervals we don't persist)."""
    if asset_class == "crypto":
        errors: list[str] = []
        for p in PROVIDERS:
            try:
                raw = await p.candles(symbol, interval, limit=limit)
                bars, stats = validate_bars(raw, interval)
                return {"bars": bars, "source": p.name, "quality": Quality.LIVE.value, "validation": stats}
            except Exception as e:  # noqa: BLE001
                errors.append(f"{p.name}: {e}"[:200])
        raise NoDataError(f"no candles: {errors}")
    raw, src = await stock_candles(symbol, interval)
    bars, stats = validate_bars(raw, interval)
    return {"bars": bars[-limit:], "source": src, "quality": Quality.DELAYED.value, "validation": stats}


def bars_to_json(bars: list[Bar]) -> list[dict[str, Any]]:
    return [
        {"t": int(b.ts.timestamp()), "o": b.open, "h": b.high, "l": b.low, "c": b.close, "v": b.volume} for b in bars
    ]


def assets() -> list[str]:
    return get_settings().crypto_asset_list


def now_utc() -> datetime:
    return datetime.now(UTC)
