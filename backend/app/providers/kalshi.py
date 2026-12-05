"""Kalshi public market data (read-only, unauthenticated GET endpoints). Used only to obtain real quoted prices
for BTC/ETH research contracts. This application never authenticates to Kalshi and never places orders."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from dateutil import parser as dtparse

from app.providers.http import fetch

BASE = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = {"BTC": ["KXBTCD"], "ETH": ["KXETHD"], "SOL": ["KXSOLD"]}


def _dollars(m: dict[str, Any], key: str) -> float | None:
    v = m.get(f"{key}_dollars")
    if v is not None and v != "":
        return float(v)
    c = m.get(key)
    return float(c) / 100 if c is not None and c != "" else None


async def markets(asset: str, limit: int = 200) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for series in SERIES.get(asset.upper(), []):
        d = await fetch("kalshi", f"{BASE}/markets", params={"series_ticker": series, "status": "open", "limit": limit},
                        cache_ttl=20)
        for m in d.get("markets", []):
            if m.get("strike_type") != "greater" or m.get("floor_strike") is None:
                continue
            ya = _dollars(m, "yes_ask")
            out.append({
                "ticker": m["ticker"], "title": m.get("title"), "subtitle": m.get("yes_sub_title") or m.get("subtitle"),
                "strike": float(m["floor_strike"]),
                "close_time": dtparse.isoparse(m["close_time"]).astimezone(UTC).isoformat(),
                "yes_bid": _dollars(m, "yes_bid"), "yes_ask": ya, "no_ask": _dollars(m, "no_ask"),
                "volume": m.get("volume"), "open_interest": m.get("open_interest"),
                "source": "kalshi (public read-only market data)",
                "url": f"https://kalshi.com/markets/{series.lower()}",
            })
    return out


def parse_time(s: str) -> datetime:
    return datetime.fromisoformat(s)
