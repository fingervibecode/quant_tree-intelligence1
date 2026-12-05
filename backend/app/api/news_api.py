from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import or_, select

from app.api.common import clean
from app.db import session_scope
from app.models import Bookmark, EconEvent, NewsItem
from app.news.service import item_dict, refresh_news
from app.reliability import as_utc, utcnow
from app.services.calendar import event_dict, refresh_calendar

router = APIRouter(tags=["news"])
_last_manual_refresh: dict[str, datetime] = {}


@router.get("/news")
def list_news(
    q: str | None = Query(None, max_length=100), category: str | None = None, asset: str | None = None,
    ticker: str | None = None, region: str | None = None, story_type: str | None = None,
    sentiment: str | None = Query(None, pattern="^(positive|negative|neutral)$"),
    since: datetime | None = None, until: datetime | None = None, breaking: bool | None = None,
    bookmarked: bool | None = None, min_relevance: float = Query(0.0, ge=0, le=1),
    dedupe: bool = True, limit: int = Query(60, ge=1, le=300), offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    with session_scope() as s:
        stmt = select(NewsItem).order_by(NewsItem.published_at.desc())
        if q:
            like = f"%{q}%"  # bound parameter: no SQL injection
            stmt = stmt.where(or_(NewsItem.headline.ilike(like), NewsItem.summary.ilike(like)))
        if region:
            stmt = stmt.where(NewsItem.region == region)
        if story_type:
            stmt = stmt.where(NewsItem.story_type == story_type)
        if since:
            stmt = stmt.where(NewsItem.published_at >= since)
        if until:
            stmt = stmt.where(NewsItem.published_at <= until)
        if breaking is not None:
            stmt = stmt.where(NewsItem.is_breaking == breaking)
        if min_relevance:
            stmt = stmt.where(NewsItem.relevance >= min_relevance)
        marks = set(s.scalars(select(Bookmark.news_id)).all())
        if bookmarked:
            stmt = stmt.where(NewsItem.id.in_(marks or {-1}))
        rows = s.scalars(stmt.limit(2000)).all()
        out, seen = [], set()
        for r in rows:  # JSON-list filters applied in Python (portable across SQLite/Postgres)
            if category and category not in (r.categories or []):
                continue
            if asset and asset.upper() not in (r.assets or []):
                continue
            if ticker and ticker.upper() not in (r.tickers or []):
                continue
            if sentiment and (r.sentiment or {}).get("label") != sentiment:
                continue
            if dedupe and r.cluster_id in seen:
                continue
            seen.add(r.cluster_id)
            out.append(item_dict(r, r.id in marks))
        last = s.scalar(select(NewsItem.retrieved_at).order_by(NewsItem.retrieved_at.desc()).limit(1))
    return clean({"items": out[offset : offset + limit], "total": len(out),
                  "last_retrieval": as_utc(last).isoformat() if last else None})  # type: ignore[union-attr]


@router.get("/news/sentiment")
def sentiment_summary(hours: int = Query(24, ge=1, le=168)) -> dict[str, Any]:
    since = utcnow() - timedelta(hours=hours)
    with session_scope() as s:
        rows = s.scalars(select(NewsItem).where(NewsItem.published_at >= since)).all()
        buckets: dict[str, list[tuple[float, float]]] = {k: [] for k in ("BTC", "ETH", "SOL", "crypto_market", "global_markets")}
        seen: set[str] = set()
        for r in rows:
            if r.cluster_id in seen:
                continue
            seen.add(r.cluster_id)
            by = (r.sentiment or {}).get("by_asset") or {}
            ai = ((r.sentiment or {}).get("ai") or {}).get("by_asset") or {}
            for k in buckets:
                v = ai.get(k, by.get(k))
                if v is not None:
                    buckets[k].append((float(v), max(0.05, r.relevance)))
    out: dict[str, dict[str, Any]] = {}
    for k, vals in buckets.items():
        if vals:
            w = sum(x[1] for x in vals)
            out[k] = {"score": sum(v * wt for v, wt in vals) / w, "n_stories": len(vals)}
        else:
            out[k] = {"score": None, "n_stories": 0}
    return {"hours": hours, "scores": out, "n_unique_stories": len(seen),
            "note": "Relevance-weighted average tone of unique stories. Describes coverage tone; not a price predictor."}


@router.post("/news/{news_id}/bookmark")
def bookmark(news_id: int) -> dict[str, Any]:
    with session_scope() as s:
        if s.get(NewsItem, news_id) is None:
            raise HTTPException(404, "news item not found")
        if s.get(Bookmark, news_id) is None:
            s.add(Bookmark(news_id=news_id))
    return {"ok": True, "bookmarked": True}


@router.delete("/news/{news_id}/bookmark")
def unbookmark(news_id: int) -> dict[str, Any]:
    with session_scope() as s:
        b = s.get(Bookmark, news_id)
        if b:
            s.delete(b)
    return {"ok": True, "bookmarked": False}


@router.post("/news/refresh")
async def manual_refresh() -> dict[str, Any]:
    last = _last_manual_refresh.get("news")
    if last and utcnow() - last < timedelta(seconds=60):
        raise HTTPException(429, "news was refreshed less than 60 seconds ago")
    _last_manual_refresh["news"] = utcnow()
    return clean(await refresh_news())


@router.get("/calendar")
def calendar(days_back: int = Query(7, ge=0, le=45), days_ahead: int = Query(60, ge=1, le=120),
             importance: str | None = Query(None, pattern="^(high|medium|low)$"), country: str | None = None) -> dict[str, Any]:
    now = utcnow()
    with session_scope() as s:
        stmt = select(EconEvent).where(EconEvent.scheduled_at >= now - timedelta(days=days_back),
                                       EconEvent.scheduled_at <= now + timedelta(days=days_ahead)).order_by(EconEvent.scheduled_at)
        if importance:
            stmt = stmt.where(EconEvent.importance == importance)
        if country:
            stmt = stmt.where(EconEvent.country == country)
        evs = [event_dict(e) for e in s.scalars(stmt).all()]
    return {"events": evs, "now": now.isoformat(),
            "sources": ["BLS release calendar", "BEA release calendar", "Federal Reserve FOMC calendar",
                        "ECB Governing Council calendar", "FRED (previous/latest values)"]}


@router.post("/calendar/refresh")
async def calendar_refresh() -> dict[str, Any]:
    last = _last_manual_refresh.get("calendar")
    if last and utcnow() - last < timedelta(seconds=60):
        raise HTTPException(429, "calendar was refreshed less than 60 seconds ago")
    _last_manual_refresh["calendar"] = utcnow()
    return await refresh_calendar()
