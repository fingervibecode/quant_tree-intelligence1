"""Shared shapes and data access for the 11SKILL modules."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from app.models import utcnow
from app.providers.stocks import yahoo
from app.services import market, market_hours

NY = ZoneInfo("America/New_York")
OPEN = time(9, 30)
SESSION_BARS = 78  # 9:30 to 16:00 in 5-minute bars
BAR_MIN = 5

STANCES = ("support", "contradict", "neutral", "context")


def finding(key: str, *, status: str = "ok", stance: str = "neutral", strength: float = 0.0, summary: str,
            points: list[str] | None = None, missing: list[str] | None = None, reliability: str = "medium",
            critical: str | None = None, data: dict[str, Any] | None = None, source: str = "",
            as_of: str | None = None) -> dict[str, Any]:
    """One skill's structured result for one asset.

    status: ok | not_applicable | unavailable | error. stance: support | contradict | neutral | context (context =
    shown, never votes). strength 0..1. critical: a reason that must veto the opportunity, or None."""
    assert stance in STANCES
    return {"skill": key, "status": status, "stance": stance, "strength": round(max(0.0, min(1.0, strength)), 2),
            "summary": summary, "points": points or [], "missing": missing or [], "reliability": reliability,
            "critical": critical, "data": data or {}, "source": source, "as_of": as_of}


def na(key: str, why: str) -> dict[str, Any]:
    return finding(key, status="not_applicable", stance="context", summary=why)


def unavailable(key: str, why: str, missing: list[str] | None = None) -> dict[str, Any]:
    return finding(key, status="unavailable", stance="context", summary=why, missing=missing or [why], reliability="low")


def num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


# ------------------------------------------------------------------ clock
def now_ny() -> datetime:
    return utcnow().astimezone(NY)


def session_close(d: date) -> time | None:
    b = market_hours.session_bounds("XNYS", d)
    return b["close"].astimezone(NY).time() if b else None


def clock12(t: datetime | time) -> str:
    h, m = t.hour, t.minute
    return f"{(h - 1) % 12 + 1}:{m:02d} {'AM' if h < 12 else 'PM'}"


# ------------------------------------------------------------------ intraday bars
async def intraday_5m(symbol: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    """60 days of regular-session 5-minute bars (Yahoo, delayed), New York time index.

    Only bars on the 5-minute grid inside 9:30-16:00 are kept; the live tick and null bars are dropped. A column
    `complete` marks bars whose 5 minutes have elapsed (only those may be used by any rule)."""
    r = await yahoo._chart(symbol, "5m", "60d")
    ts = r.get("timestamp") or []
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    rows = []
    for i, t in enumerate(ts):
        o, h, lo, c, v = (q.get(k, [None] * len(ts))[i] for k in ("open", "high", "low", "close", "volume"))
        if None in (o, h, lo, c):
            continue
        dt = datetime.fromtimestamp(t, NY)
        if dt.second or dt.minute % BAR_MIN:
            continue
        if not (OPEN <= dt.time() < time(16, 0)):
            continue
        rows.append((dt, float(o), float(h), float(lo), float(c), float(v or 0)))
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).drop_duplicates("ts", keep="last")
    if df.empty:
        return df, dict(r.get("meta") or {})
    df = df.set_index("ts").sort_index()
    df["complete"] = [ix + timedelta(minutes=BAR_MIN) <= now_ny() for ix in df.index]
    return df, dict(r.get("meta") or {})


def sessions(df: pd.DataFrame) -> dict[date, pd.DataFrame]:
    out: dict[date, pd.DataFrame] = {}
    if df.empty:
        return out
    for d, g in df.groupby(df.index.date):
        out[d] = g
    return out


def slot(ts: datetime) -> int:
    return (ts.hour * 60 + ts.minute - (9 * 60 + 30)) // BAR_MIN


# ------------------------------------------------------------------ daily bars and instrument metadata
async def daily(symbol: str, min_bars: int = 60) -> pd.DataFrame:
    df = market.load_candles(symbol, "1d")
    stale = df.empty or (utcnow() - df.index[-1].to_pydatetime()) > timedelta(days=4)
    if stale or len(df) < min_bars:
        try:
            await market.sync_equity_candles(symbol, "1d")
            df = market.load_candles(symbol, "1d")
        except Exception:  # noqa: BLE001, S110 - callers report missing data
            pass
    return df


async def meta(symbol: str) -> dict[str, Any]:
    """Name, instrument type, currency, last price and its time (Yahoo chart meta; delayed)."""
    r = await yahoo._chart(symbol, "1d", "5d")
    m = r.get("meta") or {}
    t = m.get("regularMarketTime")
    # previous close = last daily close of an EARLIER session (chartPreviousClose of a 5-day range is 5 days old)
    prev = None
    ts = r.get("timestamp") or []
    closes = (((r.get("indicators") or {}).get("quote") or [{}])[0].get("close")) or []
    if t:
        today = datetime.fromtimestamp(int(t), NY).date()
        for x, c in zip(ts, closes, strict=False):
            if c is not None and datetime.fromtimestamp(int(x), NY).date() < today:
                prev = float(c)
    return {"symbol": symbol, "name": m.get("longName") or m.get("shortName"), "type": m.get("instrumentType"),
            "currency": m.get("currency"), "exchange": m.get("fullExchangeName"), "price": num(m.get("regularMarketPrice")),
            "previous_close": prev,
            "price_time": datetime.fromtimestamp(int(t), NY).isoformat() if t else None,
            "quality": "DELAYED" if m.get("instrumentType") != "MUTUALFUND" else "END-OF-DAY NAV",
            "source": "Yahoo Finance chart endpoint (unofficial, delayed)"}


def rsi_wilder(closes: list[float], n: int = 14) -> float | None:
    """Wilder's RSI on closes, as in trader-scanner/scan.py."""
    if len(closes) < n + 1:
        return None
    g = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, len(closes))]
    lo = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, len(closes))]
    ag, al = sum(g[:n]) / n, sum(lo[:n]) / n
    for i in range(n, len(g)):
        ag = (ag * (n - 1) + g[i]) / n
        al = (al * (n - 1) + lo[i]) / n
    return 100 - 100 / (1 + ag / al) if al else 100.0
