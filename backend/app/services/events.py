"""Earnings and corporate-event calendar.

Earnings dates, in order of preference:
  1. Finnhub earnings calendar when QTI_FINNHUB_API_KEY is configured (provider-scheduled date + session);
  2. otherwise an ESTIMATE from the company's own history of SEC 8-K Item 2.02 (earnings release) filings: the
     median spacing of past releases added to the last one. The expected time of day comes from the acceptance
     timestamps of past releases. It is always labelled "estimated".
Historical reaction: for every past Item 2.02 release, the absolute move from the close before the release to the
close after it (next session if released after 16:00 New York time), compared with the stock's typical daily move.
Macro events (FOMC, CPI, payrolls, GDP...) come from the existing official-calendar table.
Nothing is classified as bullish or bearish in advance."""

from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import select

from app.db import session_scope
from app.models import EconEvent
from app.reliability import as_utc, health, utcnow
from app.services import market, sec_intel

NY = ZoneInfo("America/New_York")
_cache: dict[str, tuple[float, Any]] = {}


def _accepted_ny(s: str) -> datetime | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(NY)
    except (ValueError, AttributeError):
        return None


def earnings_history(filings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for f in filings:
        if f["form"] in ("8-K", "8-K/A") and "2.02" in f["items"]:
            acc = _accepted_ny(f["accepted"])
            out.append({"filed": f["filed"], "accepted_ny": acc.isoformat() if acc else None,
                        "after_close": bool(acc and acc.hour >= 16), "before_open": bool(acc and acc.hour < 9),
                        "url": f["url"]})
    return out


def reaction_stats(hist: list[dict[str, Any]], symbol: str) -> dict[str, Any] | None:
    df = market.load_candles(symbol, "1d")
    if len(df) < 80 or not hist:
        return None
    closes = df["close"]
    dates = closes.index.tz_convert(NY).normalize().date if hasattr(closes.index, "tz_convert") else closes.index.date
    moves: list[dict[str, Any]] = []
    for h in hist:
        d = date.fromisoformat(h["filed"])
        idx = [i for i, x in enumerate(dates) if x >= d]
        if not idx:
            continue
        i = idx[0]
        react = i + 1 if h["after_close"] and dates[i] == d else i
        if react >= len(closes) or react < 1 or react - 61 < 0:
            continue
        prev = closes.iloc[react - 1]
        move = float(closes.iloc[react] / prev - 1)
        typical = float(np.median(np.abs(closes.iloc[react - 61:react - 1].pct_change().dropna())))
        moves.append({"date": str(dates[react]), "move": move, "typical_daily": typical})
    if not moves:
        return None
    absm = [abs(m["move"]) for m in moves]
    typ = statistics.median(m["typical_daily"] for m in moves)
    return {"n": len(moves), "median_abs_move": statistics.median(absm), "max_abs_move": max(absm),
            "typical_daily_move": typ, "ratio": statistics.median(absm) / typ if typ else None,
            "up_count": sum(1 for m in moves if m["move"] > 0), "events": moves[:12],
            "method": "Close before the release to the close after it (next session for after-close releases), from "
                      "stored daily bars. Direction has no predictive meaning here; the size tells you how much risk "
                      "the event carries."}


async def next_earnings(symbol: str) -> dict[str, Any] | None:
    key = f"ne:{symbol}"
    hit = _cache.get(key)
    if hit and utcnow().timestamp() - hit[0] < 6 * 3600:
        return dict(hit[1]) if hit[1] else None
    res = await _next_earnings(symbol)
    _cache[key] = (utcnow().timestamp(), res)
    return res


async def _next_earnings(symbol: str) -> dict[str, Any] | None:
    from app.providers.stocks import days_ago, finnhub

    today = date.today()
    if finnhub.enabled:
        try:
            items = await finnhub.earnings_calendar(days_ago(0), days_ago(-90), symbol=symbol)
            items = sorted([i for i in items if i.get("date")], key=lambda i: i["date"])
            if items:
                e = items[0]
                d = date.fromisoformat(e["date"])
                hour = {"bmo": "before the open", "amc": "after the close", "dmh": "during market hours"}.get(e.get("hour") or "", "time not given")
                return {"date": e["date"], "days_until": (d - today).days, "status": "scheduled (provider calendar)",
                        "confirmed": True, "time": hour, "timezone": "America/New_York", "source": "Finnhub earnings calendar",
                        "eps_estimate": e.get("epsEstimate"), "revenue_estimate": e.get("revenueEstimate")}
        except Exception as ex:  # noqa: BLE001
            health.failure("feed:finnhub", ex, kind="feed", symbol=symbol)
    co = await sec_intel.company_filings(symbol)
    if not co.get("available"):
        return None
    hist = earnings_history(co["filings"])
    if len(hist) < 2:
        return None
    ds = sorted(date.fromisoformat(h["filed"]) for h in hist)
    gaps = [(b - a).days for a, b in zip(ds[-6:], ds[-5:], strict=False) if 60 <= (b - a).days <= 120]
    gap = int(statistics.median(gaps)) if gaps else 91
    nxt = ds[-1] + timedelta(days=gap)
    while nxt < today - timedelta(days=3):
        nxt += timedelta(days=gap)
    after = sum(1 for h in hist[:6] if h["after_close"])
    before = sum(1 for h in hist[:6] if h["before_open"])
    when = ("usually after the close" if after >= 4 else "usually before the open" if before >= 4 else "time varies")
    return {"date": nxt.isoformat(), "days_until": (nxt - today).days, "status": "estimated", "confirmed": False,
            "time": when, "timezone": "America/New_York",
            "source": f"Estimate from {len(hist)} past SEC 8-K Item 2.02 earnings releases (median spacing {gap} days; "
                      f"last {ds[-1].isoformat()})",
            "last_release": ds[-1].isoformat(), "last_release_url": hist[0]["url"]}


def macro_events(days: int = 14) -> list[dict[str, Any]]:
    now = utcnow()
    with session_scope() as s:
        rows = s.scalars(select(EconEvent).where(EconEvent.scheduled_at >= now - timedelta(hours=6),
                                                 EconEvent.scheduled_at <= now + timedelta(days=days))
                         .order_by(EconEvent.scheduled_at)).all()
        out = []
        for e in rows:
            ts = as_utc(e.scheduled_at)
            out.append({"kind": "macro", "title": e.name, "date": ts.isoformat() if ts else None,
                        "importance": e.importance, "confirmed": True, "source": e.source,
                        "url": e.source_url, "timezone": "UTC", "time_known": e.time_known,
                        "previous": e.previous_value,
                        "impact": "Market-wide: can move indices, rates and volatility for the whole session."})
        return out


async def company_events(symbol: str) -> dict[str, Any]:
    co = await sec_intel.company_filings(symbol)
    if not co.get("available"):
        return {"available": False, "reason": co.get("reason")}
    hist = earnings_history(co["filings"])
    nxt = await next_earnings(symbol)
    react = reaction_stats(hist, symbol)
    upcoming: list[dict[str, Any]] = []
    if nxt:
        imp = "high" if react and (react.get("ratio") or 0) >= 2.5 else "medium"
        upcoming.append({"kind": "earnings", "title": f"{symbol} quarterly results", "date": nxt["date"],
                         "days_until": nxt["days_until"], "time": nxt["time"], "timezone": nxt["timezone"],
                         "confirmed": nxt["confirmed"], "status": nxt["status"], "importance": imp, "source": nxt["source"],
                         "historical_reaction": react,
                         "impact": ("Earnings typically move this stock "
                                    f"{react['median_abs_move']:.1%} (median of {react['n']} releases) vs a typical day "
                                    f"of {react['typical_daily_move']:.1%}." if react else
                                    "Earnings can move the stock sharply in either direction.")})
    proxy = next((f for f in co["filings"] if f["form"] == "DEF 14A"), None)
    return {"available": True, "symbol": symbol, "upcoming": upcoming, "earnings_history": hist[:12],
            "historical_reaction": react, "next_earnings": nxt,
            "proxy": {"filed": proxy["filed"], "url": proxy["url"]} if proxy else None,
            "not_available": {"dividends": "Dividend dates are not in the configured free sources.",
                              "consensus": "Analyst EPS / revenue expectations require a licensed provider "
                                           "(QTI_FINNHUB_API_KEY), so 'actual vs expected' cannot be computed without one."}}


async def calendar(symbols: list[str], days: int = 30) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    for sym in symbols:
        try:
            e = await next_earnings(sym)
        except Exception as ex:  # noqa: BLE001
            errors.append(f"{sym}: {ex}"[:120])
            continue
        if e and -1 <= e["days_until"] <= days:
            items.append({"kind": "earnings", "symbol": sym, "title": f"{sym} earnings", **e})
    items.extend(macro_events(min(days, 30)))
    items.sort(key=lambda x: str(x.get("date") or ""))
    return {"events": items, "symbols_checked": len(symbols), "errors": errors,
            "legend": {"confirmed": "scheduled by an official calendar or the provider",
                       "estimated": "projected from the company's past release spacing - not announced"}}
