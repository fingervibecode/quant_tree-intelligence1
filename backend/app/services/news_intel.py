"""News intelligence: groups ingested (real, deduplicated) headlines by macro theme, maps themes to the sectors they
typically affect, and shows the OBSERVED price reaction of mentioned companies since publication.

"Already priced in" cannot be established from headlines alone (it needs expectations / consensus data). We only
report what the evidence allows: the observed move since publication, and whether it is large relative to the
stock's normal daily range. Nothing is invented: no headline, source or time is generated here."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.db import session_scope
from app.models import NewsItem
from app.reliability import as_utc, utcnow
from app.services import market

THEMES: dict[str, dict[str, Any]] = {
    "federal_reserve": {"title": "Federal Reserve", "categories": {"federal_reserve", "central_banks"},
                        "sectors": ["Financials", "Real Estate", "Information Technology", "Utilities"],
                        "why": "Policy-rate expectations change discount rates (long-duration growth stocks, real "
                               "estate, utilities) and bank net interest margins."},
    "interest_rates": {"title": "Interest rates & yields", "categories": {"interest_rates"},
                       "sectors": ["Financials", "Real Estate", "Utilities", "Information Technology"],
                       "why": "Yield moves reprice rate-sensitive sectors and growth valuations."},
    "inflation": {"title": "Inflation", "categories": {"inflation"},
                  "sectors": ["Consumer Staples", "Consumer Discretionary", "Energy", "Materials"],
                  "why": "Inflation data feeds rate expectations and input-cost / pricing-power narratives."},
    "employment": {"title": "Employment", "categories": {"employment", "us_economy"},
                   "sectors": ["Consumer Discretionary", "Industrials", "Financials"],
                   "why": "Labor data drives growth and rate expectations and consumer-spending outlooks."},
    "geopolitics": {"title": "Geopolitics & trade", "categories": {"geopolitics"},
                    "sectors": ["Energy", "Industrials", "Materials", "Information Technology"],
                    "why": "Conflicts, sanctions and tariffs affect energy prices, supply chains and exporters."},
    "earnings": {"title": "Corporate earnings", "categories": {"earnings"}, "event_tags": {"earnings"},
                 "sectors": [], "why": "Company results and guidance move the reporting stock and sometimes peers."},
}


def _reaction(symbol: str, published: Any) -> dict[str, Any] | None:
    df = market.load_candles(symbol, "1d", since=published - timedelta(days=40))
    if len(df) < 16:
        return None
    before = df[df.index < published]
    if before.empty:
        return None
    ref = float(before["close"].iloc[-1])
    last = float(df["close"].iloc[-1])
    rng = (df["high"] - df["low"]).tail(20).mean()
    move = last / ref - 1
    big = abs(last - ref) > 1.5 * float(rng)
    return {"symbol": symbol, "reference_close": ref, "reference_date": before.index[-1].date().isoformat(),
            "latest_close": last, "latest_date": df.index[-1].date().isoformat(), "move": move,
            "large_vs_normal_range": bool(big),
            "note": ("Observed move since the last close before publication. A large move is consistent with the news "
                     "being at least partly reflected in the price, but other factors may have caused it."
                     if big else "Observed move since publication is within the stock's normal daily range.")}


def intelligence(hours: int = 72) -> dict[str, Any]:
    since = utcnow() - timedelta(hours=hours)
    with session_scope() as s:
        rows = s.scalars(select(NewsItem).where(NewsItem.published_at >= since)
                         .order_by(NewsItem.relevance.desc(), NewsItem.published_at.desc()).limit(1500)).all()
        seen: set[str] = set()
        items: list[dict[str, Any]] = []
        for r in rows:
            if r.cluster_id in seen:  # one item per duplicate cluster
                continue
            seen.add(r.cluster_id)
            items.append({"id": r.id, "headline": r.headline, "source": r.source, "url": r.url,
                          "published_at": as_utc(r.published_at), "categories": set(r.categories or []),
                          "event_tags": set(r.event_tags or []), "tickers": list(r.tickers or []),
                          "tone": (r.sentiment or {}).get("compound"), "story_type": r.story_type,
                          "duplicates": r.duplicate_count, "relevance": r.relevance})
    out = []
    for key, th in THEMES.items():
        hits = [i for i in items if i["categories"] & th["categories"] or i["event_tags"] & th.get("event_tags", set())]
        if not hits:
            out.append({"theme": key, "title": th["title"], "count": 0, "items": [], "sectors": th["sectors"],
                        "why": th["why"]})
            continue
        tones = [i["tone"] for i in hits if i["tone"] is not None]
        affected: dict[str, int] = {}
        for i in hits:
            for t in i["tickers"]:
                affected[t] = affected.get(t, 0) + 1
        reactions = []
        for t in list(affected)[:6]:
            first = min(i["published_at"] for i in hits if t in i["tickers"])
            react = _reaction(t, first)
            if react:
                reactions.append(react)
        out.append({
            "theme": key, "title": th["title"], "count": len(hits), "sectors": th["sectors"], "why": th["why"],
            "average_tone": sum(tones) / len(tones) if tones else None,
            "affected_tickers": sorted(affected.items(), key=lambda kv: -kv[1])[:10],
            "reactions": reactions,
            "items": [{**{k: v for k, v in i.items() if k not in ("categories", "event_tags")},
                       "published_at": i["published_at"].isoformat(),
                       "categories": sorted(i["categories"])} for i in hits[:12]],
        })
    out.sort(key=lambda x: -x["count"])
    return {"window_hours": hours, "unique_stories": len(items), "themes": out,
            "method": "Rule-based theme tagging of ingested RSS / SEC headlines; duplicates collapsed by cluster.",
            "priced_in_note": "Whether news is 'priced in' needs expectations data (consensus forecasts, options). Only "
                              "observed price reactions are shown; they are not proof of cause."}
